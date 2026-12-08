# Porsche Connect API サーフェス（com.porsche.one 21.26.48）

[English](API_SURFACE.md) | **日本語**

逆コンパイル結果 `~/apk/porsche-one-21.26.48/out/` より。
抽出元: `de/porsche/mobile/paf/service/vehicle/network/u.java`、
`de/porsche/app/api/connect/vehicledata/model/{CommandType,MeasurementType}.java`。

- ベース URL（環境別、`domain/connect/common/util/b.java` などの DI で設定）
  - 本番: `https://api.ppa.porsche.com/app/connect`
  - pre: `https://api.pre.ppa.porsche.com/app/connect`
  - staging: `https://api.staging.ppa.porsche.com/app/connect`
- 共通ヘッダ: `apikey` / `X-API-KEY: app-<key>`、`Authorization: Bearer <token>`、`User-Agent`、client-id

---

## エンドポイント一覧

| メソッド | パス | 用途 |
|---|---|---|
| GET | `/v1/state` | サービス/全体状態 |
| GET | `/v1/vehicles` | ログインユーザの車両一覧 |
| GET | `/v1/vehicles/{VIN}` | **データ取得＋能力確認**（クエリ `mf` / `cf` / `wakeUpJob`） |
| GET | `/v1/vehicles/{VIN}/pictures?size=N` | 車両画像 |
| GET | `/v1/vehicles/{VIN}/commands/{commandId}` | コマンド実行状態のポーリング |
| POST | `/v1/vehicles/{VIN}/commands` | コマンド送信（body = 型付きコマンド JSON） |
| PUT | `/v1/vehicles/{VIN}/customname` | 車両の表示名変更 |

### 「どれが使えるか」を調べる中核: `GET /v1/vehicles/{VIN}`
クエリパラメータ（複数可・繰り返し指定）:
- `mf=<MeasurementType>` … 取得したい計測値（例 `mf=BATTERY_LEVEL&mf=MILEAGE`）
- `cf=<CommandType>` … 能力を確認したいコマンド（例 `cf=LOCK&cf=ROUTE_CALCULATE`）
- `wakeUpJob=<id>` … 車両を起こすジョブ指定（任意）

→ レスポンスに各 measurement の値と、各 command の capability（利用可否・ライセンス状態）が返る。
これが「自分の車で実際に使える API」を判定する正規の方法。

---

## コマンド一覧（`CommandType` / POST `/commands` の `type`）

全70種。`payload` は各コマンド専用（`<Name>CommandPayload`）。

**ロック/開閉**: `LOCK`, `UNLOCK`, `TRUNK_UNLOCK`, `WINDOWS_SUNROOF_OPEN`, `WINDOWS_SUNROOF_CLOSE`, `WINDOWS_SUNROOF_VENT`
**空調/暖機**: `REMOTE_CLIMATIZER_START`, `REMOTE_CLIMATIZER_STOP`, `REMOTE_HEATING_START`, `REMOTE_HEATING_STOP`, `REMOTE_ACV_START`, `REMOTE_ACV_STOP`
**充電**: `CHARGING_START`, `CHARGING_STOP`, `DIRECT_CHARGING_START`, `DIRECT_CHARGING_STOP`, `CHARGING_SETTINGS_EDIT`, `CHARGING_SETTINGS_AUTOPLUG_EDIT`, `CHARGING_SETTINGS_BATTERYCAREMODE_EDIT`, `CHARGING_SETTINGS_AC_CURRENT_LIMIT_EDIT`, `CHARGING_SETTINGS_CERTIFICATES_RESET`, `CHARGING_PROFILES_EDIT`, `BIDIRECTIONAL_CHARGING_V2L_ABSENCE_EDIT`, `DEPARTURES_EDIT`, `TIMERS_EDIT`, `TIMERS_DISABLE`
**ナビ/目的地**: `ROUTE_CALCULATE`, `GUIDANCE_START`, `GUIDANCE_SETTINGS_EDIT`, `POI_SEND_TO_CAR`, `POI_SEARCH`, `DESTINATIONS_EDIT`, `DESTINATIONS_DELETE`, `CS_DESTINATION_SYNC`, `SPIDERMAP`
**警報/防犯**: `HONK_FLASH`, `SPEED_ALARMS_EDIT`, `LOCATION_ALARMS_EDIT`, `VALET_ALARM_EDIT`, `VALET_ALARM_DISABLE`, `VTS_MODE_EDIT`, `VTS_CONFIGURATION_EDIT`, `B_CALL_TRIGGER`, `DASHCAM`
**鍵(MDK/BLE)**: `BLEID_DEVICEKEY_UPLOAD`, `BLEID_AGREEMENT_GIVE`, `BLEID_AGREEMENT_REVOKE`, `MDK_UNPAIR`, `MDK_CARD_DISABLE`
**OTA/整備**: `OTA_CONSENT_GIVE`, `OTA_CONSENT_REVOKE`, `OTA_UPDATE_REMOTE_START`, `SERVICE_PREDICTIONS_RESET`, `SERVICE_PREDICTIONS_VISIBILITY_EDIT`, `REMOTE_REPAIR_GIVE_CONSENT`, `REMOTE_REPAIR_CLOSE_SESSION`, `HIBERNATION_MODE_START`, `HIBERNATION_MODE_STOP`
**S-PIN/アカウント**: `SPIN_CHALLENGE`, `SPIN_VALIDATION`, `CS_PCM_ACCOUNT_SERVICES`, `CS_YOUNITED`, `CS_ACCOUNT_FEDERATION`, `CS_APP_SHOP_ENABLE`, `CS_APP_SHOP_UPLOAD`, `CS_DATA_PASS`, `CS_CUSTOMER_CONNECTIVITY_DEVICE`, `CS_PILOTED_PARKING`
**アプリストア**: `APP_STORE_MANAGE_INSTALLED_APPS`, `APP_STORE_APP_DETAIL_FETCH`

