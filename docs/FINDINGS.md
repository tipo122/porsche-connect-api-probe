# Porsche Connect API 解析メモ（リバースエンジニアリング）

> 解析対象: Android アプリ `com.porsche.one` v21.26.48（APKMirror の `.apkm` 内 `base.apk`）
> 手法: `jadx` で逆コンパイル → ソース/リソース/同梱モックを grep。
> 補助: Python ライブラリ `pyporscheconnectapi`（`cjne/pyporscheconnectapi`, PyPI v0.2.11）。
> ※本ファイルは解析記録。個人情報（VIN 等）は記載しない。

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

アプリの「車に送る」ボタンは `POI_SEND_TO_CAR` ではなく **`DESTINATIONS_EDIT`** を使う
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
- → **名前付きで目的地をナビに出すのは `ROUTE_CALCULATE`（座標のみ）ではなく `DESTINATIONS_EDIT`。**

## 5. 充電場所の明示指定

- payload 上の指定箇所: `chargingDestination.chargingParkId`、`additionalWaypoints[].chargingParkID`。
- **ID は任意文字列ではなく Porsche の充電DB由来**（`chargingParkUuid` / `chargingParkExternalId`）。
- 取得元: ①`ROUTE_CALCULATE` の応答（各充電ストップのID）②POI/充電器検索（下記）。
- `minChargeAtDestinationInSoC` 等だけ指定すれば**サーバが充電を自動計画**（ID指定不要）。固定したいときだけIDを明示。

## 6. 解決（ジオコーディング/充電器検索）に使うAPI

アプリは Google を直接叩かず、**Porsche バックエンド経由**で解決している。

| 目的 | エンドポイント | 返り |
|---|---|---|
| 目的地検索(名前/住所→座標) | `POST …/app/poi-search/poi-api-porsche/v1/pois/search` | `PoiSearchResultItem`: name, 座標, `vwPoiReference`/`googleReference`, `chargingAvailability{status,availablePoints,totalPoints,maxPowerKw}` |
| 充電器検索 | `…/app/…/chargepoint/v1/DE/de_DE/chargepoints/bysearchfilter` ほか `chargepointgeodatasummary`, `start/adHoc/` | 充電器詳細・ID・空き・出力 |
| ルート＋充電計画 | `POST …/connect/v1/vehicles/{VIN}/commands`（ROUTE_CALCULATE） | ルート＋充電ストップ(ID付き) |

- POI検索入力: `SearchToken{type,value}`（テキスト）/ `SearchArea{corners}` / `SearchCoordinate{lat,lon}` / `SearchFilter`。
- 返る `vwPoiReference` / `chargingParkUuid` が `DESTINATIONS_EDIT` / `ROUTE_CALCULATE` の payload にそのまま入る（ID が噛み合う）。

## 7. コマンド / 計測値の全種別

- `CommandType`: 70種（`de/porsche/app/api/connect/vehicledata/model/CommandType.java`）。
- `MeasurementType`: 91種（同 `MeasurementType.java`）。
- 全一覧は `docs/API_SURFACE.md`（別途）または逆コンパイル結果を参照。主なもの:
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
  - `perimeter = {center:{lat,lon}, radius:<m>, includeRealRoadWeights?, orderByDistance?}` … **ライブ確認済み**。例: 東京駅(35.681236,139.767125) 半径3000m → `HTTP 200`・充電POI 112件（日本語名・座標・id 付き）。
  - `boundingBox = {northEast:{lat,lon}, southWest:{lat,lon}, includeRealRoadWeights?, orderByDistance?}`。
  - `path = {coordinates:[{lat,lon}], searchDistance, includeRealRoadWeights?, includeRealRoadDetours?, orderByDistance?}`（ルート沿い充電検索）。
  - 取得した POI の `id`（UUID）が充電ウェイポイントの識別子になる（`ROUTE_CALCULATE` の `chargingParkID` 等へ）。
- 認証は `/connect` と同じ: ヘッダ `User-Agent` / `X-Client-ID` / `Authorization: Bearer <token>`（別 apikey 不要で 200）。

