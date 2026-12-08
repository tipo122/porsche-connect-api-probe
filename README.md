# porsche-connect-api-probe

**English** | [日本語](README.ja.md)

A project to **plan a route with an EV charging plan in a conversation with Claude and send it to my own Porsche (Taycan)'s navigation**. This repository holds the API analysis notes and the test scripts. The finished MCP server lives in a separate repository, [porsche-connect-mcp](https://github.com/tipo122/porsche-connect-mcp).

> **Status (2026-12-08): the goal is achieved.** From the Claude voice mode on iPhone / CarPlay, through conversation alone, it reads the car's status → plans a route with charging → gets spoken confirmation → sends it to the real car's PCM navigation → and the car actually navigates there.
>
> If you are new here, start with "Start here" at the top of [`docs/FINDINGS.md`](docs/FINDINGS.md) (tables of what is confirmed and what is still open).

## Architecture (overview)

```mermaid
flowchart LR
    C["Claude (chat / CarPlay voice)"] -- "MCP (streamable HTTP)<br/>+ OAuth" --> M["MCP server<br/>(Cloud Run)"]
    M -- "POI search / chargepoint" --> P["Porsche API<br/>api.ppa.porsche.com/app"]
    M -- "ROUTE_CALCULATE →<br/>GUIDANCE_START" --> P
    P --> CAR["Taycan navigation"]
```

See [`docs/DESIGN.md`](docs/DESIGN.md) for the detailed diagrams and send sequence.

## What we found (summary)

- **How to send a route to the car**: send two requests in a row, `ROUTE_CALCULATE` then `GUIDANCE_START`, to `POST https://api.ppa.porsche.com/app/connect/v1/vehicles/{VIN}/commands` (body `{"key": "<command>", "payload": {...}}`). Confirmed by decrypting the official app's traffic, and an API client also sent successfully to the real car ([FINDINGS §13](docs/FINDINGS.md)).
- **`ROUTE_CALCULATE`** only calculates; nothing appears on the navigation. The departure SoC and minimum SoC values are required (without them: 400 `45F01`).
- **`GUIDANCE_START`** returns 424 if no `ROUTE_CALCULATE` was sent first, or if the final destination's address tokens are empty.
- **Resolving place names**: not possible with the Porsche API (the app uses Google Places). With coordinates and an address from an external geocoder (Nominatim), sending works.
- **Charging stations**: available from Porsche's POI search (`pois/search`). Adding `orderByDistance` causes a 400.
- **`DESTINATIONS_EDIT`** edits saved destinations; it does not start guidance.
- **Authentication**: `identity.porsche.com` (with CAPTCHA). Log in once on your own machine, then use the refresh token. The refresh token changes on every refresh, so write it back to wherever it is stored.
- **Still open**: whether the charging stops of a long route appear on the PCM as waypoints, and a few more (full list at the top of [FINDINGS](docs/FINDINGS.md)).

## What has been done

- Decompiled the APK (`com.porsche.one` v21.26.48) and identified the send endpoint, the `ROUTE_CALCULATE` payload, the lists of commands and measurements, and the resolution APIs ([FINDINGS](docs/FINDINGS.md)).
- Logged in with `pyporscheconnectapi` and checked vehicle capabilities, POI search, saved destinations and `ROUTE_CALCULATE` live.
- Hooked the official app's TLS with frida on an emulator and confirmed that "Send to vehicle" is `ROUTE_CALCULATE` → `GUIDANCE_START` ([§13.4](docs/FINDINGS.md)).
- Sent to the real car from `send_guidance.py` and confirmed it appeared on the PCM ([§13.5–13.6](docs/FINDINGS.md)).
- An orchestration experiment (conversation → API resolution → plan → verification with an independent physics model). Energy use agreed with Porsche's calculation within −4% ([ORCHESTRATION](docs/ORCHESTRATION.md)).
- Implemented the MCP server in a separate repository and ran it on Cloud Run with OAuth as a claude.ai custom connector, up to real use from CarPlay voice mode ([§14](docs/FINDINGS.md)).

## Development environment (Docker)

Starts a Python 3.13 container with the repository mounted at `/workspace`. Detects the environment (normal PC / cloud) automatically.

```bash
make          # help
make up       # build and start
make shell    # shell inside the container
make run      # run the sample (src/hello.py)
make down     # stop and remove
```

To add packages, list them in `requirements.txt` and run `make up` (or `docker compose up -d --build`).
`requirements.txt` currently includes `pyporscheconnectapi`.

### Using the test scripts (inside the container, `/workspace`)

Log in once first to create the token (type the password and CAPTCHA yourself):
```bash
make shell
# inside the container:
porschecli -e <your Porsche email> -s /workspace/porsche.session -j list
#   if a CAPTCHA appears, open porsche_captcha.html in a browser and enter the characters
```

