# Orchestration experiment log — Claude calls the Porsche API to build a route

**English** | [日本語](ORCHESTRATION.ja.md)

- Date: 2026-12-06
- Goal: show that Claude itself can take a natural-language request, resolve it by calling the Porsche API, ask the user where needed, and assemble it into a route/charging-plan payload.
- Auth: `porsche.session` (the token from FINDINGS). No password / S-PIN / CAPTCHA is handled.

## 1. Request and flow

Request: "Navigate from where I am now to my home in Sunnyvale."

Resolution steps Claude performed (all live API):

1. **Current location** — the Taycan's `GET …?mf=GPS_LOCATION` (`get_stored_overview`) → the car's current location (Las Vegas).
2. **Resolving "home"** — found the entry with the **`Home` attribute** among the saved destinations from `GET …?mf=DESTINATIONS` → coordinates in Sunnyvale (CA). No need to ask the user for the address (the API resolved it).
3. **Departure SoC** — read `BATTERY_LEVEL` (`main_battery_level`) and set it as `currentChargeInSoC` in the payload.
4. **Build the payload → ROUTE_CALCULATE** — calculation only, as in FINDINGS §10. The result (routes) was formatted and presented.

> The "ask the user where needed" step was meant to confirm the home address, but the saved-destinations API resolved it, so it wasn't needed. Free-text place search is delegated to Google Places (FINDINGS §9.2), so the design falls back to asking the user when the API can't resolve something.

## 2. The official plan obtained (example)

- Route: Las Vegas → home (Sunnyvale), **856 km / 532 mi**, about 8 h 46 min of driving.
- **3 charging stops** (all Electrify America 350 kW, Plug&Charge capable): Baker → Mojave → Coalinga (Harris Ranch).
- About 28 min of charging in total, departure SoC 69% → arrival SoC 10%, total consumption 179 kWh.
- Each stop's `chargingParkUuid` is also available. In the official app's send code, charging points carry a `vwPoiReference` and charging-station information where applicable ([FINDINGS §13](FINDINGS.md)).

## 3. Sanity check with an independent physics model

Claude recalculated the plan independently to check that Porsche's plan is reasonable (a cross-check, not a replacement for Porsche's planner).

- **Route shape**: the ROUTE_CALCULATE `legs[].points` (about 11,566 points) downsampled to 142 points at ~6 km spacing.
- **Elevation**: Open-Elevation (coordinates in the **POST body**, never in the URL). About 20–4,520 ft, including the Tehachapi/Tejon passes.
- **Weather**: real Open-Meteo data at 6 points (coordinates rounded to 0.1°). 49–60°F, light to moderate wind.
- **Consumption model**: longitudinal dynamics (aero drag 0.5ρ·CdA·v² + rolling resistance + gradient potential energy + regeneration + HVAC/auxiliaries).
  - Vehicle (Taycan 4S Cross Turismo) assumptions: mass 2,400 kg, CdA 0.61 m², Crr 0.011, drivetrain efficiency 0.90, regeneration 0.65, usable battery 85.5 kWh.
  - Pace: constant **75 mph** (an explicit assumption).

Result:

| Leg | Distance | Porsche | Model | Arrival SoC |
|---|---|---|---|---|
| Las Vegas → Baker | 89 mi | 29.3 kWh | 28.5 kWh | 36% |
| Baker → Mojave | 130 mi | 48.7 kWh | 49.9 kWh | 10% |
| Mojave → Coalinga | 163 mi | 51.5 kWh | 50.1 kWh | 11% |
| Coalinga → home | 149 mi | 49.4 kWh | 44.0 kWh | 17% |
| **Total** | **532 mi** | **179 kWh** | **173 kWh** | — |

- **The independent calculation agrees with Porsche within −4% (173 vs 179 kWh)** → with this weather at 75 mph the 3-stop plan is reasonable. The smallest margin is 10% on arrival at Mojave.
- Efficiency: model 325 Wh/mi (≈3.08 mi/kWh) / Porsche 336 Wh/mi.