### 9.2 地名テキスト検索 = Google Places 委譲（Porsche トークンでは叩けない）
- パッケージ `de.porsche.app.api.placessearch` の DTO に `searchQuery`/`provider`/`placeId`/`attributions`/`websiteUri`/`rating`、フィルタ種別 `ADDRESS`/`CITIES`/`ESTABLISHMENT`/`GEOCODE` があり、**Google Places 系プロバイダ**にアプリが委譲している。
- したがって「東京駅」などの*地名→座標*のジオコーディングは Porsche API では解決できない。MCP/オーケストレータ側では別ジオコーダを使うか、ユーザに座標を確認する（＝必要時に聞く）ステップにする。

### 9.3 結論（オーケストレーションでの役割分担）
- **充電スポットの解決** → Porsche `pois/search`（perimeter/path）をライブで叩いて実データ（id・座標・出力）を得る。捏造しない。
- **目的地の地名解決** → ジオコーダ or ユーザ確認。
- **送信** → `ROUTE_CALCULATE`（座標直指定）／必要に応じ `DESTINATIONS_EDIT`。dry-run → ユーザ確認 → 実送信。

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

## 11. 車への送信/設定コマンド（逆コンパイルで特定。ライブ検証は §12、多拠点ルートの最終結論は §13 参照）

ROUTE_CALCULATE とは別に、実際に車へ反映するコマンドがある（いずれも `…/commands` への `{key,payload}`）。**本物の車への書き込み**なので送信時は要・明示承認。

> ⚠️ 下記 `GUIDANCE_START` について: §12.1 のライブ試行は 424 で通らなかったが、ペイロード/前提不足の可能性があり**対応可否は未確定**。経由地つき多拠点ルートの「車に送信」がクラウド経路かローカル(CARIAD GenX)経路かは**未決定**（**§13** 参照・要実機検証）。

- **`GUIDANCE_START`**（案内開始＝ルートを車に送る）: payload `GuidanceStartCommandPayload` = `{spin, guidanceDestinations[], expirationTime, routeOptions, evRouteOptions}`。
  - `routeOptions` = `{avoidTollRoads, avoidVignette, avoidMotorways, avoidFerries, avoidCarTrains, avoidSeasonallyLimited, preferHighPass, avoidHovLanes}`。
  - `evRouteOptions` = `{tripPlaner(bool), minChargeAtDestination, minChargeAtChargingStops, preferBrandChargingServices, preferPlugAndCharge, preferSelectedPartner, allowChargingPlugAdapter}`。
  - `guidanceDestinations[]` は目的地＋経由地。`Waypoint{waypoint:Point, chargingParkID, waypointType, pauseTimeInSeconds}` で**特定の充電park（UUID）を固定**できる（§6 の UUID が噛み合う）。`tripPlaner` を off にして経由地を完全指定すれば停車地点を固定可能。
- **`DESTINATIONS_EDIT`**（目的地メモリ編集／送る）: payload `DestinationEditCommandPayload` = `{spin, destinationEntry, snapshotId}`。削除は `DestinationDeleteCommandPayload{spin, …}`。
  - 保存目的地は `GET …?mf=DESTINATIONS` で取得でき、`Home` 属性のエントリから自宅座標を解決できる（§オーケストレーション実験で使用）。
- **`GUIDANCE_SETTINGS_EDIT`**: payload = `{spin, avoidedChargingStations, avoidedChargingPointOperators, preferredChargingPointOperators}`（充電事業者の回避/優先の既定設定）。
- **単位（Imperial/Metric）**：`METRIC/IMPERIAL/MPH/KMH/CELSIUS/FAHRENHEIT` はアプリ/車の**表示設定**側で、ROUTE_CALCULATE 応答の数値は常に SI（m, kWh, 秒, ℃）。表示変換はクライアント側で行う。
- **制約**：送信で指定できるのは目的地・経由地（充電park固定）・回避/充電の各制約まで。外部で計算した任意の消費量・充電時間を車に強制する口は無い（充電量/時間は車/プランナーが計算）。

## 12. 送信コマンドのライブ検証と「車に送信」ボタンの解読（2026-12-07）

実際に `…/commands` へ投げて応答を確認し、残りは逆コンパイルで確定した。**本物の車への書き込み**なので送信は要・明示承認。