> 多くの車両操作系（ロック・充電開始など）は実行前に `SPIN_CHALLENGE` → `SPIN_VALIDATION`
> で S-PIN 検証が必要（payload の `spin: {hash, challenge}` と連動）。

---

## 計測値一覧（`MeasurementType` / GET の `mf`）

全91種。主なもの:

**バッテリー/航続**: `BATTERY_LEVEL`, `BATTERY_CONDITION`, `BEM_LEVEL`, `E_RANGE`, `FUEL_LEVEL`, `FUEL_RESERVE`, `CHARGING_RATE`, `CHARGING_SUMMARY`, `CHARGING_SETTINGS`, `CHARGING_PROFILES`, `CHARGING_SESSION`, `CHARGING_SESSION_HISTORY`, `DIRECT_CHARGING`, `BIDIRECTIONAL_CHARGING`, `DEPARTURES`, `TIMERS`
**位置/走行**: `GPS_LOCATION`, `MILEAGE`, `TRIP_STATISTICS_SHORT_TERM`, `TRIP_STATISTICS_LONG_TERM`, `TRIP_STATISTICS_CYCLIC`, `TRIP_STATISTICS_MONTHLY_REPORT`（+ 各 `_HISTORY`）
**開閉状態**: `LOCK_STATE_VEHICLE`, `OPEN_STATE_DOOR_*`(4), `OPEN_STATE_WINDOW_*`(4), `OPEN_STATE_LID_FRONT/REAR`, `OPEN_STATE_SUNROOF`, `OPEN_STATE_SUNROOF_REAR`, `OPEN_STATE_TOP`, `OPEN_STATE_SPOILER`, `OPEN_STATE_SERVICE_FLAP`, `PARKING_BRAKE`, `PARKING_LIGHT`
**空調**: `HVAC_SUMMARY`
**タイヤ**: `TIRE_PRESSURE_FRONT_LEFT/RIGHT`, `TIRE_PRESSURE_REAR_LEFT/RIGHT`
**整備/オイル**: `OIL_LEVEL_CURRENT/MAX/MIN_WARNING`, `OIL_SERVICE_RANGE/TIME`, `MAIN_SERVICE_RANGE/TIME`, `INTERMEDIATE_SERVICE_RANGE/TIME`, `SERVICE_PREDICTIONS`, `INSTRUMENT_CLUSTER_ALERTS`
**防犯/警報**: `ALARM_STATE`, `THEFT_STATE`, `CAR_ALARMS_HISTORY`, `SPEED_ALARMS`(+`_HISTORY`), `LOCATION_ALARMS`(+`_HISTORY`), `VALET_ALARM`(+`_HISTORY`), `VTS_MODES`, `VTS_CONFIGURATION`, `VTS_CERTIFICATE_LIST`
**ナビ/目的地**: `DESTINATIONS`, `GUIDANCE_SETTINGS`
**鍵(MDK)**: `MDK_ACTIVATION_STATE`, `MDK_CARD_STATE`, `MDK_PAIRING_STATE`, `MDK_PAIRING_PASSWORD`, `BLEID_DDADATA`, `PAIRING_CODE`
**その他**: `CONNECT_CONTRACT`, `GLOBAL_PRIVACY_MODE`, `GLOBAL_TIMESTAMP`, `TIMEZONE`, `REMOTE_ACCESS_AUTHORIZATION`, `REMOTE_REPAIR`, `HIBERNATION_MODE`, `OTA_CONSENT_STATUS`, `OTA_UPDATE_DETAILS`, `SIRIUS_XM_SUBSCRIPTION`, `APP_STORE_*`

---

## 他に存在する API（別ホスト）

| 用途 | ベース URL |
|---|---|
| POI 検索 | `https://api.ppa.porsche.com/app/poi-search/poi-api-porsche/v1/pois` |
| Push 登録 | `https://api.ppa.porsche.com/app/push/v1` |
| 決済 | `https://api.pay.porsche.com/payments/v1` |
| 規約 | `https://api.terms.porsche.com` |
| Connect Store | `https://connect-store.porsche.com` |