### Limitations and assumptions (stated honestly)
- A constant 75 mph is applied to the whole route (city start/finish and traffic ignored). Aero drag goes roughly with speed², so at 80 mph total consumption rises 8–10% and the 10% margin at Mojave gets tight.
- CdA / Crr / efficiency are literature estimates for the CT; the weather uses "current" values as a proxy for the driving window; HVAC is a simple model.
- Only coordinates are sent out (no identifying information). Elevation goes in a POST body; weather uses only a few rounded points. Temporary data was deleted after processing.

## 4. Speed / consumption, departure SoC, sending a revised plan (Q&A summary)

- **Specifying desired speed or consumption**: ROUTE_CALCULATE has no such input (FINDINGS §10). The consumption model is internal and depends on the vehicle. Tune with `chargingStopsStrategy` / `minCharge*` / `avoid` / preferred charging providers, etc.
- **Departure SoC**: settable with `currentChargeInSoC` (using the live BATTERY_LEVEL). Recalculating with any value is possible.
- **Units**: responses are always SI. Imperial display is converted on the client (the tables here are already converted).
- **Sending a revised plan to the car**: possible with `ROUTE_CALCULATE` → `GUIDANCE_START`; it appearing on the real car's PCM is confirmed ([FINDINGS §13.5–13.6, §14](FINDINGS.md)). There is no way to force externally calculated consumption or charging times. Because it writes to a real car, every send needs the user's explicit approval.

## 5. Safety and operations notes
- ROUTE_CALCULATE only calculates, but it is a POST to the vehicle command channel, so Claude Code's auto mode safety classifier blocks it. Running it needs a permission-mode switch (approve each time) or user approval.
- Committing to the car (`GUIDANCE_START` / `DESTINATIONS_EDIT`) is an external write. Always follow: show the payload → user approval → send.
- Raw data containing VINs, tokens or locations is never committed (`.gitignore`d; temporary files deleted each time).

## 6. Driving pace and charging-stop optimisation (added 2026-12-06)

### 6.1 Pace sensitivity (+15 mph comparison)
Compared driving paces with the independent physics model (real elevation, real weather, Taycan 4S CT assumptions).

| Pace | Total consumption | Efficiency | Driving time (532 mi) |
|---|---|---|---|
| 75 mph (baseline) | 172 kWh | 323 Wh/mi | 7.1 h |
| **85 mph (≈ limit 70 + 15)** | **200 kWh** | **375 Wh/mi** | **6.3 h** |

- +15 mph raises **total consumption by about 16%**. Driving is about 50 min shorter, but charging the extra energy adds about 10–15 min → **net about 35–40 min saved**.
- **Speed cannot be sent through the API** (neither ROUTE_CALCULATE nor GUIDANCE_START has a speed input). To reflect a faster pace in the car, raise `evRouteOptions.minChargeAtChargingStops` / `minChargeAtDestination` (SoC floors) instead of a speed.

### 6.2 Stop optimisation under a "departure SoC ≤ 80%" constraint
At 85 mph, keeping the original 3 stops needs **82–83% at departure** on the long legs, which enters the taper region above 70% and slows charging. To avoid that, an optimisation that repositions the stops was implemented and run:

