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

## 検証用スクリプト（このリポジトリ）

- `probe_capabilities.py` … セッショントークンで各車両の capability を取得（読み取り専用）。
- `send_route.py` … `ROUTE_CALCULATE` のテスト送信。デフォルト dry-run、`--send` で実送信。
- どちらもコンテナ内で `python /workspace/<script>` 実行。認証は `porsche.session`（トークン）読み取りのみ。
