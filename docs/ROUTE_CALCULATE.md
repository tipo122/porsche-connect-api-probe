# ROUTE_CALCULATE API payload structure

**English** | [日本語](ROUTE_CALCULATE.ja.md)

> **Verified live since this was written (see [FINDINGS](FINDINGS.md) §10, §13.5):**
> - On the wire the envelope key is **`"key"`**, not `"type"`: `{"key": "ROUTE_CALCULATE", "payload": {...}}`.
> - Although every field is optional in the schema, the backend **requires `currentChargeInSoC` and `minChargeAtDestinationInSoC` / `minChargeAtChargingStopsInSoC`**; without them it returns 400 `45F01`.
> - The response is synchronous (`result: "PERFORMED"`), and the route is **not** shown on the car's navigation. Sending to the car is `GUIDANCE_START`.
> - `chargingParkID` is Porsche's charging-park UUID (from the `ROUTE_CALCULATE` response or POI search), and `waypointType` is `"chargingWaypoint"` / `"stopover"`. The example at the bottom is a schema illustration, not a captured request.

- Target: `com.porsche.one` v21.26.48 (`base.apk` inside the APKMirror `.apkm`)
- Decompilation: jadx 1.5.7 → `~/apk/porsche-one-21.26.48/out/`
- Serialization: kotlinx.serialization (`@Serializable`)
- Backend: PAF (Porsche App Framework) vehicle commands via `https://api.ppa.porsche.com` (pre: `api.pre.ppa.porsche.com`)

Related classes (`de/porsche/app/api/connect/vehicledata/model/`):
`CommandType` (enum including `ROUTE_CALCULATE`), `RouteCalculateCommand` (outer envelope), `RouteCalculationCommandPayload` (body), `Waypoint`, `Locations`, `Point`, `ChargingDestination`, `SpinHash`.

---

## Outer envelope `RouteCalculateCommand`

| JSON key | Type | Required | Notes |
|---|---|---|---|
| `payload` | RouteCalculationCommandPayload | ✔ required | below |
| `type` | String | optional | default `"ROUTE_CALCULATE"` (sent as `key` on the wire) |

```json
{
  "type": "ROUTE_CALCULATE",
  "payload": { ... }
}
```

---

## Body `payload` (20 fields, all optional in the schema)

| JSON key | Type | Default | Meaning |
|---|---|---|---|
| `spin` | SpinHash | null | S-PIN hash (below) |
| `additionalWaypoints` | Waypoint[] | `[]` | Waypoints |
| `alternativeRoutePaths` | Int | null | Number of alternative routes |
| `arriveAt` | String | null | Desired arrival time (presumably ISO 8601) |
| `avoid` | String[] | `[]` | Things to avoid (toll roads, etc.) |
| `chargingDestination` | ChargingDestination | null | Charging destination |
| `chargingStopsStrategy` | String | null | Charging stop strategy |
| `currentChargeInSoC` | Int | null | Current battery level [%] (**required by the backend**) |
| `departAt` | String | null | Desired departure time |
| `locations` | Locations | null | Start / destination (below) |
| `minChargeAtChargingStopsInSoC` | Int | null | Minimum SoC at charging stops [%] |
| `minChargeAtDestinationInSoC` | Int | null | Minimum SoC on arrival [%] |
| `nearbyServices` | String[] | `[]` | Nearby services |
| `preferredMSPs` | String[] | `[]` | Preferred MSPs (charging providers) |
| `preferredPlugAndChargeProviders` | String[] | `[]` | Preferred Plug&Charge providers |
| `sectionTypes` | String[] | `[]` | Section types |
| `traffic` | Boolean | null | Consider traffic |
| `vehicleHasElectricTollCollectionTransponder` | String | null | Whether an electronic toll transponder is fitted |
| `vehicleHasPlugAdapter` | Boolean | `false` | Whether a plug adapter is available |
| `vin` | String | null | Vehicle VIN |

> Because of `encodeDefaults`, fields equal to their default may be omitted from the JSON.

---

## Nested types

### `Locations`
| Key | Type |
|---|---|
| `start` | Point |
| `destination` | Point |

### `Point`
| Key | Type |
|---|---|
| `latitude` | Double |
| `longitude` | Double |

### `Waypoint` (element of `additionalWaypoints[]`)
| Key | Type | Required |
|---|---|---|
| `waypoint` | Point | ✔ |
| `chargingParkID` | String | nullable |
| `waypointType` | String | ✔ |
| `pauseTimeInSeconds` | Int | ✔ |

### `ChargingDestination`
| Key | Type |
|---|---|
| `chargingParkId` | String |

### `SpinHash`
| Key | Type |
|---|---|
| `hash` | String |
| `challenge` | String |

---

## Building the request (`domain/connect/routecalculation/service/i.java`)

Maps `RouteCalculationParameters` onto the payload above, creates a `RouteCalculateCommand`, and sends it through PAF's vehicle
command channel (`de.porsche.mobile.paf.service.vehicle.core`).
The response DTOs are `RouteCalculationCommandResultDto` / `...ResultDataDto`.

### Send endpoint (identified)

`de.porsche.mobile.paf.service.vehicle.network.u.b()` builds the ktor request:

```
POST /v1/vehicles/{VIN}/commands
Body: RouteCalculateCommand as JSON (Content-Type: application/json)
```

The base URL is set per environment by DI in `connect/common/util/b.java` and others (`defaultRequest`):

| Environment | Full URL |
|---|---|
| production | `https://api.ppa.porsche.com/app/connect/v1/vehicles/{VIN}/commands` |
| pre | `https://api.pre.ppa.porsche.com/app/connect/v1/vehicles/{VIN}/commands` |
| staging | `https://api.staging.ppa.porsche.com/app/connect/v1/vehicles/{VIN}/commands` |

**Accompanying headers** (added by DI `defaultRequest` and interceptors):
- `apikey` / `X-API-KEY: app-<key>`
- `Authorization: Bearer <OAuth token>` (`HttpSend` interceptor)
- `User-Agent`, client-ID header (`g.a()`)

> `{VIN}` goes in the path, separately from `payload.vin` in the body.
> Other commands such as `POI_SEND_TO_CAR` are POSTed to the same `/v1/vehicles/{VIN}/commands` endpoint with a different `type`.

---

## Example JSON (schema illustration)

```json
{
  "type": "ROUTE_CALCULATE",
  "payload": {
    "vin": "WP0ZZZ...",
    "locations": {
      "start":       { "latitude": 48.8339, "longitude": 9.1829 },
      "destination": { "latitude": 48.1372, "longitude": 11.5756 }
    },
    "additionalWaypoints": [
      {
        "waypoint": { "latitude": 48.40, "longitude": 10.00 },
        "chargingParkID": "DE*ION*E123",
        "waypointType": "CHARGING",
        "pauseTimeInSeconds": 1800
      }
    ],
    "currentChargeInSoC": 62,
    "minChargeAtDestinationInSoC": 20,
    "minChargeAtChargingStopsInSoC": 10,
    "avoid": ["TOLL_ROADS"],
    "traffic": true,
    "vehicleHasPlugAdapter": false
  }
}
```