- **Candidate chargers**: from live `POST …/pois/search` (perimeter at several points along the route). **Only CCS-capable (`type2_ccs` etc.) and DC ≥ 150 kW** (the Taycan uses CCS; Tesla-only connectors excluded; Porsche's official plan also picks CCS EA stations).
- **Consumption**: cumulative consumption E(d) from the physics model at the chosen pace.
- **Charging time**: integrated over the Taycan 800 V taper curve (~250 kW at <40% → ~80 kW at 75–80%).
- **Optimisation**: place stops so that departure ≤ 80%, arrival at each stop ≥ 10%, destination ≥ 10–15%, with the fewest stops and avoiding the taper (staying in the fast range).

**Result (85 mph, departure ≤ 80%, home ≥ 15%)**:

| # | Station | Location | Power | Arrive → depart | Charging |
|---|---|---|---|---|---|
| 1 | Monta PowerStation | Baker ~101 mi | 360 kW | 23% → 80% | 17 min |
| 2 | Electrify America (Comfort Inn) | Mojave ~221 mi | 350 kW | 20% → 80% | 18 min |
| 3 | Electrify America (Harris Ranch) | Coalinga ~384 mi | 350 kW | 15% → 79% | 19 min |
| 🏁 | Home | Sunnyvale 533 mi | — | 15% on arrival | — |

- Every departure stays **within 80%** (80/80/79%), barely touching the taper region. 54 min of charging in total / 6.3 h driving / about 7.4 h overall.
- With the original official stops (first stop at Baker, 89 mi), 85 mph needs 82–83% at departure, violating 80%. **Moving the first stop back to ~101 mi and using each arrival down to 15–23%** keeps 3 stops within 80%.

### 6.3 Structural limits (important)
- **The API has no per-stop "maximum SoC" field**. `minChargeAtChargingStops` is only a floor. So "≤ 80%" is achieved by **where the stops are placed**, and if the car re-plans while driving it may still choose more than 80% (it is not a hard cap).
- The structure of `guidanceDestinations` elements was later settled by decrypted observation and live sends ([FINDINGS §13.4–13.6](FINDINGS.md)). Each element is an entry with a `destination` (`entryType`, address tokens, coordinates, etc.), not the shape in 6.4 below.
- The taper curve and vehicle parameters (mass / CdA / Crr / efficiency) are estimates. The chargers are real stations from the Porsche POI database.

### 6.4 Revised GUIDANCE_START payload (estimate at the time — **not the actual structure**)

> This example is an estimate from the decompiled code; the real `guidanceDestinations[]` elements have the shape in [FINDINGS §13.4](FINDINGS.md). For a working implementation see [porsche-connect-mcp](https://github.com/tipo122/porsche-connect-mcp).

```json
{
  "key": "GUIDANCE_START",
  "payload": {
    "spin": null,
    "guidanceDestinations": [
      {"chargingParkID": "<Baker/Monta UUID>",     "waypointType": "chargingWaypoint", "pauseTimeInSeconds": 0},
      {"chargingParkID": "<Mojave EA UUID>",        "waypointType": "chargingWaypoint", "pauseTimeInSeconds": 0},
      {"chargingParkID": "<Coalinga EA UUID>",      "waypointType": "chargingWaypoint", "pauseTimeInSeconds": 0},
      {"waypoint": {"latitude": <home latitude>, "longitude": <home longitude>}, "chargingParkID": null, "waypointType": "destination", "pauseTimeInSeconds": 0}
    ],
    "expirationTime": null,
    "routeOptions": {"avoidTollRoads": false, "avoidVignette": false, "avoidMotorways": false, "avoidFerries": false, "avoidCarTrains": false, "avoidSeasonallyLimited": false, "preferHighPass": false, "avoidHovLanes": false},
    "evRouteOptions": {"tripPlaner": true, "minChargeAtDestination": 15, "minChargeAtChargingStops": 15, "preferPlugAndCharge": true, "preferSelectedPartner": false, "allowChargingPlugAdapter": false}
  }
}
```
→ Real UUIDs are filled in at run time from live ROUTE_CALCULATE / POI search. Send only after the `GUIDANCE_START` structure is verified live and the user approves.

### 6.5 Next stages (status as of 2026-12-08)
1. **Send experiment** — **done** (FINDINGS §13.5–13.6): `GUIDANCE_START` (first the minimal destination-only form, then with charging waypoints) was sent to the real car to verify the response, the navigation display and the payload structure.
2. **Automation service** — **partly done** in [porsche-connect-mcp](https://github.com/tipo122/porsche-connect-mcp) (FINDINGS §14): resolving the current location and destination → ROUTE_CALCULATE → GUIDANCE_START, with explicit confirmation before sending, running on Cloud Run. **Not implemented**: taking the driving pace as an argument, the physics model, live CCS search for repositioning, and the taper optimisation from §6.1–6.2.
