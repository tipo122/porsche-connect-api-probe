# Porsche Connect API surface (com.porsche.one 21.26.48)

**English** | [日本語](API_SURFACE.ja.md)

From the decompiled output `~/apk/porsche-one-21.26.48/out/`.
Sources: `de/porsche/mobile/paf/service/vehicle/network/u.java`,
`de/porsche/app/api/connect/vehicledata/model/{CommandType,MeasurementType}.java`.

- Base URLs (per environment, configured by DI in `domain/connect/common/util/b.java` and others)
  - production: `https://api.ppa.porsche.com/app/connect`
  - pre: `https://api.pre.ppa.porsche.com/app/connect`
  - staging: `https://api.staging.ppa.porsche.com/app/connect`
- Common headers: `apikey` / `X-API-KEY: app-<key>`, `Authorization: Bearer <token>`, `User-Agent`, client-id

---

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/v1/state` | Service / overall state |
| GET | `/v1/vehicles` | Vehicles of the logged-in user |
| GET | `/v1/vehicles/{VIN}` | **Data and capability check** (query `mf` / `cf` / `wakeUpJob`) |
| GET | `/v1/vehicles/{VIN}/pictures?size=N` | Vehicle pictures |
| GET | `/v1/vehicles/{VIN}/commands/{commandId}` | Poll a command's execution status |
| POST | `/v1/vehicles/{VIN}/commands` | Send a command (body = typed command JSON) |
| PUT | `/v1/vehicles/{VIN}/customname` | Change the vehicle's display name |

### The key call for "what can I use": `GET /v1/vehicles/{VIN}`
Query parameters (repeatable):
- `mf=<MeasurementType>` … measurements to fetch (e.g. `mf=BATTERY_LEVEL&mf=MILEAGE`)
- `cf=<CommandType>` … commands whose capability to check (e.g. `cf=LOCK&cf=ROUTE_CALCULATE`)
- `wakeUpJob=<id>` … job that wakes the vehicle (optional)

→ The response holds each measurement's value and each command's capability (availability, license state).
This is the proper way to find out which APIs actually work for your car.

---

## Commands (`CommandType` / `type` of POST `/commands`)

70 in total. Each `payload` is command-specific (`<Name>CommandPayload`).

**Locking / opening**: `LOCK`, `UNLOCK`, `TRUNK_UNLOCK`, `WINDOWS_SUNROOF_OPEN`, `WINDOWS_SUNROOF_CLOSE`, `WINDOWS_SUNROOF_VENT`
**Climate / pre-heating**: `REMOTE_CLIMATIZER_START`, `REMOTE_CLIMATIZER_STOP`, `REMOTE_HEATING_START`, `REMOTE_HEATING_STOP`, `REMOTE_ACV_START`, `REMOTE_ACV_STOP`
**Charging**: `CHARGING_START`, `CHARGING_STOP`, `DIRECT_CHARGING_START`, `DIRECT_CHARGING_STOP`, `CHARGING_SETTINGS_EDIT`, `CHARGING_SETTINGS_AUTOPLUG_EDIT`, `CHARGING_SETTINGS_BATTERYCAREMODE_EDIT`, `CHARGING_SETTINGS_AC_CURRENT_LIMIT_EDIT`, `CHARGING_SETTINGS_CERTIFICATES_RESET`, `CHARGING_PROFILES_EDIT`, `BIDIRECTIONAL_CHARGING_V2L_ABSENCE_EDIT`, `DEPARTURES_EDIT`, `TIMERS_EDIT`, `TIMERS_DISABLE`
**Navigation / destinations**: `ROUTE_CALCULATE`, `GUIDANCE_START`, `GUIDANCE_SETTINGS_EDIT`, `POI_SEND_TO_CAR`, `POI_SEARCH`, `DESTINATIONS_EDIT`, `DESTINATIONS_DELETE`, `CS_DESTINATION_SYNC`, `SPIDERMAP`
**Alarms / security**: `HONK_FLASH`, `SPEED_ALARMS_EDIT`, `LOCATION_ALARMS_EDIT`, `VALET_ALARM_EDIT`, `VALET_ALARM_DISABLE`, `VTS_MODE_EDIT`, `VTS_CONFIGURATION_EDIT`, `B_CALL_TRIGGER`, `DASHCAM`
**Keys (MDK/BLE)**: `BLEID_DEVICEKEY_UPLOAD`, `BLEID_AGREEMENT_GIVE`, `BLEID_AGREEMENT_REVOKE`, `MDK_UNPAIR`, `MDK_CARD_DISABLE`
**OTA / service**: `OTA_CONSENT_GIVE`, `OTA_CONSENT_REVOKE`, `OTA_UPDATE_REMOTE_START`, `SERVICE_PREDICTIONS_RESET`, `SERVICE_PREDICTIONS_VISIBILITY_EDIT`, `REMOTE_REPAIR_GIVE_CONSENT`, `REMOTE_REPAIR_CLOSE_SESSION`, `HIBERNATION_MODE_START`, `HIBERNATION_MODE_STOP`
**S-PIN / account**: `SPIN_CHALLENGE`, `SPIN_VALIDATION`, `CS_PCM_ACCOUNT_SERVICES`, `CS_YOUNITED`, `CS_ACCOUNT_FEDERATION`, `CS_APP_SHOP_ENABLE`, `CS_APP_SHOP_UPLOAD`, `CS_DATA_PASS`, `CS_CUSTOMER_CONNECTIVITY_DEVICE`, `CS_PILOTED_PARKING`
**App store**: `APP_STORE_MANAGE_INSTALLED_APPS`, `APP_STORE_APP_DETAIL_FETCH`

> Many vehicle operations (locking, starting charging, etc.) need S-PIN verification first, `SPIN_CHALLENGE` → `SPIN_VALIDATION`
> (tied to `spin: {hash, challenge}` in the payload).

---

## Measurements (`MeasurementType` / `mf` of GET)

91 in total. The main ones:

**Battery / range**: `BATTERY_LEVEL`, `BATTERY_CONDITION`, `BEM_LEVEL`, `E_RANGE`, `FUEL_LEVEL`, `FUEL_RESERVE`, `CHARGING_RATE`, `CHARGING_SUMMARY`, `CHARGING_SETTINGS`, `CHARGING_PROFILES`, `CHARGING_SESSION`, `CHARGING_SESSION_HISTORY`, `DIRECT_CHARGING`, `BIDIRECTIONAL_CHARGING`, `DEPARTURES`, `TIMERS`
**Location / driving**: `GPS_LOCATION`, `MILEAGE`, `TRIP_STATISTICS_SHORT_TERM`, `TRIP_STATISTICS_LONG_TERM`, `TRIP_STATISTICS_CYCLIC`, `TRIP_STATISTICS_MONTHLY_REPORT` (+ each `_HISTORY`)
**Open state**: `LOCK_STATE_VEHICLE`, `OPEN_STATE_DOOR_*`(4), `OPEN_STATE_WINDOW_*`(4), `OPEN_STATE_LID_FRONT/REAR`, `OPEN_STATE_SUNROOF`, `OPEN_STATE_SUNROOF_REAR`, `OPEN_STATE_TOP`, `OPEN_STATE_SPOILER`, `OPEN_STATE_SERVICE_FLAP`, `PARKING_BRAKE`, `PARKING_LIGHT`
**Climate**: `HVAC_SUMMARY`
**Tyres**: `TIRE_PRESSURE_FRONT_LEFT/RIGHT`, `TIRE_PRESSURE_REAR_LEFT/RIGHT`
**Service / oil**: `OIL_LEVEL_CURRENT/MAX/MIN_WARNING`, `OIL_SERVICE_RANGE/TIME`, `MAIN_SERVICE_RANGE/TIME`, `INTERMEDIATE_SERVICE_RANGE/TIME`, `SERVICE_PREDICTIONS`, `INSTRUMENT_CLUSTER_ALERTS`
**Security / alarms**: `ALARM_STATE`, `THEFT_STATE`, `CAR_ALARMS_HISTORY`, `SPEED_ALARMS`(+`_HISTORY`), `LOCATION_ALARMS`(+`_HISTORY`), `VALET_ALARM`(+`_HISTORY`), `VTS_MODES`, `VTS_CONFIGURATION`, `VTS_CERTIFICATE_LIST`
**Navigation / destinations**: `DESTINATIONS`, `GUIDANCE_SETTINGS`
**Keys (MDK)**: `MDK_ACTIVATION_STATE`, `MDK_CARD_STATE`, `MDK_PAIRING_STATE`, `MDK_PAIRING_PASSWORD`, `BLEID_DDADATA`, `PAIRING_CODE`
**Other**: `CONNECT_CONTRACT`, `GLOBAL_PRIVACY_MODE`, `GLOBAL_TIMESTAMP`, `TIMEZONE`, `REMOTE_ACCESS_AUTHORIZATION`, `REMOTE_REPAIR`, `HIBERNATION_MODE`, `OTA_CONSENT_STATUS`, `OTA_UPDATE_DETAILS`, `SIRIUS_XM_SUBSCRIPTION`, `APP_STORE_*`

---

## Other APIs (other hosts)

| Purpose | Base URL |
|---|---|
| POI search | `https://api.ppa.porsche.com/app/poi-search/poi-api-porsche/v1/pois` |
| Push registration | `https://api.ppa.porsche.com/app/push/v1` |
| Payments | `https://api.pay.porsche.com/payments/v1` |
| Terms | `https://api.terms.porsche.com` |
| Connect Store | `https://connect-store.porsche.com` |