Check capabilities (read-only):
```bash
docker compose exec -T dev python /workspace/probe_capabilities.py /workspace/porsche.session
```

Route calculation test (`ROUTE_CALCULATE`; dry-run by default, `--send` to actually send):
```bash
docker compose exec -T dev python /workspace/send_route.py --vin <VIN> --dest <lat,lng>        # dry-run
docker compose exec -T dev python /workspace/send_route.py --vin <VIN> --dest <lat,lng> --send  # actually send
```

Send-to-car test (`GUIDANCE_START`; reproduces the structure of the official app's "Send to vehicle" observed in §13.4; dry-run by default):
```bash
# dry-run (single / multi-stop; the last one is the final destination)
docker compose exec -T dev python /workspace/send_guidance.py --vin <VIN> --dest "<lat,lng,name>"
docker compose exec -T dev python /workspace/send_guidance.py --vin <VIN> --dest "<lat,lng,A>" --dest "<lat,lng,B>"
# send to the real car's navigation (review the content first)
docker compose exec -T dev python /workspace/send_guidance.py --vin <VIN> --dest "<lat,lng,name>" --send
```

> ⚠️ `--send` acts on the real car (`GUIDANCE_START` in particular writes to the car's navigation). Review the content (JSON) before sending.
> `porsche.session` (tokens), `porsche_captcha.html` and `out/` are in `.gitignore`. Never commit VINs or similar.

## Plain start on a normal PC
```bash
git clone https://github.com/tipo122/porsche-connect-api-probe.git
cd porsche-connect-api-probe
docker compose up -d --build
docker compose exec dev bash
docker compose down
```
Only when you need `git` or C-extension builds: `docker compose build --build-arg INSTALL_APT=true`.

## Behind a corporate proxy (TLS interception)
Put the CA certificate in `certs/` before building, and pip works through HTTPS interception.
```bash
cp /path/to/corporate-ca.crt certs/
docker compose up -d --build
```

## Reproducing in the Anthropic cloud sandbox
```bash
cp /root/.ccr/ca-bundle.crt certs/proxy-ca.crt
docker compose -f compose.yaml -f compose.cloud.yaml up -d --build
docker compose -f compose.yaml -f compose.cloud.yaml exec dev bash
```
(If the Docker daemon is not running, start it first with `dockerd &`.)

## Files
- `Dockerfile` / `compose.yaml` / `compose.cloud.yaml` / `Makefile` … development environment.
- `requirements.txt` / `src/` … dependencies and a sample.
- `probe_capabilities.py` / `send_route.py` / `send_guidance.py` / `porsche_api.py` … API test scripts.
- `docs/` … design and analysis documents (each also available in Japanese as `*.ja.md`):
  - [`DESIGN.md`](docs/DESIGN.md) … goal, architecture, decisions, and what changed in the implementation.
  - [`FINDINGS.md`](docs/FINDINGS.md) … API reverse-engineering results.
  - [`API_SURFACE.md`](docs/API_SURFACE.md) … list of endpoints / commands / measurements.
  - [`ROUTE_CALCULATE.md`](docs/ROUTE_CALCULATE.md) … ROUTE_CALCULATE payload details.
  - [`ORCHESTRATION.md`](docs/ORCHESTRATION.md) … log of the conversation → API resolution → plan → independent physics check experiment.
- [`tools/android-capture/`](tools/android-capture/README.md) … emulator capture setup used to observe the official app's traffic.
- `Dockerfile` … based on Python 3.13-slim. Pulls CAs from certs/; apt is optional.
- `compose.yaml` … general start configuration.
- `compose.cloud.yaml` … cloud-only override (host network + proxy).

## Porsche Connect API verification workflow
Working notes for personal interoperability testing with my own vehicle and my own Porsche ID account.

### Who runs what
- **jadx (APK decompilation) runs on the host.** It is a Java tool; install it with `brew install jadx` (Mac) or similar. Its output is text, so the container can read it too.
- **pyporscheconnectapi (send tests) runs in the container.** It is in `requirements.txt` for reproducibility.

### Where secrets and analysis targets go (all in .gitignore; never commit them)
- `data/session.json` … Porsche login tokens. **Never display or send them anywhere; handle them only on your own machine.**
- `apk/` … the `*.apkm` / `*.apk` being analysed.
- `out/` … jadx decompilation output.

### Outline of the steps
```bash
# 1) decompile the APK on the host (example)
jadx -d out/jadx apk/com.porsche.one_*.apkm

# 2) start the container and run send tests
make up
make shell
# inside the container: read with pyporscheconnectapi using data/session.json → send (only after explicit permission)
```

> Note: the `_send_command` family **writes** to the account. Review the payload every time and send only with the owner's explicit permission. Never send destructive or irreversible operations. Reverse engineering may conflict with Porsche's terms; limit it to your own vehicle and account.
