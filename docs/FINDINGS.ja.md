# Porsche Connect API 解析メモ（リバースエンジニアリング）

[English](FINDINGS.md) | **日本語**

> 解析対象: Android アプリ `com.porsche.one` v21.26.48（APKMirror の `.apkm` 内 `base.apk`）
> 手法: `jadx` で逆コンパイル → ソース/リソース/同梱モックを grep。
> 補助: Python ライブラリ `pyporscheconnectapi`（`cjne/pyporscheconnectapi`, PyPI v0.2.11）。
> ※本ファイルは解析記録。個人情報（VIN 等）は記載しない。

## まずここを読む: 現在わかっていること（2026-12-08 時点）

**結論**: Claude との会話から EV 充電プラン込みのルートを作り、実車 Taycan の PCM ナビへ送ることは**実現済み**。iPhone / CarPlay の Claude 音声モードから会話だけで、状態の読み取り → ルート計画 → 口頭確認 → 実車ナビへの送信 → 実際のナビゲーションまで動いた。実装は別リポ [porsche-connect-mcp](https://github.com/tipo122/porsche-connect-mcp)（MCP サーバ。Cloud Run 上で OAuth 付きの claude.ai カスタムコネクタとして稼働）。運用で分かったことは §14。

### 確定している事項

| 項目 | 結論 | 詳細 |
|---|---|---|
| 車へのルート送信 | `ROUTE_CALCULATE` → `GUIDANCE_START` の 2 本連続。どちらも `POST …/vehicles/{VIN}/commands`、同期応答で `result:"PERFORMED"` | §13.4, §13.5 |
| `ROUTE_CALCULATE` | 計算してプランを返すだけで、ナビには出ない。`currentChargeInSoC` と `minChargeAtDestinationInSoC` / `minChargeAtChargingStopsInSoC` が無いと 400 `45F01` | §10, §13.5 |
| `GUIDANCE_START` の 424 | 原因は 2 つ: (1) 先行する `ROUTE_CALCULATE` が無い、(2) 最終目的地の住所トークン（city/street/postCode/state/country/countryCode）が空。住所完備＋`isUserCreated:true` で成功する | §13.5, §13.6 |
| PCM への反映 | 送ったルートが PCM ナビに出て、そのまま実走行できる | §13.3, §14 |
| 地名 → 座標 | Porsche API ではできない（アプリは Google Places に委譲）。外部ジオコーダ（Nominatim）で座標と住所トークンを得れば送信できる | §9.2, §14 |
| 充電 POI 検索 | `POST …/pois/search` の perimeter / path が使える。`orderByDistance` を付けると 400 `10_00`。各 POI に構造化住所 `location.address` がある | §9.1, §14 |
| `DESTINATIONS_EDIT` | 目的地メモリ（保存済み目的地）の追加・編集で、ルート送信ではない。新規は `uuid` を省く | §12.2 |
| `POI_SEND_TO_CAR` | この Taycan では `NOT_SUPPORTED`。使わない | §8 |
| 認証トークン | refresh token は更新のたびに入れ替わる。使ったら保存先へ書き戻さないと次回失敗する | §14 |

### まだ確認できていないこと

- 長距離ルートで、充電ストップが PCM に経由地として表示されるか（ルート自体の反映は確認済み）。
- `guidanceDestinations[]` の件数上限。
- Cloud Run 上で、更新された Porsche トークンが Secret Manager に新バージョンとして書き戻されるか（ローカルのファイルへの書き戻しは確認済み）。
- 最終目的地の住所トークンを、Porsche POI DB の最寄り充電器の住所で埋めた場合に `GUIDANCE_START` が通るか（MCP サーバは Nominatim を優先し、これは失敗時のフォールバックのみ）。
- `CS_DESTINATION_SYNC` を単独で送ったときの 400 `10_01` の原因。`DESTINATIONS_DELETE` のライブ実行。
- `avoid` / `sectionTypes` / `preferredMSPs` に入れられる具体的な値。

## 0. 前提: 新旧2つのアプリ / API

| | 旧 | 新（本プロジェクトの対象） |
|---|---|---|
| パッケージ | `com.porsche.connect` | `com.porsche.one` |
| バックエンド | VWグループの `msg` 系（`/msg/bs/...`） | `https://api.ppa.porsche.com/app` |
| `ROUTE_CALCULATE` | 無い | **有る** |

コミュニティ製ライブラリの多くは旧API向け。`pyporscheconnectapi` は**新API**向けで、本プロジェクトと一致。

## 1. 認証

- OAuth 認可サーバ: `identity.porsche.com`（`/authorize`, `/oauth/token`）
- audience: `https://api.porsche.com` / client_id はアプリ内蔵（`pyporscheconnectapi/const.py` 参照）
- ログインは **email + password**（`identity.porsche.com` の `/u/login/identifier` → `/u/login/password`）。**CAPTCHA** が出ることがある。
- 取得トークン（access/refresh）をセッションファイルにキャッシュ → 以後は password 不要で再利用。
- API 共通ヘッダ: `apikey` / `X-API-KEY: app-<key>`、`Authorization: Bearer <token>`、`User-Agent`、client-id。

## 2. コマンド送信エンドポイント（車両操作の中心）

```
POST https://api.ppa.porsche.com/app/connect/v1/vehicles/{VIN}/commands
Body: { "key": "<CommandType>", "payload": { ... } }      # APIは "key" を使う
→ 応答 { "status": { "id": "...", "result": "ACCEPTED" } }
→ GET .../commands/{id} をポーリングして完了判定
```
- 環境別ベース: 本番 `api.ppa.porsche.com/app/connect`、pre `api.pre...`、staging `api.staging...`。
- `{VIN}` はパスに入る（payload 内の `vin` とは別で、両方に入ることがある）。
- `POI_SEND_TO_CAR` 等の全コマンドがこの単一エンドポイントを共有し、`key` で種別を区別。
- 一部コマンド（UNLOCK 等）は S-PIN 検証（`SPIN_CHALLENGE`→`SPIN_VALIDATION`）が必要。ナビ系（`ROUTE_CALCULATE`）は不要。
- ナビ系の `ROUTE_CALCULATE` / `GUIDANCE_START` は `ACCEPTED` ではなく、同期応答で `PERFORMED` を返す（§10, §13.5）。

実コード: `pyporscheconnectapi/remote_services.py` の `_send_command`、
アプリ側は `de/porsche/mobile/paf/service/vehicle/network/u.java`。

## 3. ROUTE_CALCULATE の payload

エンベロープ `{ "type"/"key": "ROUTE_CALCULATE", "payload": {...} }`。
payload（全20フィールド・すべて任意、kotlinx.serialization）:

| キー | 型 | 内容 |
|---|---|---|
| `spin` | `{hash, challenge}` | S-PINハッシュ（ナビ系は不要） |
| `locations` | `{start, destination}` 各 `{latitude, longitude}` | 出発地・目的地 |
| `additionalWaypoints[]` | `{waypoint:{lat,lng}, chargingParkID, waypointType, pauseTimeInSeconds}` | 経由地/充電ストップ |
| `chargingDestination` | `{chargingParkId}` | 目的地が充電スポットの場合 |
| `currentChargeInSoC` | Int | 現在のSoC% |
| `minChargeAtDestinationInSoC` | Int | 目的地到着時の最低SoC% |
| `minChargeAtChargingStopsInSoC` | Int | 充電ストップ時の最低SoC% |
| `arriveAt` / `departAt` | String(ISO8601) | 到着/出発希望時刻 |
| `avoid[]` / `sectionTypes[]` | String[] | 回避条件・区間タイプ（enum想定） |
| `preferredMSPs[]` / `preferredPlugAndChargeProviders[]` / `nearbyServices[]` | String[] | 優先充電事業者など |
| `traffic` | Bool | 渋滞考慮 |
| `vehicleHasPlugAdapter` / `vehicleHasElectricTollCollectionTransponder` | Bool / String | 車両装備 |
| `vin` | String | VIN |

- `waypointType` は `"chargingWaypoint"`（充電）/ `"stopover"`（通常経由）。
- 応答 `{formatVersion, routes[], vehicleInformation}`。`routes` の各レグ充電情報 `ChargingInformationAtEndOfLeg` に
  `chargingParkUuid` / `chargingParkExternalId` / `chargingParkName` / `chargingParkOperatorName` /
  `chargingParkPowerInkW` / `targetChargeInSoC` / `chargingTimeInSeconds` / `chargingParkLocation{street,city,...}`。
- アプリの payload 組立実装: `de/porsche/app/domain/routing/source/paf/f.java`。

## 4. 目的地をナビに送る = DESTINATIONS_EDIT

> **訂正（§13 で確定）**: 多拠点ルートの「車に送信」は `GUIDANCE_START` を使う。`DESTINATIONS_EDIT` は目的地メモリ（保存済み目的地の一覧）の編集で、ナビの案内は始めない。以下は目的地メモリ編集の記録として残す。

目的地メモリの編集は `POI_SEND_TO_CAR` ではなく **`DESTINATIONS_EDIT`** を使う
（実装: `de/porsche/app/domain/connect/destinationmemory/l.java`）。

```
key = "DESTINATIONS_EDIT"
payload = { "spin": ..., "destinationEntry": {...}, "snapshotId": "<現在の目的地メモリのsnapshot>" }
```
- `destinationEntry.destination` が**名前・住所・座標**を持つ:
  - `tokens{ name, city, street, houseNumber, postCode, category, brand, state }`
  - `locationTokens.namedLocation{ location{latitude,longitude,altitude}, name }`
  - `chargingStationInformation{ chargingPointOperator, maxPowerSupply, plugTypeSet }`
  - `isFromOnlineSearch`, `googleReference`, `vwPoiReference`
- `snapshotId` は送信前に現在の目的地メモリから取得（楽観ロック用）。
- 補助: `CS_DESTINATION_SYNC`（目的地メモリを車へ同期）。
- → 名前付きの目的地を保存するのは `DESTINATIONS_EDIT`。**ナビに案内させるのは `GUIDANCE_START`（§13）。**

## 5. 充電場所の明示指定

- payload 上の指定箇所: `chargingDestination.chargingParkId`、`additionalWaypoints[].chargingParkID`。
- **ID は任意文字列ではなく Porsche の充電DB由来**（`chargingParkUuid` / `chargingParkExternalId`）。
- 取得元: ①`ROUTE_CALCULATE` の応答（各充電ストップのID）②POI/充電器検索（下記）。
- `minChargeAtDestinationInSoC` 等だけ指定すれば**サーバが充電を自動計画**（ID指定不要）。固定したいときだけIDを明示。

## 6. 解決（ジオコーディング/充電器検索）に使うAPI

アプリは Google を直接叩かず、**Porsche バックエンド経由**で解決している。

| 目的 | エンドポイント | 返り |
|---|---|---|
| 充電 POI 検索（地理クエリのみ。名前/住所→座標はできない＝§9.2） | `POST …/app/poi-search/poi-api-porsche/v1/pois/search` | `PoiSearchResultItem`: name, 座標, `vwPoiReference`/`googleReference`, `chargingAvailability{status,availablePoints,totalPoints,maxPowerKw}` |
| 充電器検索 | `…/app/…/chargepoint/v1/DE/de_DE/chargepoints/bysearchfilter` ほか `chargepointgeodatasummary`, `start/adHoc/` | 充電器詳細・ID・空き・出力 |
| ルート＋充電計画 | `POST …/connect/v1/vehicles/{VIN}/commands`（ROUTE_CALCULATE） | ルート＋充電ストップ(ID付き) |

- POI検索入力: `SearchToken{type,value}`（テキスト）/ `SearchArea{corners}` / `SearchCoordinate{lat,lon}` / `SearchFilter`。
- 返る `vwPoiReference` / `chargingParkUuid` が `DESTINATIONS_EDIT` / `ROUTE_CALCULATE` の payload にそのまま入る（ID が噛み合う）。

## 7. コマンド / 計測値の全種別

- `CommandType`: 70種（`de/porsche/app/api/connect/vehicledata/model/CommandType.java`）。
- `MeasurementType`: 91種（同 `MeasurementType.java`）。
- 全一覧は [API_SURFACE.ja.md](API_SURFACE.ja.md) または逆コンパイル結果を参照。主なもの:
  - コマンド: `LOCK`/`UNLOCK`/`HONK_FLASH`/`ROUTE_CALCULATE`/`DESTINATIONS_EDIT`/`CS_DESTINATION_SYNC`/`REMOTE_CLIMATIZER_START`/`CHARGING_STOP`/`DIRECT_CHARGING_START` ほか。
  - 計測値: `BATTERY_LEVEL`/`E_RANGE`/`GPS_LOCATION`/`MILEAGE`/`LOCK_STATE_VEHICLE`/`HVAC_SUMMARY` ほか。

## 8. ライブ確認結果（capability）

- `GET …/connect/v1/vehicles/{VIN}?cf=<CommandType>&mf=<MeasurementType>` で車両ごとの利用可否が返る
  （各項目 `status{isEnabled, cause}`。cause 例: `NOT_SUPPORTED`, `NOT_CONNECTED`, `LICENSE_DEACTIVATED`, `UNKNOWN`）。
- 検証アカウントの車両（VINは非記載）:
  - **Taycan 4S Cross Turismo (2025) — connect: true**。コマンド 56種中24有効（`ROUTE_CALCULATE`/`DESTINATIONS_EDIT`/`CS_DESTINATION_SYNC`/`LOCK`/`UNLOCK`/`REMOTE_CLIMATIZER_*`/`CHARGING_STOP`/`DIRECT_CHARGING_*` 等）。計測値 72種中26有効。`POI_SEND_TO_CAR` は `NOT_SUPPORTED`。
  - Macan S (2017, ガソリン) — `NOT_CONNECTED`（全不可）。
- 生データは `out/live_capabilities_raw.json`（`.gitignore` 済・VIN含むためローカルのみ）。

## 9. POI/目的地の「解決」API — ライブ検証で確定（2026-12-06）

アプリの地点解決は **2系統に分かれている**ことを逆コンパイル＋ライブ検証で確認した。

### 9.1 充電 POI 検索 = Porsche 自前 API（トークンで叩ける・ライブ確認済み）
- ホストは `api.ppa.porsche.com/app/poi-search/poi-api-porsche/v1` の1つのみ（別ジオコーダ無し）。
- `GET  …/v1/pois` … 既定の POI 一覧（`{pois:[...], paging:{...}}`、1件=`id`/`name`/`location.position{lat,lon}`/`charging{charge_point_operator, charging_devices[].charging_points[]{evse_id,connectors,current_type,power_specs}}` 等）。
  - クエリは厳格検証。未知パラメータは一律 `HTTP 400 errorCode 10_00`。既知: `poi_ids` / `data_source_ext_ids` / `data_source_names`（特定POIの取得）。
- `POST …/v1/pois/search` … **地理クエリ（フリーテキスト無し）**。ボディ `PoiManagementGeoQueryBody`：
  - `{address?, path?, boundingBox?, perimeter?}` のいずれかを指定。
  - `perimeter = {center:{lat,lon}, radius:<m>, includeRealRoadWeights?, orderByDistance?}` … **ライブ確認済み**。ただし **`orderByDistance` を付けると HTTP 400 `errorCode 10_00`**（2026-12-07 確認。スキーマにはあるが受け付けない）。距離順が要るならクライアント側で並べ替える。例: 東京駅(35.681236,139.767125) 半径3000m → `HTTP 200`・充電POI 112件（日本語名・座標・id 付き）。
  - `boundingBox = {northEast:{lat,lon}, southWest:{lat,lon}, includeRealRoadWeights?, orderByDistance?}`。
  - `path = {coordinates:[{lat,lon}], searchDistance, includeRealRoadWeights?, includeRealRoadDetours?, orderByDistance?}`（ルート沿い充電検索）。
  - 取得した POI の `id`（UUID）が充電ウェイポイントの識別子になる（`ROUTE_CALCULATE` の `chargingParkID` 等へ）。
  - 各 POI の `location.address` = `{country_code(小文字), street, number, zipcode, city, state, state_code, country, language_code}`。ライブで 30/30 件に入っていた。`GUIDANCE_START` の住所トークンにそのまま対応付けられる（§14）。
- 認証は `/connect` と同じ: ヘッダ `User-Agent` / `X-Client-ID` / `Authorization: Bearer <token>`（別 apikey 不要で 200）。

### 9.2 地名テキスト検索 = Google Places 委譲（Porsche トークンでは叩けない）
- パッケージ `de.porsche.app.api.placessearch` の DTO に `searchQuery`/`provider`/`placeId`/`attributions`/`websiteUri`/`rating`、フィルタ種別 `ADDRESS`/`CITIES`/`ESTABLISHMENT`/`GEOCODE` があり、**Google Places 系プロバイダ**にアプリが委譲している。
- したがって「東京駅」などの*地名→座標*のジオコーディングは Porsche API では解決できない。MCP/オーケストレータ側では別ジオコーダを使うか、ユーザに座標を確認する（＝必要時に聞く）ステップにする。

### 9.3 結論（オーケストレーションでの役割分担）
- **充電スポットの解決** → Porsche `pois/search`（perimeter/path）をライブで叩いて実データ（id・座標・出力）を得る。捏造しない。
- **目的地の地名解決** → ジオコーダ or ユーザ確認。
- **送信** → `ROUTE_CALCULATE` → `GUIDANCE_START`（§13.5）。dry-run → ユーザ確認 → 実送信。

## 10. ROUTE_CALCULATE の応答 — 「計算のみ」でプランを返す（ライブ検証済み・2026-12-06）

- `POST .../connect/v1/vehicles/{VIN}/commands` に `{"key":"ROUTE_CALCULATE","payload":{…}}` を送ると、**同期応答**で結果が返る（ポーリング用の status id は返らない）。`status.result = "PERFORMED"`。
- **重要**：ROUTE_CALCULATE は**計算してプランを返すだけ**で、車のナビには反映しない。実装 `domain/connect/routecalculation/service/i.java` も ROUTE_CALCULATE を1本発行して結果を返すのみ（`GUIDANCE_START`/`DESTINATIONS_EDIT` は発行しない）。車への確定は §11 の別コマンド。
- 応答 `data`（`RouteCalculationCommandResultDataDto`）= `{formatVersion, routes[], vehicleInformation}`。
  - `vehicleInformation` = `{batteryCapacityNetto, identifier, oem, source, vehicleName}`（例: Taycan 4S CT は netto **85.5 kWh**）。消費率などの調整パラメータは無い＝消費モデルはプランナー内部で車種から決定。
  - `routes[0]` = `{summary, legs[], sections[]}`。
    - `summary` = `lengthInMeters, travelTimeInSeconds, chargingStops, totalChargingTimeInSeconds, departureChargeInSoC, remainingChargeAtArrivalInSoC, batteryConsumptionInkWh, departureTime, arrivalTime, trafficDelayInSeconds …`。
    - `legs[]`（充電 n 回なら n+1 本）。各 `leg.summary` に `arrivalTime/departureTime, lengthInMeters, travelTimeInSeconds, batteryConsumptionInkWh` と、最終レグ以外は **`chargingInformationAtEndOfLeg`**。
    - `chargingInformationAtEndOfLeg` = `{chargingParkName, chargingParkUuid, chargingParkExternalId, chargingParkLocation{city,street,postalCode}, chargingParkOperatorName, chargingParkPowerInkW, chargingConnectionInfo{chargingPowerInkW, chargingVoltageInV, chargingCurrentInA, chargingPlugType, plugAndChargeSupport}, chargingStopType, chargingTimeInSeconds, targetChargeInSoC, targetChargeInkWh, chargingParkCategoryIds[]}`。
    - `sections[]` は `TRAVEL_MODE` 等で、区間出力 `effectiveSpeedInKmh`/`batteryConsumptionInkWh` を持つ（＝これらは**結果側の出力**で入力ではない）。
- **入力でチューニングできる/できない**（§5 の payload 20 フィールド基準）：
  - できる: `currentChargeInSoC`（出発SoC。車のライブ BATTERY_LEVEL を入れられる）, `minChargeAtDestinationInSoC`, `minChargeAtChargingStopsInSoC`, `chargingStopsStrategy`(String), `avoid`[], `traffic`, `departAt`/`arriveAt`, `preferredMSPs`/`preferredPlugAndChargeProviders`, `alternativeRoutePaths`, `additionalWaypoints`(§5 の Waypoint), `chargingDestination`, `vehicleHasPlugAdapter`。
  - **できない**: 希望速度・希望消費率の指定（該当フィールドが存在しない）。消費/速度は結果として返るのみ。

## 11. 車への送信/設定コマンド（ライブ試行は §12、アプリの多拠点送信は §13）

ROUTE_CALCULATE とは別に、実際に車へ反映するコマンドがある（いずれも `…/commands` への `{key,payload}`）。**本物の車への書き込み**なので送信時は要・明示承認。

> Porsche Charging Planner の多拠点送信は `GUIDANCE_START` を `POST …/commands` で呼ぶ（実機の復号通信で確定＝§13.4）。先に `ROUTE_CALCULATE`、続けて `GUIDANCE_START`＋`guidanceDestinations[]` を送り、応答 `result:"PERFORMED"`。API クライアントからの同じ手順での送信と PCM への反映も確認済み（§13.5, §13.6, §14）。

- **`GUIDANCE_START`**（ルート案内を要求）。payload `GuidanceStartCommandPayload` = `{spin, guidanceDestinations[], expirationTime, routeOptions, evRouteOptions}`。
  - `routeOptions` = `{avoidTollRoads, avoidVignette, avoidMotorways, avoidFerries, avoidCarTrains, avoidSeasonallyLimited, preferHighPass, avoidHovLanes}`。
  - `evRouteOptions` = `{tripPlaner(bool), minChargeAtDestination, minChargeAtChargingStops, preferBrandChargingServices, preferPlugAndCharge, preferSelectedPartner, allowChargingPlugAdapter}`。
  - `guidanceDestinations[]` は順序付きの `GuidanceDestination`。地点データに加え、該当する場合は `vwPoiReference` や充電スポット情報を含む（§13.1）。
- **`DESTINATIONS_EDIT`**（目的地メモリ編集／送る）: payload `DestinationEditCommandPayload` = `{spin, destinationEntry, snapshotId}`。削除は `DestinationDeleteCommandPayload{spin, …}`。
  - 保存目的地は `GET …?mf=DESTINATIONS` で取得でき、`Home` 属性のエントリから自宅座標を解決できる（§オーケストレーション実験で使用）。
- **`GUIDANCE_SETTINGS_EDIT`**: payload = `{spin, avoidedChargingStations, avoidedChargingPointOperators, preferredChargingPointOperators}`（充電事業者の回避/優先の既定設定）。
- **単位（Imperial/Metric）**：`METRIC/IMPERIAL/MPH/KMH/CELSIUS/FAHRENHEIT` はアプリ/車の**表示設定**側で、ROUTE_CALCULATE 応答の数値は常に SI（m, kWh, 秒, ℃）。表示変換はクライアント側で行う。
- **制約**：送信で指定できるのは目的地・経由地（充電park固定）・回避/充電の各制約まで。外部で計算した任意の消費量・充電時間を車に強制する口は無い（充電量/時間は車/プランナーが計算）。

## 12. 送信コマンドのライブ検証と「車に送信」ボタンの解読（2026-12-07）

実際に `…/commands` へ投げて応答を確認し、残りは逆コンパイルで確定した。**本物の車への書き込み**なので送信は要・明示承認。

### 12.1 `GUIDANCE_START` の直接試行

- 保存済み Home を流用した payload では **HTTP 424 / `errorCode 44H03`**。車がオンラインの状態と `tripPlaner` をオフにした構成でも同じ応答だった。
- **原因は判明（§13.5）**: `GUIDANCE_START` を単発で送り、先行する `ROUTE_CALCULATE` が無かったため。純正アプリと同じく `ROUTE_CALCULATE` を先に送ると通る。目的地の住所トークンが空でも同じ 424 になる（§13.6）。

### 12.2 `DESTINATIONS_EDIT`（単一の目的地メモリ項目の追加・編集）
実装 `domain/connect/destinationmemory/l.d()` が組むのは `DestinationEditCommand(DestinationEditCommandPayload(destinationEntry, snapshotId))`。

```
POST /connect/v1/vehicles/{VIN}/commands
{"key":"DESTINATIONS_EDIT","payload":{"spin":null,"destinationEntry":{…DestinationEntry…},"snapshotId":"<現在値>"}}
```

- `snapshotId` は `GET …?mf=DESTINATIONS` の `measurements[0].value.snapshotId`（楽観ロック用トークン）。
- `DestinationEntry` = `{uuid?(任意), destination, attributes, createTime, lastModifiedTime, lastUsedTime, googleReference?, vwPoiReference?}`。`destination` = `{entryType?, tokens, metaTokens, locationTokens.geoLocation[].location{latitude,longitude,altitude}, entryFlags?, isFromOnlineSearch(必須), chargingStationInformation?}`。
- **最大の落とし穴＝`uuid`**:
  - ランダム uuid を入れる → 「存在しない項目の編集」と解釈され、**HTTP 201 `PERFORMED` を返すが実体は無言の no-op**（応答 `data.snapshotId:""`、一覧に反映されず snapshot も不変）。
  - **新規は `uuid` を省く** → 応答 `data` に `createdUUID` と**新しい `snapshotId`** が返り、確実に追加される。**ライブ確認済み**（"MCP ROUTE TEST"(Las Vegas) を追加、6→7件）。
- `DESTINATIONS_EDIT` 後にクラウド側の目的地メモリに追加されたことを、`DESTINATIONS` の再読み取りで確認した。

### 12.3 POI カードの「Send to vehicle」

- POI カードの送信ボタンは `places/map/poisync/u.java` と `s.java` を通じて、単一の POI を送信イベントへ渡す。Porsche Charging Planner の多拠点ルート送信は §13 のハンドラを通る。
- `CS_DESTINATION_SYNC` は目的地同期用の車両コマンド。単独で呼んだ試行は HTTP 400 / `errorCode 10_01` だった。エラーの原因と、POI カード操作での実際の呼び出し順序は未確認。

### 12.4 `DESTINATIONS_DELETE`（削除。逆コンパイルで確定・未ライブ）
実装 `l.java` は `DestinationDeleteCommand(DestinationDeleteCommandPayload(uuid, snapshotId))`。

```
POST /connect/v1/vehicles/{VIN}/commands
{"key":"DESTINATIONS_DELETE","payload":{"spin":null,"uuid":"<削除する項目のuuid>","snapshotId":"<現在値>"}}
```

- payload フィールド順 = `{spin(任意/null可), uuid(必須), snapshotId(必須)}`（`DestinationDeleteCommandPayload$$serializer`: `j("spin",true) / j("uuid",false) / j("snapshotId",false)`、childSerializers=`{nullable SpinHash, String, String}`）。
- `uuid` は削除対象エントリの uuid（`GET …?mf=DESTINATIONS` の各 `destinationEntries[].uuid`）。`snapshotId` は現在値。

### 12.5 コマンド本体POSTの封筒（`service/vehicle/network/u.b`）
- `POST /v1/vehicles/{vin}/commands`。コマンドオブジェクト `e` が `null` → **本体なし（`NullBody`）**、非 null → `{"key":…,"payload":{…}}` を多態直列化。
- 単位（Imperial/Metric）は §11 のとおり表示設定側。応答数値は常に SI。

### 12.6 検証後の残置物
- テストで追加した目的地 2 件（`MCP TEST` と `MCP ROUTE TEST`）が目的地メモリに残っている可能性がある（削除したという記録は無い）。不要なら §12.4 の `DESTINATIONS_DELETE` で各 uuid を指定して削除する。

## 13. 多拠点ルートの「車に送信」（APK解析と通信観測）

Android 版 My Porsche v21.26.48 の Porsche Charging Planner では、多拠点ルートの「車に送信」を押した直後に Porsche API と照合済みの接続でデータが送受信された。アプリは送信完了を表示した。以前の「アプリの送信はクラウド非経由」という記述は撤回する。

### 13.1 APK で確認した送信経路

1. ルートカードの `sendRoute` は `domain/newsletters/ui/j.java` で割り当てられる。確認ダイアログから送る場合も、`onSendRouteConfirmAction` から同じ送信処理に合流する（`androidx/compose/foundation/text/selection/t1` の Smali）。
2. `chargepointphotoupload/viewmodel/d.g()` は POI 同期の状態が `Supported` の場合に `poisync.source.guidancesync.h.d()` を呼ぶ。同期不可の場合は送信処理に進まず、API 失敗時は失敗結果を画面側へ返す。調べたハンドラに BLE・Wi-Fi・IAP2 への切り替え分岐は見つかっていない。
3. 同期対象は Porsche Connect 対応車を `CS_DESTINATION_SYNC` の状態で絞って作る（`domain/connect/destinationsync/j.java` および `domain/connect/departures/service/t.java`）。`guidancesync.h.a()` はリスト先頭の車両 VIN を用いる。保存済み capability では 2025 Taycan 4S Cross Turismo の `CS_DESTINATION_SYNC` は有効。`GUIDANCE_START` 自体の capability を確認する処理は、この送信分岐には見つかっていない。
4. `guidancesync.h.d()` は計算済みの地点列の先頭（出発地）を外し、残りを順序どおり `guidanceDestinations[]` に変換する。充電スポット情報や参照 ID、経路・EV 設定も該当する場合に含まれる。アプリは `GuidanceStartCommand` を生成し、共通の車両コマンド送信処理で `POST /app/connect/v1/vehicles/{VIN}/commands` に渡す（`domain/connect/guidancesync/i.c()` → `service/vehicle/core/i` → `service/vehicle/network/u.b()`）。

以前に近接送信の根拠とした `turbochargingplanner/route/view/f.java` は合成クラスで、送信ボタンと GenX・RHMI のコールバックは別の分岐にある。RHMI の `My Destinations` にお気に入り地点を渡す処理は `poisync/coordinator/l.java` に存在する。

### 13.2 ボタン操作と通信の時刻照合（2026-12-07）

Android 14 / arm64 のエミュレータで、エミュレータ内蔵のパケットキャプチャを使用した。Wi-Fi を一時的にオフにして、記録対象のインターフェースで試験パケットの送受信が記録されることを確認した。ユーザーが押した最後のボタンは Porsche Charging Planner の「車に送信」。

| 時刻（PST） | 観測 |
|---|---|
| 10:33:18.577 | 同じ TCP 接続で、送信操作前の最後のデータを観測 |
| 10:33:34.431 | 「車に送信」のタップを離した時刻 |
| 10:33:34.438 | 既存の TLS 接続で 8,098 バイト送信 |
| 10:33:34.855 | サーバーから 480 バイト受信 |

接続先の IP は、先行キャプチャの TLS ハンドシェイクで `api.ppa.porsche.com` と照合済み。今回の送信では既存接続を再利用していた。アプリには **“The route has been sent to the vehicle.”** と表示された。このパケットキャプチャ自体は暗号化のままで、HTTP パス・コマンド名・本文・応答ステータスは **§13.4 の復号観測で確定**した（8,098 バイトの送信の中身も特定）。パケットキャプチャには他の通信も含まれるため、リポジトリには観測時刻とバイト数だけを記録する。

先行試行には、キャプチャ対象外の Wi-Fi 経路を使用していたものと、プロキシで送信に対応する要求を特定できなかったものがある。新規接続が記録されない場合も、既存接続上の通信はあり得る。先行試行では Google ルーティングのホストへの接続も観測した。経路計算と車両への送信は別々に検証する。

### 13.3 実車反映と直接 API 呼び出しの検証範囲

- 過去の読み取り比較では、アプリ送信前後および再確認時に `DESTINATIONS` の snapshotId とエントリに追加・削除・順序変更が見られなかった。この観測で分かるのは、公開計測値に多拠点ルートが現れなかったこと。
- **PCM 反映を実車で確認（2026-12-07）**：API クライアント（`send_guidance.py`）から住所解決済みの目的地（マンハッタンの The Met）を `GUIDANCE_START` で送ったところ、**実車の PCM ナビにルートが反映された**ことをユーザが確認。送信は目的地のみ（単一 `guidanceDestination`）＋`evRouteOptions.tripPlaner:true` で、充電 POI は埋め込んでいない。**ただし充電ストップが PCM 上に正しく出ていたかは断言できない**（ユーザの観察が曖昧なため未確定）。`tripPlaner:true` なら車側が充電計画を立てるはずだが、画面表示の確証は次回の実車確認で取る。詳細は §13.6。
- `GUIDANCE_START` が送信コマンドであることは、§13.4 の復号観測で**通信レベルで直接確認済み**（本文の `"key":"GUIDANCE_START"`、応答 `result:"PERFORMED"`）。API クライアントからの送信も §13.5 で成功し、§12.1 の 424 の原因も判明した。
- **その後の実使用（2026-12-07〜08、§14）**: MCP サーバ経由で、iPhone / CarPlay の Claude 音声モードから送った目的地が PCM に届き、そのまま実際にナビゲーションできた。残る未確認は、長距離ルートで充電ストップが経由地として PCM に表示されるかだけ。

### 13.4 送信の復号観測（SSL 平文フック、2026-12-07・決定的）

§13.2 のパケットキャプチャは暗号化のままだったため、同じエミュレータ環境で frida により BoringSSL（`libssl.so`）の `SSL_write`/`SSL_read` を直接フックし、暗号化前／復号後の平文を採取した。プロキシを使わずアプリ内の TLS 境界で読むため、証明書ピン止め・mTLS・接続プール再利用のいずれの影響も受けない。§13.2 でプロキシ（mitmproxy）方式が送信を取り逃したのは、起動時に確立済みの直結接続（api.ppa への HTTP/1.1 keep-alive）を送信が再利用し、プロキシに乗らなかったためと判明した（pcap に当該宛先への SYN が無かったことと整合）。

「車に送信」1 回で、`POST https://api.ppa.porsche.com/app/connect/v1/vehicles/{VIN}/commands`（HTTP/1.1、`Authorization: Bearer <JWT>`、`Content-Type: application/json`）が 2 本連続した：

1. **`ROUTE_CALCULATE`**（Content-Length ≈690）: `{"key":"ROUTE_CALCULATE","payload":{… "locations":{"start":{lat,lng},"destination":{lat,lng}}, "chargingStopsStrategy":"automaticFastest", "currentChargeInSoC":<SoC>, "minChargeAtDestinationInSoC":…, "minChargeAtChargingStopsInSoC":…, "departAt":… …}}`。
2. **`GUIDANCE_START`**（Content-Length 6256）: `{"key":"GUIDANCE_START","payload":{"spin":null,"guidanceDestinations":[… N 件 …]}}`。応答は `{"key":"GUIDANCE_START","status":{"result":"PERFORMED"}}`。
   - この送信の `SSL_write` は **8,076 バイト**（ヘッダ約1,800＋本文6,256）で、§13.2 の pcap が記録した **8,098 バイトの送信バーストと一致**する。すなわち同一の送信を今回は中身まで復号できた。
   - `guidanceDestinations[]` は多拠点ルートの地点列（充電スポットを含む POI エントリ＋最終目的地）が順序どおり入る。各エントリは `destination.entryType`・`tokens.name`/`city`/`street`/`postCode`・`metaTokens.categoryId`・`locationTokens.geoLocation[].location{latitude,longitude,altitude}`・`entryFlags`（`poiFuelTypeElectric` など）を持つ。今回の試験送信は充電ストップ3件＋最終目的地1件の計4件だった。

これにより §13.1〜13.3 の推定（APK から読んだ `GUIDANCE_START` 送信経路）が**通信レベルで裏付けられた**。ベース地図/経路計算には Google（`clients4.google.com /glm/mmap/api` への POST）も併用されるが、**EV 充電プラン込みのルート計算と車両への送信自体は Porsche クラウド（api.ppa）の `…/commands`** で行われる。

採取・再現環境は [`tools/android-capture/`](../tools/android-capture/README.ja.md)（SSL 平文フックのスクリプトは未収録。方式＝`libssl.so` の `SSL_write`/`SSL_read` を frida でフックし平文をファイルへ退避）。**採取した平文には実トークン・VIN・実 GPS 座標・実 POI 名が含まれるため、復号ダンプはリポジトリに置かない。** 本項に記すのはバイト数・コマンド名・フィールド構造のみ（座標・トークン・固有名はプレースホルダ）。

### 13.5 API クライアントからのライブ送信成功（2026-12-07・決定的）

§13.4 の構造を API クライアント（`pyporscheconnectapi`＋手動ログインの durable セッション）から再現し、**実車の Taycan 4S Cross Turismo への送信に成功**した。これで §12.1 の 424 を含む「API 同等入力での結果未確認」が解消された。

- 手順は純正アプリと同順の 2 本連続：`ROUTE_CALCULATE` → 直後に同一接続で `GUIDANCE_START`。応答 `{"key":"GUIDANCE_START","status":{"result":"PERFORMED"}}`。
- 送信した `GUIDANCE_START` 本文は §13.4 の復号キャプチャと**バイト単位で一致**させた（充電3 POI＋自宅。自宅は `entryType:"OFFROAD_LOCATION"`＋住所トークン完備＋`isUserCreated:true` の保存済み目的地形）。充電 POI の座標は `ROUTE_CALCULATE` 応答の `legs[i].points[-1]`、住所/運用者/出力/プラグ/UUID は同 `chargingInformationAtEndOfLeg` 由来。
- **罠① ROUTE_CALCULATE の 400 `45F01`**（`map_tcpRoutePlannerSelection_paragraph_loadingError`）＝充電プランナー必須パラメータの欠落。`locations` だけの最小 payload では出る。`currentChargeInSoC` と `minChargeAtDestinationInSoC`/`minChargeAtChargingStopsInSoC` を入れると 201 成功。ブロックでもバックエンド障害でもない（同時刻に `GET …/vehicles/{VIN}` は正常）。
- **罠② GUIDANCE_START 単発の 424 Failed Dependency**（§12.1）＝先行する `ROUTE_CALCULATE` が無い／直前のプラン計算に依存。アプリ同順で `ROUTE_CALCULATE` を先に投げると解消。
- 送信実装は `send_guidance.py`（`--from-guidance-json` で §13.4 一致の本文をそのまま送れる。`--with-route-calc` で 2 本連続、`--send` で実 POST）。

### 13.6 GUIDANCE_START の目的地は「住所解決済み」が必須（2026-12-07・決定的）

§13.5 の成功後、別の目的地（NY・マンハッタン）を送ろうとして **424 Failed Dependency** が再発。22 ストップ版・目的地のみ版の両方で 424。切り分けの結果、**原因は目的地エントリの住所トークン未解決**と確定した。

- 成功した目的地（§13.5 の自宅）と失敗した目的地を差分比較すると、差は **`tokens.city`/`street`/`houseNumber`/`postCode`/`state`/`country` と `metaTokens.countryCode` が全部空**、かつ `isUserCreated:false` の点だった（座標・名前は両方入っている）。
- 同一座標でも、これらの住所トークンを埋め `isUserCreated:true` にすると **PERFORMED**（マンハッタンの The Met を住所完備で送って成功）。
- すなわち `GUIDANCE_START` は、目的地が **座標＋名前だけの生ピン（空トークンの `OFFROAD_LOCATION`）だと依存解決に失敗して 424**。純正アプリは保存済み目的地 or Google Places 検索結果を送るため常に住所が埋まっており、この罠を踏まない。
- `GUIDANCE_START` の capability は `isEnabled:true`、`connect:true` でも、目的地が未解決なら 424 になる（車両状態の問題ではない）。
- **含意**：任意座標を目的地にするには、送信前に**住所解決（逆ジオコーディング）してトークンを埋める**必要がある。Porsche 自前 API は逆ジオコーディング不可（§9.2＝Google Places 委譲）なので、オーケストレータ側で外部ジオコーダ等を使って解決する。充電ストップ（entryType=POI）は `ROUTE_CALCULATE` 応答由来の住所が元から入るため問題ない。
- **PCM 反映確認（一部）**：この住所解決済み The Met 送信（目的地のみ＋`tripPlaner:true`）は、実車の PCM ナビに**ルートが反映された**ことをユーザが確認（§13.3）。**充電ストップが画面に正しく出ていたかは断言できず未確定**。`guidanceDestinations` には充電 POI を明示埋め込みしていないので、出るとすれば車側トリッププランナーの自動生成。
- **未確認**：(1) 長距離ルートで充電ストップが PCM に表示されるか、(2) `guidanceDestinations` の件数上限（多数ストップ（22 件）版が落ちたのも最終目的地が生座標だったためで、件数上限そのものは試していない）。目的地のみ＋`tripPlaner` で充電は車が計画する想定のため、実用上は充電 POI を多数埋める必要はなさそう。
- **外部ジオコーダでの解決は実証済み**：Nominatim の逆ジオコーディング・地名検索で埋めた住所トークンでの送信は、MCP サーバ経由で成功している（§14）。


## 14. MCP サーバの実装・運用で分かったこと（2026-12-07〜08）

本リポの知見をもとに、別リポ [porsche-connect-mcp](https://github.com/tipo122/porsche-connect-mcp) で MCP サーバを実装し、実アカウント・実車で動かした。ここではそこで判明した API の挙動と運用上の事実をまとめる（実装の詳細はそちらの README）。

### 14.1 構成と実績
- ツール: `list_vehicles` / `vehicle_status` / `search_charging` / `resolve_destination` / `calculate_route`（`ROUTE_CALCULATE` のみ）/ `send_route_to_car`（`ROUTE_CALCULATE` → `GUIDANCE_START`）。送信は dry-run が既定で、dry-run が返した `plan_token` を付けて `confirm=true` にしたときだけ実車に送る。
- 動かし方は 2 通り: ローカルの Docker（stdio）と、Cloud Run（streamable HTTP）。Cloud Run 版は claude.ai のカスタムコネクタとして登録している。
- 実アカウントで全ツールが動作し、同じセッション内で何度呼んでも失敗しないことを確認。
- iPhone / CarPlay の Claude 音声モードから、会話だけで次の操作ができることを実車で確認した:
  - 車両状態（バッテリー・航続距離・位置）の読み取り。
  - 目的地の住所解決 → 内容の読み上げ → 口頭で了承 → 実車ナビへの送信 → そのまま実際のナビゲーション。
  - 会話での目的地の言い直し（例:「駐車場の方がいい」と言うだけで、駐車場の住所を解決し直して再送）。
  - CarPlay の画面から開いての実使用。
- Claude 音声モードからカスタムコネクタのツールを呼べることも、これで確認できた。

### 14.2 API の挙動（新たに判明・訂正）
- `pois/search` の perimeter に `orderByDistance` を付けると 400 `10_00`（§9.1 に追記）。
- `pois/search` の各 POI は構造化住所 `location.address` を持つ。`country_code` は小文字なので、トークンにするときは大文字にする。
- `ROUTE_CALCULATE` 応答の充電ストップ住所 `chargingParkLocation` は `city` / `street` / `postalCode` だけで、`state` / `country` は無い（地域によっては `street` に番地が含まれる）。それでも充電 POI エントリとしての送信は通る（§13.5）。
- 車両 capability の生データ（`GET …/vehicles/{VIN}`）には、フル VIN のほか、出発タイマー（`DEPARTURES`）のジオフェンス座標なども入る。外部に返すときは必要な項目だけに絞る。
- `GPS_LOCATION` の値は `"lat,lon"` の文字列と `direction`。BEV では `RANGE` は `NOT_SUPPORTED` で、航続距離は `E_RANGE` を使う。
- 送信前に住所を解決するときの注意:
  - Nominatim は、日本語表記の海外地名ではヒットしないことがある。現地語か英語に都市名を添えて検索する。
  - 座標から逆ジオコーディングすると、建物内の店名を拾うことがある。目的地名は上書きできるようにしておく。

### 14.3 認証・トークン運用
- Porsche の refresh token は更新のたびに入れ替わる。更新後のトークンを保存先へ書き戻さないと、次回の起動で失敗する。ローカルのセッションファイルでは、書き戻されること（更新時刻と refresh token の変化）を確認した。
- Cloud Run 版はトークンを Secret Manager に置き、更新時に新バージョンとして書き戻す実装。実際に書き戻されたかはまだ確認していない（初期バージョンのまま、1 時間以上経ってからの利用で確認する）。
- claude.ai のカスタムコネクタは OAuth（Dynamic Client Registration＋PKCE、protected-resource metadata）を要求する。Cloud Run の IAM 認証は通れないため、サーバ側に所有者専用の OAuth を実装した（リダイレクト先は claude.ai のコールバックだけ許可、ログインは所有者のパスフレーズ）。
- 公開リポなので、サービスの URL・GCP プロジェクト名・シークレットはこのリポにも MCP リポにも書かない。

## 検証用スクリプト（このリポジトリ）

- `probe_capabilities.py` … セッショントークンで各車両の capability を取得（読み取り専用）。
- `send_route.py` … `ROUTE_CALCULATE` のテスト送信。デフォルト dry-run、`--send` で実送信。
- `send_guidance.py` … `GUIDANCE_START`（多拠点ルートの「車に送信」）のテスト送信。デフォルト dry-run、`--send` で実送信。`--from-guidance-json <file>` で §13.4 一致の本文をそのまま送信、`--with-route-calc` で `ROUTE_CALCULATE` を先に実行、`--start`/`--soc` で計算パラメータ指定。**ライブ送信成功は §13.5。**
- `porsche_api.py` … 認証済みライブ・ヘルパ（トークン自動リフレッシュ＋生ステータス/ボディ表示）。
  - `vehicles` … 車両一覧（読み取り）。
  - `charging-search LAT LON [RADIUS_M]` … 充電 POI の perimeter 検索（読み取り・9.1 で確認済み）。
  - `call METHOD PATH [JSON]` … 汎用。`GET` は自由。書き込み系（`POST` 等=車両コマンド）はユーザがボディを確認した後 `--yes-i-reviewed-this` を付けた時のみ実行。
- いずれもコンテナ内で `python /workspace/<script>` 実行。認証は `porsche.session`（トークン）読み取りのみ。
