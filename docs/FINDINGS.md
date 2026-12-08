# Porsche Connect API analysis notes (reverse engineering)

**English** | [日本語](FINDINGS.ja.md)

> Target: Android app `com.porsche.one` v21.26.48 (`base.apk` inside the APKMirror `.apkm`)
> Method: decompile with `jadx` → grep the sources, resources and bundled mocks.
> Helper: the Python library `pyporscheconnectapi` (`cjne/pyporscheconnectapi`, PyPI v0.2.11).
> This file is an analysis record. It contains no personal information (VINs, etc.).

## Start here: what we know (as of 2026-12-08)

**Bottom line**: creating a route with an EV charging plan from a conversation with Claude and sending it to the real Taycan's PCM navigation **works**. From the Claude voice mode on iPhone / CarPlay, through conversation alone, it reads the status → plans the route → gets spoken confirmation → sends to the real car's navigation → and the car actually navigates. The implementation is the separate repository [porsche-connect-mcp](https://github.com/tipo122/porsche-connect-mcp) (an MCP server running on Cloud Run as a claude.ai custom connector with OAuth). What we learned from running it is in §14.

### Confirmed

| Topic | Conclusion | Details |
|---|---|---|
| Sending a route to the car | Two requests in a row: `ROUTE_CALCULATE` → `GUIDANCE_START`. Both are `POST …/vehicles/{VIN}/commands`, answered synchronously with `result:"PERFORMED"` | §13.4, §13.5 |
| `ROUTE_CALCULATE` | Only calculates and returns a plan; nothing appears on the navigation. Without `currentChargeInSoC` and `minChargeAtDestinationInSoC` / `minChargeAtChargingStopsInSoC` it returns 400 `45F01` | §10, §13.5 |
| `GUIDANCE_START` 424 | Two causes: (1) no preceding `ROUTE_CALCULATE`, (2) the final destination's address tokens (city/street/postCode/state/country/countryCode) are empty. With a complete address and `isUserCreated:true` it succeeds | §13.5, §13.6 |
| Appearing on the PCM | The sent route appears on the PCM navigation and can be driven as is | §13.3, §14 |
| Place name → coordinates | Not possible with the Porsche API (the app delegates to Google Places). With coordinates and address tokens from an external geocoder (Nominatim), sending works | §9.2, §14 |
| Charging POI search | `POST …/pois/search` with perimeter / path works. Adding `orderByDistance` gives 400 `10_00`. Each POI has a structured address `location.address` | §9.1, §14 |
| `DESTINATIONS_EDIT` | Adds/edits the destination memory (saved destinations); it is not a route send. For a new entry, omit `uuid` | §12.2 |
| `POI_SEND_TO_CAR` | `NOT_SUPPORTED` on this Taycan. Not used | §8 |
| Auth tokens | The refresh token changes on every refresh. After use, write it back to where it is stored, or the next start fails | §14 |

### Not yet confirmed

- Whether, on a long route, the charging stops appear on the PCM as waypoints (the route itself appearing is confirmed).
- The maximum number of `guidanceDestinations[]`.
- Whether, on Cloud Run, a refreshed Porsche token is written back to Secret Manager as a new version (write-back to a local file is confirmed).
- Whether `GUIDANCE_START` succeeds when the final destination's address tokens are filled with the nearest charger's address from the Porsche POI DB (the MCP server prefers Nominatim and uses this only as a fallback).
- The cause of 400 `10_01` when `CS_DESTINATION_SYNC` is sent on its own. A live run of `DESTINATIONS_DELETE`.
- The concrete values `avoid` / `sectionTypes` / `preferredMSPs` accept.

## 0. Background: two apps / APIs, old and new

| | Old | New (target of this project) |
|---|---|---|
| Package | `com.porsche.connect` | `com.porsche.one` |
| Backend | VW Group `msg` family (`/msg/bs/...`) | `https://api.ppa.porsche.com/app` |
| `ROUTE_CALCULATE` | absent | **present** |

Most community libraries target the old API. `pyporscheconnectapi` targets the **new API**, matching this project.

## 1. Authentication

- OAuth authorization server: `identity.porsche.com` (`/authorize`, `/oauth/token`)
- audience: `https://api.porsche.com` / client_id is built into the app (see `pyporscheconnectapi/const.py`)
- Login is **email + password** (`/u/login/identifier` → `/u/login/password` on `identity.porsche.com`). A **CAPTCHA** may appear.
- The obtained tokens (access/refresh) are cached in a session file → reused afterwards without the password.
- Common API headers: `apikey` / `X-API-KEY: app-<key>`, `Authorization: Bearer <token>`, `User-Agent`, client-id.

## 2. Command endpoint (the core of vehicle operations)

```
POST https://api.ppa.porsche.com/app/connect/v1/vehicles/{VIN}/commands
Body: { "key": "<CommandType>", "payload": { ... } }      # the API uses "key"
→ response { "status": { "id": "...", "result": "ACCEPTED" } }
→ poll GET .../commands/{id} to see when it completes
```
- Per-environment bases: production `api.ppa.porsche.com/app/connect`, pre `api.pre...`, staging `api.staging...`.
- `{VIN}` goes in the path (separate from `vin` inside the payload; sometimes both are present).
- All commands, `POI_SEND_TO_CAR` included, share this single endpoint and are distinguished by `key`.
- Some commands (UNLOCK etc.) need S-PIN verification (`SPIN_CHALLENGE` → `SPIN_VALIDATION`). Navigation commands (`ROUTE_CALCULATE`) don't.
- The navigation commands `ROUTE_CALCULATE` / `GUIDANCE_START` answer synchronously with `PERFORMED` instead of `ACCEPTED` (§10, §13.5).

Actual code: `_send_command` in `pyporscheconnectapi/remote_services.py`;
in the app, `de/porsche/mobile/paf/service/vehicle/network/u.java`.

## 3. ROUTE_CALCULATE payload

Envelope `{ "type"/"key": "ROUTE_CALCULATE", "payload": {...} }` (on the wire it is `key`).
payload (20 fields, all optional in the schema, kotlinx.serialization):

| Key | Type | Meaning |
|---|---|---|
| `spin` | `{hash, challenge}` | S-PIN hash (not needed for navigation) |
| `locations` | `{start, destination}`, each `{latitude, longitude}` | Start and destination |
| `additionalWaypoints[]` | `{waypoint:{lat,lng}, chargingParkID, waypointType, pauseTimeInSeconds}` | Waypoints / charging stops |
| `chargingDestination` | `{chargingParkId}` | When the destination is a charging station |
| `currentChargeInSoC` | Int | Current SoC % |
| `minChargeAtDestinationInSoC` | Int | Minimum SoC % on arrival |
| `minChargeAtChargingStopsInSoC` | Int | Minimum SoC % at charging stops |
| `arriveAt` / `departAt` | String (ISO 8601) | Desired arrival / departure time |
| `avoid[]` / `sectionTypes[]` | String[] | Avoid conditions, section types (presumably enums) |
| `preferredMSPs[]` / `preferredPlugAndChargeProviders[]` / `nearbyServices[]` | String[] | Preferred charging providers etc. |
| `traffic` | Bool | Consider traffic |
| `vehicleHasPlugAdapter` / `vehicleHasElectricTollCollectionTransponder` | Bool / String | Vehicle equipment |
| `vin` | String | VIN |

- `waypointType` is `"chargingWaypoint"` (charging) / `"stopover"` (ordinary waypoint).
- Response `{formatVersion, routes[], vehicleInformation}`. Each leg's charging info `ChargingInformationAtEndOfLeg` in `routes` has
  `chargingParkUuid` / `chargingParkExternalId` / `chargingParkName` / `chargingParkOperatorName` /
  `chargingParkPowerInkW` / `targetChargeInSoC` / `chargingTimeInSeconds` / `chargingParkLocation{street,city,...}`.
- The app's payload builder: `de/porsche/app/domain/routing/source/paf/f.java`.

## 4. Destination memory = DESTINATIONS_EDIT

> **Correction (settled in §13)**: "Send to vehicle" for a multi-stop route uses `GUIDANCE_START`. `DESTINATIONS_EDIT` edits the destination memory (the list of saved destinations) and does not start guidance. The following is kept as a record of destination-memory editing.

Destination memory is edited with **`DESTINATIONS_EDIT`**, not `POI_SEND_TO_CAR`
(implementation: `de/porsche/app/domain/connect/destinationmemory/l.java`).

```
key = "DESTINATIONS_EDIT"
payload = { "spin": ..., "destinationEntry": {...}, "snapshotId": "<snapshot of the current destination memory>" }
```
- `destinationEntry.destination` holds the **name, address and coordinates**:
  - `tokens{ name, city, street, houseNumber, postCode, category, brand, state }`
  - `locationTokens.namedLocation{ location{latitude,longitude,altitude}, name }`
  - `chargingStationInformation{ chargingPointOperator, maxPowerSupply, plugTypeSet }`
  - `isFromOnlineSearch`, `googleReference`, `vwPoiReference`
- `snapshotId` is read from the current destination memory before sending (optimistic locking).
- Related: `CS_DESTINATION_SYNC` (syncs the destination memory to the car).
- → Saving a named destination is `DESTINATIONS_EDIT`. **Making the navigation guide you is `GUIDANCE_START` (§13).**

## 5. Specifying charging locations explicitly

- Where in the payload: `chargingDestination.chargingParkId`, `additionalWaypoints[].chargingParkID`.
- **The ID is not an arbitrary string; it comes from Porsche's charging database** (`chargingParkUuid` / `chargingParkExternalId`).
- Sources: ① the `ROUTE_CALCULATE` response (an ID per charging stop) ② POI / charger search (below).
- If you only set `minChargeAtDestinationInSoC` etc., **the server plans the charging automatically** (no IDs needed). Give IDs only to pin specific stations.

## 6. APIs used for resolution (geocoding / charger search)

The app does not call Google directly for these; it resolves **through the Porsche backend**.

| Purpose | Endpoint | Returns |
|---|---|---|
| Charging POI search (geographic queries only; cannot turn names/addresses into coordinates = §9.2) | `POST …/app/poi-search/poi-api-porsche/v1/pois/search` | `PoiSearchResultItem`: name, coordinates, `vwPoiReference`/`googleReference`, `chargingAvailability{status,availablePoints,totalPoints,maxPowerKw}` |
| Charger search | `…/app/…/chargepoint/v1/DE/de_DE/chargepoints/bysearchfilter`, also `chargepointgeodatasummary`, `start/adHoc/` | Charger details, IDs, availability, power |
| Route + charging plan | `POST …/connect/v1/vehicles/{VIN}/commands` (ROUTE_CALCULATE) | Route + charging stops (with IDs) |

- POI search inputs: `SearchToken{type,value}` (text) / `SearchArea{corners}` / `SearchCoordinate{lat,lon}` / `SearchFilter`.
- The returned `vwPoiReference` / `chargingParkUuid` go straight into the `DESTINATIONS_EDIT` / `ROUTE_CALCULATE` payloads (the IDs match up).

## 7. All command / measurement types

- `CommandType`: 70 (`de/porsche/app/api/connect/vehicledata/model/CommandType.java`).
- `MeasurementType`: 91 (same package, `MeasurementType.java`).
- For the full lists see [API_SURFACE.md](API_SURFACE.md) or the decompiled output. The main ones:
  - commands: `LOCK`/`UNLOCK`/`HONK_FLASH`/`ROUTE_CALCULATE`/`DESTINATIONS_EDIT`/`CS_DESTINATION_SYNC`/`REMOTE_CLIMATIZER_START`/`CHARGING_STOP`/`DIRECT_CHARGING_START` and more.
  - measurements: `BATTERY_LEVEL`/`E_RANGE`/`GPS_LOCATION`/`MILEAGE`/`LOCK_STATE_VEHICLE`/`HVAC_SUMMARY` and more.

## 8. Live capability results

- `GET …/connect/v1/vehicles/{VIN}?cf=<CommandType>&mf=<MeasurementType>` returns availability per vehicle
  (each item `status{isEnabled, cause}`; example causes: `NOT_SUPPORTED`, `NOT_CONNECTED`, `LICENSE_DEACTIVATED`, `UNKNOWN`).
- Vehicles on the test account (VINs not recorded):
  - **Taycan 4S Cross Turismo (2025) — connect: true**. 24 of 56 commands enabled (`ROUTE_CALCULATE`/`DESTINATIONS_EDIT`/`CS_DESTINATION_SYNC`/`LOCK`/`UNLOCK`/`REMOTE_CLIMATIZER_*`/`CHARGING_STOP`/`DIRECT_CHARGING_*` etc.). 26 of 72 measurements enabled. `POI_SEND_TO_CAR` is `NOT_SUPPORTED`.
  - Macan S (2017, petrol) — `NOT_CONNECTED` (nothing available).
- Raw data is in `out/live_capabilities_raw.json` (`.gitignore`d; local only because it contains VINs).

## 9. POI / destination "resolution" APIs — settled by live testing (2026-12-06)

Decompilation plus live testing showed that the app's place resolution is **split into two systems**.

### 9.1 Charging POI search = Porsche's own API (callable with the token; confirmed live)
- Only one host: `api.ppa.porsche.com/app/poi-search/poi-api-porsche/v1` (no separate geocoder).
- `GET  …/v1/pois` … default POI list (`{pois:[...], paging:{...}}`; one item = `id`/`name`/`location.position{lat,lon}`/`charging{charge_point_operator, charging_devices[].charging_points[]{evse_id,connectors,current_type,power_specs}}` etc.).
  - Queries are strictly validated. Any unknown parameter gives `HTTP 400 errorCode 10_00`. Known ones: `poi_ids` / `data_source_ext_ids` / `data_source_names` (fetching specific POIs).
- `POST …/v1/pois/search` … **geographic queries (no free text)**. Body `PoiManagementGeoQueryBody`:
  - Give one of `{address?, path?, boundingBox?, perimeter?}`.
  - `perimeter = {center:{lat,lon}, radius:<m>, includeRealRoadWeights?, orderByDistance?}` … **confirmed live**. Example: Tokyo Station (35.681236,139.767125), radius 3000 m → `HTTP 200`, 112 charging POIs (Japanese names, coordinates and ids). However, **adding `orderByDistance` gives HTTP 400 `errorCode 10_00`** (confirmed 2026-12-07; it is in the schema but rejected). If you need distance order, sort on the client.
  - `boundingBox = {northEast:{lat,lon}, southWest:{lat,lon}, includeRealRoadWeights?, orderByDistance?}`.
  - `path = {coordinates:[{lat,lon}], searchDistance, includeRealRoadWeights?, includeRealRoadDetours?, orderByDistance?}` (charging search along a route).
  - The POI `id` (UUID) you get is the identifier of a charging waypoint (for `ROUTE_CALCULATE`'s `chargingParkID` etc.).
  - Each POI's `location.address` = `{country_code (lowercase), street, number, zipcode, city, state, state_code, country, language_code}`. Present on 30 of 30 POIs live. It maps directly onto `GUIDANCE_START`'s address tokens (§14).
- Authentication is the same as `/connect`: headers `User-Agent` / `X-Client-ID` / `Authorization: Bearer <token>` (200 without a separate apikey).

### 9.2 Place-name text search = delegated to Google Places (not callable with a Porsche token)
- The DTOs in package `de.porsche.app.api.placessearch` have `searchQuery`/`provider`/`placeId`/`attributions`/`websiteUri`/`rating`, and filter types `ADDRESS`/`CITIES`/`ESTABLISHMENT`/`GEOCODE`: the app delegates to a **Google Places provider**.
- So geocoding a *place name to coordinates* (e.g. "Tokyo Station") cannot be done with the Porsche API. The MCP server / orchestrator uses another geocoder, or asks the user to confirm coordinates (= ask when needed).

### 9.3 Conclusion (division of roles in orchestration)
- **Resolving charging stations** → call Porsche `pois/search` (perimeter/path) live and use real data (id, coordinates, power). Never invent it.
- **Resolving destination names** → a geocoder, or ask the user.
- **Sending** → `ROUTE_CALCULATE` → `GUIDANCE_START` (§13.5). dry-run → user confirmation → real send.

## 10. The ROUTE_CALCULATE response — returns a plan by "calculation only" (verified live, 2026-12-06)

- Sending `{"key":"ROUTE_CALCULATE","payload":{…}}` to `POST .../connect/v1/vehicles/{VIN}/commands` returns the result as a **synchronous response** (no status id for polling). `status.result = "PERFORMED"`.
- **Important**: ROUTE_CALCULATE **only calculates and returns the plan**; it does not appear on the car's navigation. The implementation `domain/connect/routecalculation/service/i.java` also issues just one ROUTE_CALCULATE and returns the result (it does not issue `GUIDANCE_START`/`DESTINATIONS_EDIT`). Committing to the car is a separate command (§11).
- Response `data` (`RouteCalculationCommandResultDataDto`) = `{formatVersion, routes[], vehicleInformation}`.
  - `vehicleInformation` = `{batteryCapacityNetto, identifier, oem, source, vehicleName}` (e.g. the Taycan 4S CT has a net **85.5 kWh**). There are no tuning parameters such as a consumption rate = the consumption model is decided inside the planner from the vehicle model.
  - `routes[0]` = `{summary, legs[], sections[]}`.
    - `summary` = `lengthInMeters, travelTimeInSeconds, chargingStops, totalChargingTimeInSeconds, departureChargeInSoC, remainingChargeAtArrivalInSoC, batteryConsumptionInkWh, departureTime, arrivalTime, trafficDelayInSeconds …`.
    - `legs[]` (n+1 legs for n charging stops). Each `leg.summary` has `arrivalTime/departureTime, lengthInMeters, travelTimeInSeconds, batteryConsumptionInkWh`, and all but the last leg have **`chargingInformationAtEndOfLeg`**.
    - `chargingInformationAtEndOfLeg` = `{chargingParkName, chargingParkUuid, chargingParkExternalId, chargingParkLocation{city,street,postalCode}, chargingParkOperatorName, chargingParkPowerInkW, chargingConnectionInfo{chargingPowerInkW, chargingVoltageInV, chargingCurrentInA, chargingPlugType, plugAndChargeSupport}, chargingStopType, chargingTimeInSeconds, targetChargeInSoC, targetChargeInkWh, chargingParkCategoryIds[]}`.
    - `sections[]` are `TRAVEL_MODE` etc. with per-section outputs `effectiveSpeedInKmh`/`batteryConsumptionInkWh` (= these are **outputs**, not inputs).
- **What the inputs can / cannot tune** (based on the 20 payload fields in §3):
  - can: `currentChargeInSoC` (departure SoC; the car's live BATTERY_LEVEL can be used), `minChargeAtDestinationInSoC`, `minChargeAtChargingStopsInSoC`, `chargingStopsStrategy` (String), `avoid`[], `traffic`, `departAt`/`arriveAt`, `preferredMSPs`/`preferredPlugAndChargeProviders`, `alternativeRoutePaths`, `additionalWaypoints` (the Waypoint of §3), `chargingDestination`, `vehicleHasPlugAdapter`.
  - **cannot**: specify a desired speed or consumption rate (no such fields exist). Consumption and speed only come back as results.

## 11. Commands that send to / configure the car (live attempts in §12, the app's multi-stop send in §13)

Apart from ROUTE_CALCULATE there are commands that actually change the car (all are `{key,payload}` to `…/commands`). **They write to a real car**, so sending needs explicit approval.

> Porsche Charging Planner's multi-stop send calls `GUIDANCE_START` via `POST …/commands` (settled by decrypting real traffic = §13.4). It sends `ROUTE_CALCULATE` first, then `GUIDANCE_START` + `guidanceDestinations[]`, and the response is `result:"PERFORMED"`. Sending the same way from an API client and the route appearing on the PCM are also confirmed (§13.5, §13.6, §14).

- **`GUIDANCE_START`** (request route guidance). payload `GuidanceStartCommandPayload` = `{spin, guidanceDestinations[], expirationTime, routeOptions, evRouteOptions}`.
  - `routeOptions` = `{avoidTollRoads, avoidVignette, avoidMotorways, avoidFerries, avoidCarTrains, avoidSeasonallyLimited, preferHighPass, avoidHovLanes}`.
  - `evRouteOptions` = `{tripPlaner(bool), minChargeAtDestination, minChargeAtChargingStops, preferBrandChargingServices, preferPlugAndCharge, preferSelectedPartner, allowChargingPlugAdapter}`.
  - `guidanceDestinations[]` is an ordered list of `GuidanceDestination`. Besides the location data it includes `vwPoiReference` and charging-station information where applicable (§13.1).
- **`DESTINATIONS_EDIT`** (edit / send to the destination memory): payload `DestinationEditCommandPayload` = `{spin, destinationEntry, snapshotId}`. Deletion is `DestinationDeleteCommandPayload{spin, …}`.
  - Saved destinations can be read with `GET …?mf=DESTINATIONS`, and the home coordinates can be resolved from the entry with the `Home` attribute (used in the orchestration experiment).
- **`GUIDANCE_SETTINGS_EDIT`**: payload = `{spin, avoidedChargingStations, avoidedChargingPointOperators, preferredChargingPointOperators}` (default avoid/prefer settings for charging providers).
- **Units (Imperial/Metric)**: `METRIC/IMPERIAL/MPH/KMH/CELSIUS/FAHRENHEIT` belong to the app/car **display settings**; the numbers in the ROUTE_CALCULATE response are always SI (m, kWh, s, °C). Display conversion is done on the client.
- **Limits**: what you can send is the destination, waypoints (fixed charging parks) and avoid/charging constraints. There is no way to force externally calculated consumption or charging times on the car (charge amounts and times are calculated by the car/planner).

## 12. Live tests of send commands and decoding the "Send to vehicle" button (2026-12-07)

Requests were actually sent to `…/commands` and the responses checked; the rest was settled by decompilation. **These write to a real car**, so sending needs explicit approval.

### 12.1 Sending `GUIDANCE_START` directly

- A payload reusing the saved Home gave **HTTP 424 / `errorCode 44H03`**. Same response with the car online and with `tripPlaner` turned off.
- **Cause found (§13.5)**: `GUIDANCE_START` was sent on its own without a preceding `ROUTE_CALCULATE`. Sending `ROUTE_CALCULATE` first, as the official app does, makes it succeed. Empty destination address tokens also give the same 424 (§13.6).

### 12.2 `DESTINATIONS_EDIT` (add / edit a single destination-memory entry)
The implementation `domain/connect/destinationmemory/l.d()` builds `DestinationEditCommand(DestinationEditCommandPayload(destinationEntry, snapshotId))`.

```
POST /connect/v1/vehicles/{VIN}/commands
{"key":"DESTINATIONS_EDIT","payload":{"spin":null,"destinationEntry":{…DestinationEntry…},"snapshotId":"<current value>"}}
```

- `snapshotId` is `measurements[0].value.snapshotId` from `GET …?mf=DESTINATIONS` (an optimistic-locking token).
- `DestinationEntry` = `{uuid? (optional), destination, attributes, createTime, lastModifiedTime, lastUsedTime, googleReference?, vwPoiReference?}`. `destination` = `{entryType?, tokens, metaTokens, locationTokens.geoLocation[].location{latitude,longitude,altitude}, entryFlags?, isFromOnlineSearch (required), chargingStationInformation?}`.
- **The biggest trap = `uuid`**:
  - With a random uuid → interpreted as "editing a non-existent entry": it **returns HTTP 201 `PERFORMED` but silently does nothing** (response `data.snapshotId:""`, nothing appears in the list, and the snapshot doesn't change).
  - **For a new entry, omit `uuid`** → the response `data` returns `createdUUID` and a **new `snapshotId`**, and it is reliably added. **Confirmed live** (added "MCP ROUTE TEST", 6 → 7 entries).
- After `DESTINATIONS_EDIT`, re-reading `DESTINATIONS` confirmed the entry was added to the cloud-side destination memory.

### 12.3 "Send to vehicle" on a POI card

- The POI card's send button passes a single POI to the send event through `places/map/poisync/u.java` and `s.java`. Porsche Charging Planner's multi-stop route send goes through the handler in §13.
- `CS_DESTINATION_SYNC` is the vehicle command for destination sync. Calling it on its own gave HTTP 400 / `errorCode 10_01`. The cause, and the actual call order when operating a POI card, are not confirmed.

### 12.4 `DESTINATIONS_DELETE` (deletion; settled by decompilation, not run live)
The implementation `l.java` builds `DestinationDeleteCommand(DestinationDeleteCommandPayload(uuid, snapshotId))`.

```
POST /connect/v1/vehicles/{VIN}/commands
{"key":"DESTINATIONS_DELETE","payload":{"spin":null,"uuid":"<uuid of the entry to delete>","snapshotId":"<current value>"}}
```

- payload field order = `{spin (optional/nullable), uuid (required), snapshotId (required)}` (`DestinationDeleteCommandPayload$$serializer`: `j("spin",true) / j("uuid",false) / j("snapshotId",false)`, childSerializers = `{nullable SpinHash, String, String}`).
- `uuid` is the uuid of the entry to delete (each `destinationEntries[].uuid` from `GET …?mf=DESTINATIONS`). `snapshotId` is the current value.

### 12.5 The envelope of the command POST (`service/vehicle/network/u.b`)
- `POST /v1/vehicles/{vin}/commands`. If the command object `e` is `null` → **no body (`NullBody`)**; otherwise `{"key":…,"payload":{…}}` serialized polymorphically.
- Units (Imperial/Metric) are display settings, as in §11. Response numbers are always SI.

### 12.6 Leftovers from testing
- The two destinations added during testing (`MCP TEST` and `MCP ROUTE TEST`) may still be in the destination memory (there is no record of them being deleted). If not needed, delete each by uuid with `DESTINATIONS_DELETE` from §12.4.

## 13. "Send to vehicle" for a multi-stop route (APK analysis and traffic observation)

In Porsche Charging Planner of My Porsche for Android v21.26.48, data was exchanged over a connection matched to the Porsche API right after "Send to vehicle" was pressed for a multi-stop route. The app showed that the send completed. The earlier statement that "the app's send does not go through the cloud" is withdrawn.

### 13.1 Send path confirmed in the APK

1. The route card's `sendRoute` is assigned in `domain/newsletters/ui/j.java`. Sending from the confirmation dialog joins the same send path from `onSendRouteConfirmAction` (Smali of `androidx/compose/foundation/text/selection/t1`).
2. `chargepointphotoupload/viewmodel/d.g()` calls `poisync.source.guidancesync.h.d()` when the POI sync state is `Supported`. If sync is not possible it does not proceed, and on API failure it returns a failure result to the screen. No branch switching to BLE, Wi-Fi or IAP2 was found in the handlers examined.
3. The sync targets are built from Porsche Connect vehicles filtered by `CS_DESTINATION_SYNC` state (`domain/connect/destinationsync/j.java` and `domain/connect/departures/service/t.java`). `guidancesync.h.a()` uses the VIN of the first vehicle in the list. In the saved capabilities, `CS_DESTINATION_SYNC` is enabled for the 2025 Taycan 4S Cross Turismo. No check of the `GUIDANCE_START` capability itself was found in this send branch.
4. `guidancesync.h.d()` drops the first point (the start) of the calculated list and converts the rest, in order, into `guidanceDestinations[]`. Charging-station information, reference IDs and route/EV settings are included where applicable. The app builds a `GuidanceStartCommand` and hands it to the shared vehicle-command sender, `POST /app/connect/v1/vehicles/{VIN}/commands` (`domain/connect/guidancesync/i.c()` → `service/vehicle/core/i` → `service/vehicle/network/u.b()`).

`turbochargingplanner/route/view/f.java`, previously taken as evidence of a proximity send, is a synthetic class; the send button and the GenX / RHMI callbacks are in different branches. The code that passes favourite places to RHMI's `My Destinations` is in `poisync/coordinator/l.java`.

### 13.2 Matching the button press to traffic by time (2026-12-07)

An Android 14 / arm64 emulator with the emulator's built-in packet capture. Wi-Fi was turned off temporarily and test packets were confirmed to be recorded on the captured interface. The last button the user pressed was "Send to vehicle" in Porsche Charging Planner.

| Time (PST) | Observation |
|---|---|
| 10:33:18.577 | Last data before the send, on the same TCP connection |
| 10:33:34.431 | The "Send to vehicle" tap was released |
| 10:33:34.438 | 8,098 bytes sent on the existing TLS connection |
| 10:33:34.855 | 480 bytes received from the server |

The destination IP had been matched to `api.ppa.porsche.com` from the TLS handshake in an earlier capture; this send reused the existing connection. The app showed **"The route has been sent to the vehicle."** This packet capture itself was still encrypted; the HTTP path, command name, body and response status were **settled by the decrypted observation in §13.4** (including the content of this 8,098-byte send). Because the packet capture includes other traffic, only times and byte counts are recorded in the repository.

Earlier attempts used a Wi-Fi path outside the capture, or a proxy that could not identify the request matching the send. Even when no new connection is recorded, traffic on an existing connection is possible. Earlier attempts also saw connections to a Google routing host. Route calculation and sending to the vehicle are verified separately.

### 13.3 Verifying the car-side result and direct API calls

- Earlier read comparisons showed no additions, deletions or reordering in the `DESTINATIONS` snapshotId and entries before/after the app's send or on re-check. What that observation shows is that a multi-stop route does not appear in the public measurements.
- **Appearing on the PCM confirmed with the real car (2026-12-07)**: sending an address-resolved destination (The Met in Manhattan) with `GUIDANCE_START` from the API client (`send_guidance.py`), the user confirmed **the route appeared on the real car's PCM navigation**. The send was destination-only (a single `guidanceDestination`) + `evRouteOptions.tripPlaner:true`, with no charging POIs embedded. **Whether charging stops were correctly shown on the PCM could not be stated with certainty** (the user's observation was ambiguous). With `tripPlaner:true` the car should plan the charging itself; confirming the display is left for the next check in the car. Details in §13.6.
- That `GUIDANCE_START` is the send command was **confirmed directly at the traffic level** by the decrypted observation in §13.4 (body `"key":"GUIDANCE_START"`, response `result:"PERFORMED"`). Sending from the API client also succeeded in §13.5, and the cause of the 424 in §12.1 was found.
- **Later real use (2026-12-07 to 08, §14)**: through the MCP server, destinations sent from the Claude voice mode on iPhone / CarPlay reached the PCM, and the car actually navigated there. The only remaining question is whether, on a long route, the charging stops appear on the PCM as waypoints.

### 13.4 Decrypted observation of the send (SSL plaintext hook, 2026-12-07, conclusive)

Because the packet capture in §13.2 stayed encrypted, frida was used in the same emulator setup to hook `SSL_write`/`SSL_read` of BoringSSL (`libssl.so`) directly and capture the plaintext before encryption / after decryption. Reading at the app's TLS boundary without a proxy is unaffected by certificate pinning, mTLS or connection-pool reuse. The reason the proxy (mitmproxy) method in §13.2 missed the send turned out to be that the send reused a direct connection opened at startup (HTTP/1.1 keep-alive to api.ppa), which never went through the proxy (consistent with the pcap having no SYN to that host).

One "Send to vehicle" produced two consecutive `POST https://api.ppa.porsche.com/app/connect/v1/vehicles/{VIN}/commands` requests (HTTP/1.1, `Authorization: Bearer <JWT>`, `Content-Type: application/json`):

1. **`ROUTE_CALCULATE`** (Content-Length ≈690): `{"key":"ROUTE_CALCULATE","payload":{… "locations":{"start":{lat,lng},"destination":{lat,lng}}, "chargingStopsStrategy":"automaticFastest", "currentChargeInSoC":<SoC>, "minChargeAtDestinationInSoC":…, "minChargeAtChargingStopsInSoC":…, "departAt":… …}}`.
2. **`GUIDANCE_START`** (Content-Length 6256): `{"key":"GUIDANCE_START","payload":{"spin":null,"guidanceDestinations":[… N entries …]}}`. Response `{"key":"GUIDANCE_START","status":{"result":"PERFORMED"}}`.
   - This send's `SSL_write` is **8,076 bytes** (about 1,800 of headers + a 6,256-byte body) and **matches the 8,098-byte send burst recorded by the pcap in §13.2**. In other words, the same send was decrypted down to its content this time.
   - `guidanceDestinations[]` holds the multi-stop route's points in order (POI entries including charging stations + the final destination). Each entry has `destination.entryType`, `tokens.name`/`city`/`street`/`postCode`, `metaTokens.categoryId`, `locationTokens.geoLocation[].location{latitude,longitude,altitude}` and `entryFlags` (such as `poiFuelTypeElectric`). This test send had 4 entries: 3 charging stops + 1 final destination.

This **confirms at the traffic level** the inference in §13.1–13.3 (the `GUIDANCE_START` send path read from the APK). Google (`POST` to `clients4.google.com /glm/mmap/api`) is also used for base maps / route calculation, but **the route calculation with the EV charging plan and the send to the vehicle are done by the Porsche cloud (api.ppa) `…/commands`**.

The capture setup is in [`tools/android-capture/`](../tools/android-capture/README.md) (the SSL plaintext hook script is not included; the method = hook `SSL_write`/`SSL_read` of `libssl.so` with frida and save the plaintext to a file). **The captured plaintext contains real tokens, VINs, real GPS coordinates and real POI names, so decrypted dumps are never put in the repository.** This section records only byte counts, command names and field structure (coordinates, tokens and proper names are placeholders).

### 13.5 Live send from an API client succeeds (2026-12-07, conclusive)

The structure from §13.4 was reproduced from an API client (`pyporscheconnectapi` + a durable session from a manual login), and **sending to the real Taycan 4S Cross Turismo succeeded**. This resolves "results with app-equivalent input not confirmed", including the 424 in §12.1.

- The procedure is the same two requests in the same order as the official app: `ROUTE_CALCULATE` → immediately `GUIDANCE_START` on the same connection. Response `{"key":"GUIDANCE_START","status":{"result":"PERFORMED"}}`.
- The `GUIDANCE_START` body sent was made **byte-for-byte identical** to the decrypted capture in §13.4 (3 charging POIs + home; home is the saved-destination form `entryType:"OFFROAD_LOCATION"` + complete address tokens + `isUserCreated:true`). The charging POIs' coordinates come from `legs[i].points[-1]` of the `ROUTE_CALCULATE` response; address / operator / power / plug / UUID come from its `chargingInformationAtEndOfLeg`.
- **Trap ① ROUTE_CALCULATE 400 `45F01`** (`map_tcpRoutePlannerSelection_paragraph_loadingError`) = required charging-planner parameters missing. A minimal payload with only `locations` triggers it. With `currentChargeInSoC` and `minChargeAtDestinationInSoC`/`minChargeAtChargingStopsInSoC` it succeeds with 201. It is neither a block nor a backend failure (`GET …/vehicles/{VIN}` worked normally at the same time).
- **Trap ② 424 Failed Dependency from a lone GUIDANCE_START** (§12.1) = no preceding `ROUTE_CALCULATE` / it depends on the immediately preceding plan calculation. Sending `ROUTE_CALCULATE` first, in the app's order, fixes it.
- The send implementation is `send_guidance.py` (`--from-guidance-json` sends a body matching §13.4 as is; `--with-route-calc` sends both requests; `--send` does the real POST).

### 13.6 GUIDANCE_START needs an "address-resolved" destination (2026-12-07, conclusive)

After the success in §13.5, sending a different destination (Manhattan, NY) produced **424 Failed Dependency** again, both with a 22-stop version and a destination-only version. Isolating it showed **the cause is unresolved address tokens in the destination entry**.

- Diffing the successful destination (home in §13.5) against the failing one: the difference was that **`tokens.city`/`street`/`houseNumber`/`postCode`/`state`/`country` and `metaTokens.countryCode` were all empty**, plus `isUserCreated:false` (coordinates and name were present in both).
- With the same coordinates, filling in those address tokens and setting `isUserCreated:true` gives **PERFORMED** (sending The Met in Manhattan with a complete address succeeded).
- So `GUIDANCE_START` **fails to resolve its dependency with 424 when the destination is a bare pin with just coordinates and a name (an `OFFROAD_LOCATION` with empty tokens)**. The official app always sends saved destinations or Google Places search results, whose addresses are always filled, so it never hits this trap.
- Even with the `GUIDANCE_START` capability `isEnabled:true` and `connect:true`, an unresolved destination gives 424 (not a vehicle-state problem).
- **Implication**: to use arbitrary coordinates as the destination, **resolve the address (reverse geocode) and fill the tokens before sending**. Porsche's own API cannot reverse geocode (§9.2 = delegated to Google Places), so the orchestrator resolves it with an external geocoder or similar. Charging stops (entryType=POI) already carry addresses from the `ROUTE_CALCULATE` response, so they are fine.
- **PCM display confirmed (partly)**: the user confirmed that this address-resolved The Met send (destination only + `tripPlaner:true`) **appeared on the real car's PCM navigation** (§13.3). **Whether charging stops were correctly shown could not be stated with certainty and remains open**. No charging POIs were embedded in `guidanceDestinations`, so any shown would have been generated by the car's own trip planner.
- **Not yet confirmed**: (1) whether charging stops appear on the PCM for a long route, (2) the maximum number of `guidanceDestinations` (the 22-stop version also failed only because the final destination was a raw coordinate; the count limit itself was not tested). With destination-only + `tripPlaner` the car is expected to plan charging, so in practice there seems to be no need to embed many charging POIs.
- **Resolving with an external geocoder is proven**: sending with address tokens filled by Nominatim reverse geocoding / place search succeeded through the MCP server (§14).

## 14. What we learned implementing and running the MCP server (2026-12-07 to 08)

Based on the findings in this repository, an MCP server was implemented in the separate repository [porsche-connect-mcp](https://github.com/tipo122/porsche-connect-mcp) and run against the real account and car. This section collects the API behaviour and operational facts found there (implementation details are in that README).

### 14.1 Setup and results
- Tools: `list_vehicles` / `vehicle_status` / `search_charging` / `resolve_destination` / `calculate_route` (`ROUTE_CALCULATE` only) / `send_route_to_car` (`ROUTE_CALCULATE` → `GUIDANCE_START`). Sending is dry-run by default; it sends to the real car only with `confirm=true` plus the `plan_token` returned by the dry-run.
- Two ways to run it: local Docker (stdio) and Cloud Run (streamable HTTP). The Cloud Run version is registered as a claude.ai custom connector.
- All tools work against the real account, and calling them repeatedly in one session never fails.
- From the Claude voice mode on iPhone / CarPlay, the following were confirmed with the real car, through conversation alone:
  - Reading the vehicle status (battery, range, location).
  - Resolving the destination's address → reading the content aloud → spoken approval → sending to the car's navigation → actually navigating there.
  - Changing the destination in conversation (e.g. just saying "the parking garage would be better" makes it resolve the garage's address and resend).
  - Real use opened from the CarPlay screen.
- This also confirmed that the Claude voice mode can call a custom connector's tools.

### 14.2 API behaviour (newly found / corrected)
- Adding `orderByDistance` to `pois/search`'s perimeter gives 400 `10_00` (added to §9.1).
- Each POI from `pois/search` has a structured address `location.address`. `country_code` is lowercase, so uppercase it when making tokens.
- A charging stop's address `chargingParkLocation` in the `ROUTE_CALCULATE` response has only `city` / `street` / `postalCode`, with no `state` / `country` (in some regions `street` includes the house number). Sending it as a charging POI entry still works (§13.5).
- The raw vehicle capability data (`GET …/vehicles/{VIN}`) includes the full VIN and also things like the geofence coordinates of departure timers (`DEPARTURES`). When returning it externally, pick only the fields you need.
- The `GPS_LOCATION` value is a `"lat,lon"` string plus `direction`. On a BEV, `RANGE` is `NOT_SUPPORTED`; use `E_RANGE` for range.
- Notes on resolving addresses before sending:
  - Nominatim may find nothing for foreign place names written in Japanese. Search in the local language or English, with the city name.
  - Reverse geocoding coordinates may pick up the name of a shop inside a building. Allow the destination name to be overridden.

### 14.3 Authentication and token operations
- Porsche's refresh token changes on every refresh. If the refreshed token is not written back to where it is stored, the next start fails. With the local session file, the write-back was confirmed (the modification time and the refresh token changed).
- The Cloud Run version keeps the token in Secret Manager and writes it back as a new version on refresh. Whether that actually happened is not confirmed yet (still at the initial versions; to be checked by using it after more than an hour).
- claude.ai custom connectors require OAuth (Dynamic Client Registration + PKCE, protected-resource metadata). Because they cannot pass Cloud Run's IAM authentication, the server implements owner-only OAuth (only claude.ai's callback is allowed as a redirect; login is the owner's passphrase).
- The repositories are public, so the service URL, GCP project name and secrets are written in neither this repository nor the MCP repository.

## Test scripts (this repository)

- `probe_capabilities.py` … gets each vehicle's capabilities with the session token (read-only).
- `send_route.py` … test send of `ROUTE_CALCULATE`. Dry-run by default, `--send` to actually send.
- `send_guidance.py` … test send of `GUIDANCE_START` (the multi-stop "Send to vehicle"). Dry-run by default, `--send` to actually send. `--from-guidance-json <file>` sends a body matching §13.4 as is, `--with-route-calc` runs `ROUTE_CALCULATE` first, `--start`/`--soc` set the calculation parameters. **The successful live send is in §13.5.**
- `porsche_api.py` … authenticated live helper (automatic token refresh + shows raw status/body).
  - `vehicles` … vehicle list (read).
  - `charging-search LAT LON [RADIUS_M]` … perimeter search for charging POIs (read; confirmed in 9.1).
  - `call METHOD PATH [JSON]` … generic. `GET` is free. Write calls (`POST` etc. = vehicle commands) run only with `--yes-i-reviewed-this`, after the user has reviewed the body.
- All are run inside the container as `python /workspace/<script>`. Authentication only reads `porsche.session` (tokens).