### 12.1 `GUIDANCE_START`（遠隔での案内強制開始）は通らない
- 構造的に妥当な payload（保存済み Home をそのまま流用）でも **HTTP 424 / `errorCode 44H03`**。
- 車を起こしてオンライン化（connected=true, 電池 66%）しても同じ 424。`evRouteOptions.tripPlaner` を off にした素の構成でも同じ。
- → 400（構造エラー）ではないので封筒・payload 構造は受理されている。コマンドレベルの依存失敗で、**遠隔での案内強制開始はこの車/APIでは不可**。

### 12.2 `DESTINATIONS_EDIT`（目的地メモリに追加／＝アプリの「保存・送信」の実体）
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
- `DESTINATIONS_EDIT` は車のPCMが適用するが、追加自体はクラウドの目的地メモリに入る（車はこれを同期して受信）。

### 12.3 POIカードの「Send to vehicle」= poi-sync サービス + 同期トリガーの2段
`places/map/poisync/l0.java`（成功トースト `explore_poiCardSendToVehicleMessage…` を出す本体）は `/commands` ではなく専用の **poi-sync サービス**（`de.porsche.app.api.poisync.*`）を使う:
1. POI/ルートを poi-sync クラウドへアップロード。`Provider`={OFFROAD, GOOGLE, **PCS**, **POIM**, AMAP_*}。`common` に `Waypoint(chargingStationInfo)` と `stopoverMinSoC`/`destinationMinSoC` があり、**充電ストップとSoC条件付きのルートを丸ごと送れる**。
2. その後 `CS_DESTINATION_SYNC`（空ペイロード）を `/commands` に投げ、車のPCMに「取りに来い」と促す。実装 `domain/connect/destinationsync/f.java`、`DEBUG_DISABLE_DESTINATION_SYNC` トグルで抑止可能。
- `CS_DESTINATION_SYNC` を**単発で投げると HTTP 400 `errorCode 10_01`**。これは前段のアップロードが無い（同期する対象が無い）ため。封筒の問題ではない。汎用発行器 `domain/connect/vehicledata/service/q.a(vin, CommandType, OnForeground)` 経由で、payload は `EmptyPayload{spin?}`。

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
- テストで追加した目的地が 2件メモリに残存: `MCP TEST`(Las Vegas, 以前) と `MCP ROUTE TEST`(Las Vegas, 今回)。不要なら §12.4 の `DESTINATIONS_DELETE` で各 uuid を指定して削除する。

## 13. 多拠点ルートの「車に送信」の経路 — アプリはクラウド非経由と実機確認（ローカル送信そのものは直接未観測、2026-12-07）

> 本節は当初「クラウド不可・CARIAD GenX ローカルで確定」と記述 → 根拠不十分として一度中立化 → その後 **13.3 のテスト#2（アプリ実通信の採取）を Android エミュレータで実施**し、**アプリの「車に送信」はPorscheクラウドへ一切通信しない**ことを実機トラフィックで確認した。
> 直接確認できたのは「**クラウドに送っていない**」事実であり、ローカル送信（GenX/BLE）そのものは実車・BLEの無いエミュレータでは直接観測していない。

### 13.1 確定している事実
- **(a) 実地観測**: 順序つき多拠点ルートを実車に送信し、送信前後＋7.5分後の計測値を比較（読み取りのみ）。`DESTINATIONS` は **snapshotId 不変**（`28d8d192…` 固定）・エントリ増減/順序変更ゼロ（差分は Google 参照 `expirationTime` の揺れのみ）、`DEPARTURES`/`GPS_LOCATION` も内容同一。→ **多拠点ルートは目的地メモリ(`DESTINATIONS`)には保存されない。**
- **(b) 静的解析**: CARIAD GenX の近接リンクが実在する。TCPプランナのルート画面 `.../turbochargingplanner/route/view/f.java` が GenX BLE スタック（`BluetoothClient`/`ChannelConfig`/`EdDSASigning`/`keyexchange.*`/`RhmiService`）を取り込み、実コードに **BLE GATT 書き込み**と `sendData(): … to '<VIN>'`（生バイト送出）が存在。`TransportType={BLE,IAP2,WiFi}`（近接のみ）、`Antenna={INNER,OUTER}`。目的地は RHMI アプリ `MyDestinationsPorsche.rhmiapp` でPCMに供給（`MyDestinationsProvider.getDestinations()` を公開し車が読む）。
- **(c) 静的解析（弱い否定）**: 送出系ドメイン（guidancesync/destinationsync/poisync）の**限定的な**検索ではクラウドPOSTが見つからなかった。

