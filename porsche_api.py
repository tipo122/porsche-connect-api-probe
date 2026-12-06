#!/usr/bin/env python3
"""porsche_api.py — authenticated live helper for the Porsche Connect "new" API.

Reuses pyporscheconnectapi's Connection only for its OAuth2 token refresh, then
makes raw httpx requests so we can see the real status code and body (including
on 4xx/5xx). This is the tool Claude calls to *resolve* things (vehicles, POI
search, etc.) while orchestrating a route/charging request.

SAFETY
  - Read verbs (vehicles, GET calls, poi-search) are side-effect free.
  - Any write (POST that issues a vehicle command such as ROUTE_CALCULATE or
    DESTINATIONS_EDIT) must be shown as JSON and confirmed by the user first;
    `call POST ...` will refuse unless --yes-i-reviewed-this is passed.

Usage (inside the dev container):
  docker compose exec -T dev python /workspace/porsche_api.py <session> vehicles
  docker compose exec -T dev python /workspace/porsche_api.py <session> call GET /connect/v1/vehicles
  docker compose exec -T dev python /workspace/porsche_api.py <session> call GET '/poi-search/poi-api-porsche/v1/pois?...'
  docker compose exec -T dev python /workspace/porsche_api.py <session> call POST /path '<json>' --yes-i-reviewed-this
"""
import asyncio
import json
import sys

import httpx
from pyporscheconnectapi.connection import Connection
from pyporscheconnectapi.const import API_BASE_URL, USER_AGENT, X_CLIENT_ID

WRITE_GUARD = "--yes-i-reviewed-this"


def _load(session_path):
    with open(session_path) as f:
        return json.load(f)


async def _client(session_path):
    token = _load(session_path)
    conn = Connection(token=token)
    await conn.get_token()  # refresh if needed
    access = conn.token.access_token
    headers = {
        "User-Agent": USER_AGENT,
        "X-Client-ID": X_CLIENT_ID,
        "Authorization": f"Bearer {access}",
        "Accept": "application/json",
    }
    client = httpx.AsyncClient(headers=headers, timeout=30.0)
    return conn, client


def _full(path):
    if path.startswith("http"):
        return path
    if not path.startswith("/"):
        path = "/" + path
    return f"{API_BASE_URL}{path}"


async def do_call(session_path, method, path, body=None):
    conn, client = await _client(session_path)
    try:
        url = _full(path)
        kw = {}
        if body is not None:
            kw["content"] = body
            client.headers["Content-Type"] = "application/json"
        resp = await client.request(method, url, **kw)
        print(f"{method} {url}")
        print(f"HTTP {resp.status_code}")
        print("--- headers (subset) ---")
        for h in ("content-type", "x-request-id", "www-authenticate"):
            if h in resp.headers:
                print(f"{h}: {resp.headers[h]}")
        print("--- body ---")
        text = resp.text
        try:
            print(json.dumps(resp.json(), indent=2, ensure_ascii=False)[:8000])
        except Exception:
            print(text[:4000])
    finally:
        await client.aclose()
        await conn.asyncClient.aclose()


async def do_vehicles(session_path):
    await do_call(session_path, "GET", "/connect/v1/vehicles")


async def do_charging_search(session_path, lat, lon, radius_m):
    """Read-only: find charging POIs within radius_m of (lat, lon).

    Verified live: POST /poi-search/poi-api-porsche/v1/pois/search with a
    `perimeter` geo-query returns charging POIs (id, name, position, operator,
    evse, connectors, power). This is Porsche's charging POI database; it is
    NOT a free-text geocoder (place-name search is Google Places in the app).
    """
    conn, client = await _client(session_path)
    try:
        url = _full("/poi-search/poi-api-porsche/v1/pois/search")
        body = {"perimeter": {"center": {"lat": lat, "lon": lon}, "radius": radius_m}}
        client.headers["Content-Type"] = "application/json"
        resp = await client.post(url, content=json.dumps(body))
        print(f"POST {url}\nperimeter center=({lat},{lon}) radius={radius_m}m\nHTTP {resp.status_code}")
        data = resp.json()
        pois = data.get("pois", []) if isinstance(data, dict) else []
        print(f"charging POIs: {len(pois)}")
        for p in pois:
            pos = p.get("location", {}).get("position", {})
            ch = p.get("charging", {}) or {}
            cpo = (ch.get("charge_point_operator") or {}).get("name")
            maxkw = None
            for dev in ch.get("charging_devices", []) or []:
                for cp in dev.get("charging_points", []) or []:
                    kw = (cp.get("power_specs") or {}).get("nominal_power_output")
                    if kw and (maxkw is None or kw > maxkw):
                        maxkw = kw
            print(json.dumps({
                "id": p.get("id"),
                "name": p.get("name"),
                "lat": pos.get("lat"),
                "lon": pos.get("lon"),
                "operator": cpo,
                "max_kw": maxkw,
            }, ensure_ascii=False))
    finally:
        await client.aclose()
        await conn.asyncClient.aclose()


def main():
    args = sys.argv[1:]
    if len(args) < 2:
        print(__doc__)
        sys.exit(1)
    session_path, verb, rest = args[0], args[1], args[2:]

    if verb == "vehicles":
        asyncio.run(do_vehicles(session_path))
        return

    if verb == "charging-search":
        # charging-search LAT LON [RADIUS_M]
        if len(rest) < 2:
            print("usage: charging-search LAT LON [RADIUS_M]")
            sys.exit(1)
        lat = float(rest[0])
        lon = float(rest[1])
        radius = int(rest[2]) if len(rest) > 2 else 3000
        asyncio.run(do_charging_search(session_path, lat, lon, radius))
        return

    if verb == "call":
        if len(rest) < 2:
            print("usage: call METHOD PATH [JSON_BODY] [--yes-i-reviewed-this]")
            sys.exit(1)
        method = rest[0].upper()
        path = rest[1]
        body = None
        reviewed = WRITE_GUARD in rest
        extra = [a for a in rest[2:] if a != WRITE_GUARD]
        if extra:
            body = extra[0]
        if method in ("POST", "PUT", "PATCH", "DELETE") and not reviewed:
            print(
                f"REFUSED: {method} is a write. Re-run with {WRITE_GUARD} only "
                "after the user has reviewed the exact JSON body above."
            )
            sys.exit(2)
        asyncio.run(do_call(session_path, method, path, body))
        return

    print(f"unknown verb: {verb}")
    print(__doc__)
    sys.exit(1)


if __name__ == "__main__":
    main()
