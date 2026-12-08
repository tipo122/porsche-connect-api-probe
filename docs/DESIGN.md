# Design notes (goal, architecture, decisions, next steps)

**English** | [日本語](DESIGN.ja.md)

> **Status (2026-12-08)**: the goal is achieved. The MCP server is implemented in the separate repository [porsche-connect-mcp](https://github.com/tipo122/porsche-connect-mcp) and runs on Cloud Run as a claude.ai custom connector. Sending to the real car's navigation from the Claude voice mode on CarPlay has been confirmed. For what is confirmed and what is still open, see "Start here" at the top of [FINDINGS](FINDINGS.md). The design below is the original plan; the differences from the implementation are summarised in "What changed in the implementation" further down.

## Goal

During a conversation with Claude, **create a route with a charging plan and send it to my own Porsche (Taycan)'s navigation**.
To do that, **host a Python API on Google Cloud and run it as an MCP server**, so Claude can send routes and destinations to my car.

## Decisions (chosen by the user)

- **Hosting: Google Cloud Run** (ideal for a remote MCP that needs an always-reachable HTTP endpoint; tokens in Secret Manager; scale-to-zero keeps it cheap).
- **Route calculation: Porsche's own `ROUTE_CALCULATE`** (the server calculates an EV route with charging stops; no extra routing API needed).
- **First milestone: verify the send command on the real car** (find out with one test send which command makes it appear on the navigation).

## Architecture

```mermaid
flowchart TB
    U["User"] --> C["Claude (chat)"]
    C -- "MCP (HTTP/SSE)" --> M

    subgraph CR["Cloud Run: Python MCP server"]
        direction TB
        M["MCP tool layer"]
        M --> T1["search_destination(text)"]
        M --> T2["search_chargers(area/route)"]
        M --> T3["plan_route(start, dest, minSoC)"]
        M --> T4["send_to_car(mode)"]
        A["payload building (deterministic)"]
        T3 --> A
        T4 --> A
        SEC[("Secret Manager<br/>refresh token")] --> M
    end

    T1 -- "POI search" --> P
    T2 -- "chargepoint" --> P
    A -- "ROUTE_CALCULATE →<br/>GUIDANCE_START" --> P
    P["Porsche API<br/>api.ppa.porsche.com/app"] --> CAR["Taycan navigation"]
```

> Claude only passes intent and picks from candidates. Resolution (geocoding / charger IDs) and payload building are done deterministically by the MCP server, using values from the Porsche API.

### Division of roles (key principle)
- **Claude passes "intent" and picks from candidates, nothing more.** It never **invents** IDs or coordinates for the payload.
- **The MCP server does "resolution + building".** It gets geocoding and charger IDs from the Porsche API and builds the
  reverse-engineered payload schema (`docs/FINDINGS.md`) deterministically with typed functions.
- Why: Porsche-issued IDs (`vwPoiReference` / `chargingParkUuid`) fit the payload directly, one authentication is enough, and no external API key is needed.

### Two modes
1. **Coordinates + SoC → charging planned by the server** (simple; implement first): destination name → geocoding → `ROUTE_CALCULATE` (with min SoC). Porsche plans the charging.
2. **Pin specific chargers**: get IDs from POI / charger search → put them in `chargingParkID` / `chargingParkId` → `ROUTE_CALCULATE`.

### Send flow (example: create a route → send it to the car)

```mermaid
sequenceDiagram
    actor User
    participant Claude
    participant MCP as MCP (Cloud Run)
    participant Porsche as Porsche API
    participant Car as Taycan

    User->>Claude: "To X, 30% on arrival, prefer fast charging"
    Claude->>MCP: search_destination("X")
    MCP->>Porsche: POST /poi-search/.../pois/search
    Porsche-->>MCP: candidates [name, lat/lng, vwPoiReference]
    MCP-->>Claude: candidate list
    Claude->>MCP: plan_route(start, dest, minSoC=30)
    MCP->>Porsche: POST /commands (ROUTE_CALCULATE)
    Porsche-->>MCP: routes + charging stops (with IDs)
    MCP-->>Claude: route summary (charging / duration)
    Claude->>User: present the route and confirm
    User->>Claude: OK to send
    Claude->>MCP: send_to_car(dest/route)
    MCP->>Porsche: POST /commands (ROUTE_CALCULATE)
    MCP->>Porsche: POST /commands (GUIDANCE_START)
    Porsche->>Car: shown on the navigation
    Porsche-->>MCP: PERFORMED (synchronous response)
    MCP-->>Claude: sent
```

### Inside a command send (asynchronous commands)

> The navigation commands `ROUTE_CALCULATE` / `GUIDANCE_START` respond synchronously (`result:"PERFORMED"`); no polling is needed (FINDINGS §10, §13.5). The diagram below is for commands that return `ACCEPTED`.

```mermaid
sequenceDiagram
    participant MCP as MCP server
    participant API as Porsche API

    MCP->>API: POST /app/connect/v1/vehicles/{VIN}/commands<br/>{ key, payload }
    API-->>MCP: { status: { id, result: ACCEPTED } }
    loop until done
        MCP->>API: GET /commands/{id}
        API-->>MCP: status (IN_PROGRESS / SUCCESS / ERROR)
    end
```

### Authentication (cloud)
- Login (email + password + CAPTCHA) is **done once by the user** (Claude never handles the password or CAPTCHA).
- **Store the resulting refresh token in Cloud Secret Manager** → the service refreshes with it from then on.
- Put authentication on the MCP endpoint itself too (don't leave it open).

## Implementation notes

- Built on `pyporscheconnectapi` (supports the new API and has command sending).
- **Add what is missing ourselves**: `ROUTE_CALCULATE` sending, `DESTINATIONS_EDIT` sending, POI search and chargepoint search are
  wrappers that call the paths with `connection.get/post` (as specified in `docs/FINDINGS.md`).
- The MCP server uses the Python MCP SDK and runs on Cloud Run over streamable HTTP.

## Safety

- Sending to the car is an **outward-facing action**. Show the content (JSON) and **confirm every time** before sending (`send_route.py` is dry-run by default).
- Token files (`porsche.session`, `porsche_captcha.html`, `out/`) are in `.gitignore`. Personal information such as VINs is never
  written in committed documents.

## What changed in the implementation (vs. the original plan)

- **Send command**: the plan assumed `DESTINATIONS_EDIT`, but what makes the navigation guide you is `ROUTE_CALCULATE` → `GUIDANCE_START` (FINDINGS §13). `DESTINATIONS_EDIT` only edits saved destinations.
- **Destination resolution**: Porsche's POI search cannot handle place names (FINDINGS §9.2). Place names and the address for coordinates are resolved with an external geocoder (Nominatim). This resolution is mandatory, because `GUIDANCE_START` returns 424 when the final destination's address tokens are empty (FINDINGS §13.6).
- **Authentication of the MCP endpoint**: claude.ai custom connectors cannot pass Cloud Run's IAM authentication. So Cloud Run accepts unauthenticated requests and the server implements owner-only OAuth itself (FINDINGS §14.3).
- **Send safety**: dry-run by default. The dry-run result is read aloud, and only after the user agrees out loud is it sent with the `plan_token`.
- **Tokens**: Porsche's refresh token changes on every refresh, so it is written back to where it is stored (local file / Secret Manager).

## Status

**Done**: APK analysis; live checks of capabilities, POI search, `ROUTE_CALCULATE` and `GUIDANCE_START`; the MCP server (separate repository); deployment to Cloud Run; registration as a claude.ai connector. From the voice mode on iPhone / CarPlay, sending to the real car's navigation and actually navigating there are confirmed.

## Open questions

- Whether, on a long route, the charging stops appear on the PCM as waypoints.
- The maximum number of `guidanceDestinations[]`.
- Whether, on Cloud Run, a refreshed Porsche token is written back to Secret Manager.
- The concrete values (enums) `avoid` / `sectionTypes` / `preferredMSPs` accept.

Resolved (original questions):
- The exact request body of POI search → FINDINGS §9.1 (geographic queries only; `orderByDistance` is rejected).
- Where `DESTINATIONS_EDIT`'s `snapshotId` comes from → `measurements[0].value.snapshotId` of `GET …?mf=DESTINATIONS` (FINDINGS §12.2).
- Whether the `ROUTE_CALCULATE` result appears on the navigation → it doesn't; `GUIDANCE_START` is needed (FINDINGS §10, §13).