### 13.1b 実機アプリ通信の採取（2026-12-07、実施済み・決定的）

**環境**: Android エミュレータ（API 34 / arm64 / Google APIs）、`com.porsche.one` v21.26.48、実アカウントでログイン。frida 16.7.19 で TLS ピンニング無効化（okhttp `CertificatePinner`/`TrustManager` ＋ ランタイム CA 注入）、mitmproxy で全 HTTPS を復号・記録。全 TCP 接続を proxy にリダイレクト。

**キャプチャ健全性の検証（重要）**:
- **本丸 `api.ppa.porsche.com/app/connect/v1/*`（コマンド/ルート/目的地が通る API）は 0 失敗で復号**（`vehicles`, `vehicles/{VIN}`, `mobile/clientId`, `vehicles/{VIN}/pictures`=200、`push/v1/subscriptions`=204）。ユーザの車両データ更新操作で**リアルタイム復号を実証**。
- 他に `api.emea.gravity.porsche.com`, `api.profile.porsche.com`, `api.track-your-dream.porsche.com`, `api.eu.charging.porsche-mobility.com` 等も復号成功。
- 復号できないPorscheホストもある（`checks.ppa.porsche.com`〔接続チェック〕, `identity.porsche.com`〔認証〕, `assets.identity.porsche.com`, `api.aftersales.porsche.com` は別の厳格ピンニングでハンドシェイク失敗）が、**これらはルート/コマンドの送信先ではない**。かつ**ピン済みホストでも接続すれば `server connect` の痕跡が残る**。

**観測結果（「車に送信」ボタン）**:
| 操作 | 成功バナー | Porscheクラウドへの通信 | *.porsche.* への接続（ピン済み含む） |
|---|---|---|---|
| 多拠点（順序つき）ルート送信 | `route has been sent` | **ゼロ** | **ゼロ** |
| 単一目的地 送信 | `the destination was sent` | **ゼロ** | **ゼロ** |

- 2種のバナーが異なる＝内部処理は別だが、**どちらもクラウド非経由**。
- 単一目的地は初回 `Try again`（失敗）→ 再試行で成功。いずれも**ネットワーク通信ゼロ** → 成否は**ローカル状態依存**（クラウド到達性は常に正常だったのに失敗した＝クラウド経路ではない）。
- 送信の瞬間、復号可能な `api.ppa.porsche.com` にも、復号不可のピン済みPorscheホストにも、**どこにも接続していない**（痕跡ゼロ）。

**ルートプランニング（経路計算）の経路**:
- 充電ストップ付き経路計算は **Google `geomobileservices-pa.googleapis.com`**（Google Maps EV ルーティング）で実行。目的地候補/詳細は Google Places（`maps.googleapis.com`）。**プランニング中もPorscheクラウドへのアクセスは皆無**。
- Google ルーティングは Google 一次ピンニングで本文復号は不可だが、**接続試行は `server connect`＋`handshake failed` として確実に捕捉**＝「アプリがクラウドを叩けば必ず痕跡が残る」ことの対照実証。

**結論（この採取から言えること）**: アプリの「車に送信」は**単一・多拠点ともPorscheクラウドへ一切通信しない**。クラウドの案内コマンド（`GUIDANCE_START` 等）で送っている可能性は**実機トラフィックで否定**された。13.1(a) の「送信後 `DESTINATIONS` 不変」も、「クラウドの別領域に保存」ではなく「**そもそもクラウドに触れていない**」で説明される。

**留保**:
- ローカル送信（GenX/BLE/IAP2）そのものは実車・BLEの無いエミュレータでは**直接観測していない**。直接確認できたのは「クラウド非経由」の事実のみ。
- QUIC/UDP(443) は proxy で捕捉されないが、アプリの観測された通信（Google ルーティング含む）はすべて **TCP** であり、Send だけ QUIC で抜ける可能性は極めて低い。
- 単一アプリバージョン・単一環境での結果。

### 13.2 まだ断定できない点（13.1b 実施後に残るもの）

> 13.1b の実機採取により、当初ここに挙げていた「observation が local/cloud を区別できない」「GUIDANCE_START 等のクラウド送信の可能性」は**解消**した（アプリはクラウド非経由と確認）。以下は 13.1b 実施後も残る、本当に未確定な点のみ。

- **ローカル送信そのものの直接観測はできていない。** エミュレータに実車・BLE が無いため、GenX のどのトランスポート（BLE / IAP2 / WiFi）で、どの形式で送出されるかは未確認。静的解析（13.1(b)）で BLE GATT 書き込み・`sendData()` の存在は確認済みだが、実送出の採取は未実施。
- **QUIC/UDP の完全排除はしていない**（ただし観測された通信は全て TCP であり可能性は極めて低い、13.1b 留保参照）。
- **単一アプリバージョン・単一環境**での結果であり、他バージョン/地域での一般化は未検証。
- （参考）**以前の `GUIDANCE_START` 424 判定**: アプリがそもそもこの経路を使っていないことが分かったため、MCP での可否は別途ペイロードを揃えた直接検証が必要（13.3-3）。

### 13.3 決着させる実機テスト
1. **未ペアリング端末・遠隔送信**（未実施）: 車と Bluetooth 未接続・車から離れた場所で、同一 Porsche ID の別端末（車に QR ペア未実施が理想）から多拠点ルートを送信 → 車で再現されるか。13.1b でアプリはクラウド非経由と判明したため、**遠隔・未接続では送れない（ローカル接続が必要）という予測の確認テスト**になる。再現されれば予測を覆す重要反証。
2. ~~**アプリ実通信の採取**~~ → **実施済み（13.1b）**: アプリの「車に送信」はPorscheクラウドへ通信せず、プランニングは Google ルーティング経由と確認。
3. **`GUIDANCE_START` を正ペイロードで再試行**（未実施・実送信・要・明示承認）: アプリは使っていないが、クラウド API として多拠点案内投入が可能かは別問題として残る。
4. **ローカル送出の直接採取**（未実施・高難度）: 実車近接で BLE/IAP2 のトラフィックを採取し、GenX 送出フォーマットを特定。

### 13.4 現時点で確定して言えること
- **アプリの「車に送信」（単一・多拠点とも）はPorscheクラウドを一切使わない**（13.1b 実機確認）。＝ クラウド MCP はアプリと同じ「Send to car」を再現できない。
- **ルートプランニング（充電最適化含む）は Google ルーティング**（`geomobileservices-pa.googleapis.com`）で行われ、Porscheクラウドではない。
- 一方、**クラウド遠隔で確実に投入できるのは単一目的地**（`DESTINATIONS_EDIT` ＋ `CS_DESTINATION_SYNC`、ライブ検証済・§12）。これはアプリの Send ボタンとは**別経路**で存在する。
- **多拠点の順序ルートにはクラウド遠隔の等価経路が見つかっていない**（アプリはローカル送信、クラウド API では未発見）。MCP 実装は当面、単一目的地のクラウド投入＋`ROUTE_CALCULATE` 計算を前提とし、多拠点のクラウド送信可否は 13.3-3 の直接検証に委ねる。

> 検証スクリプト: `scratchpad/snapshot.py`（計測値の読み取り専用スナップショット・差分観測用。VINは出力でマスク）。
> 13.1b の採取環境・手順はセッションのスクラッチパッドに保存（エミュレータ＋frida 16.7.19 unpinning＋mitmproxy。`flows.mitm` 等）。恒久保存が必要なら別途リポジトリに手順を起こす。

## 検証用スクリプト（このリポジトリ）

- `probe_capabilities.py` … セッショントークンで各車両の capability を取得（読み取り専用）。
- `send_route.py` … `ROUTE_CALCULATE` のテスト送信。デフォルト dry-run、`--send` で実送信。
- `porsche_api.py` … 認証済みライブ・ヘルパ（トークン自動リフレッシュ＋生ステータス/ボディ表示）。
  - `vehicles` … 車両一覧（読み取り）。
  - `charging-search LAT LON [RADIUS_M]` … 充電 POI の perimeter 検索（読み取り・9.1 で確認済み）。
  - `call METHOD PATH [JSON]` … 汎用。`GET` は自由。書き込み系（`POST` 等=車両コマンド）はユーザがボディを確認した後 `--yes-i-reviewed-this` を付けた時のみ実行。
- いずれもコンテナ内で `python /workspace/<script>` 実行。認証は `porsche.session`（トークン）読み取りのみ。
