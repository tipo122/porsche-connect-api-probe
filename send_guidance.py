#!/usr/bin/env python3
"""GUIDANCE_START を Taycan に送るテスト用スクリプト（多拠点ルートの「車に送信」）。

純正 My Porsche アプリの「車に送信」を実機の TLS 復号で観測した構造（docs/FINDINGS.md
§13.4）を再現する。アプリは `POST /connect/v1/vehicles/{VIN}/commands` に、
`ROUTE_CALCULATE`（計算）→ `GUIDANCE_START`（実車ナビへ送信）の2本を投げる。

  payload(GUIDANCE_START) = {
    spin, guidanceDestinations[ {destination:{entryType, tokens, metaTokens,
      locationTokens.geoLocation[].location{lat,lng,altitude}, entryFlags,
      isFromOnlineSearch, chargingStationInformation}, googleReference,
      vwPoiReference, telephoneNumbers, hasBeenReached, isUserCreated,
      destinationMemoryUid, manualChargingTime} ... ],
    expirationTime, routeOptions, evRouteOptions }

安全
  - デフォルトは dry-run（送信する JSON を表示するだけ）。
  - `GUIDANCE_START` は **実車のナビに書き込む外向き操作**。実送信は `--send` を付け、
    かつ表示された JSON を人が確認してから。
  - 認証は porsche.session のトークンを読むだけ（パスワード/S-PIN は扱わない）。

使い方（コンテナ内）:
  # 現在地を確認
  python send_guidance.py --vin WP0... --show-location
  # dry-run（単一目的地）
  python send_guidance.py --vin WP0... --dest 37.3861,-122.0839,"Googleplex"
  # dry-run（多拠点：先頭から順に経由）
  python send_guidance.py --vin WP0... --dest 36.1,-115.2,"A" --dest 37.4,-122.0,"B"
  # 先に ROUTE_CALCULATE も実行（計算の確認。--send 時のみ実POST）
  python send_guidance.py --vin WP0... --dest 37.4,-122.0 --with-route-calc
  # 実送信（実車のナビへ）
  python send_guidance.py --vin WP0... --dest 37.4,-122.0,"B" --send
"""
import argparse
import asyncio
import json
import sys

from pyporscheconnectapi.account import PorscheConnectAccount
from pyporscheconnectapi.connection import Connection

SESSION = "/workspace/porsche.session"

# 純正アプリ観測時の既定（docs/FINDINGS.md §13.4）
ROUTE_OPTIONS = {
    "avoidTollRoads": False,
    "avoidVignette": False,
    "avoidMotorways": False,
    "avoidFerries": False,
    "avoidCarTrains": False,
    "avoidSeasonallyLimited": None,
    "preferHighPass": None,
    "avoidHovLanes": False,
}
EV_ROUTE_OPTIONS = {
    "tripPlaner": True,
    "minChargeAtDestination": 10,
    "minChargeAtChargingStops": 10,
    "preferBrandChargingServices": [],
    "preferPlugAndCharge": False,
    "preferSelectedPartner": None,
    "allowChargingPlugAdapter": False,
}


def parse_dest(s: str):
    """'lat,lng' または 'lat,lng,name' を (lat, lng, name) に。"""
    parts = s.split(",", 2)
    if len(parts) < 2:
        raise ValueError(f"--dest は 'lat,lng[,name]' 形式: {s!r}")
    lat = float(parts[0])
    lng = float(parts[1])
    name = parts[2].strip().strip('"') if len(parts) == 3 else ""
    return lat, lng, name


def guidance_destination(lat: float, lng: float, name: str):
    """素の地点（ドロップピン相当）の最小 GuidanceDestination。

    観測では充電POIは entryType=POI で POI メタと chargingStationInformation を持つが、
    任意座標の目的地は entryType=OFFROAD_LOCATION、entryFlags/chargingStationInformation は
    null で送られていた（§13.4）。本テストは後者の最小形で地点を送る。

    注意（§13.6）: この最小形は tokens の住所（city/street/houseNumber/postCode/state/
    country）と metaTokens.countryCode が空のため、GUIDANCE_START は目的地の依存解決に
    失敗して **424 Failed Dependency** を返す。任意座標を目的地にするときは、送信前に
    住所を逆ジオコーディングして tokens を埋め、isUserCreated=true にすること
    （--from-guidance-json で住所完備の本文を渡すのが確実）。充電POIは ROUTE_CALCULATE
    由来の住所が入るため問題ない。
    """
    return {
        "destination": {
            "entryType": "OFFROAD_LOCATION",
            "tokens": {
                "name": [name] if name else [],
                "city": [], "street": [], "postCode": [], "cityPart": [],
                "houseNumber": [], "country": [], "category": [], "brand": [], "state": [],
            },
            "metaTokens": {
                "countryAbbreviation": [], "stateAbbreviation": [], "countryCode": [],
                "categoryId": [], "icon": [], "uri": [],
            },
            "locationTokens": {
                "geoLocation": [{
                    "location": {"latitude": lat, "longitude": lng, "altitude": None},
                    "name": name or "",
                }],
                "accessPoints": [],
                "imprecise": [],
            },
            "entryFlags": None,
            "isFromOnlineSearch": False,
            "chargingStationInformation": None,
        },
        "googleReference": None,
        "vwPoiReference": None,
        "telephoneNumbers": None,
        "hasBeenReached": False,
        "isUserCreated": False,
        "destinationMemoryUid": None,
        "manualChargingTime": None,
    }


async def poll_status(conn, vin, resp):
    sid = (resp or {}).get("status", {}).get("id")
    if not sid:
        return
    for _ in range(20):
        await asyncio.sleep(2)
        st = await conn.get(f"/connect/v1/vehicles/{vin}/commands/{sid}")
        print("status:", json.dumps(st, ensure_ascii=False, default=str))
        res = (st or {}).get("status", {}).get("result")
        if res and res not in ("ACCEPTED", "IN_PROGRESS"):
            break


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vin", required=True)
    ap.add_argument("--dest", action="append", default=[],
                    help="'lat,lng[,name]'。複数指定で順に経由（最後が最終目的地）")
    ap.add_argument("--start", help="lat,lng of start（既定: 車の現在地。ROUTE_CALCULATE 用）")
    ap.add_argument("--with-route-calc", action="store_true",
                    help="先に ROUTE_CALCULATE も行う（純正アプリと同順）")
    ap.add_argument("--from-guidance-json",
                    help="GUIDANCE_START ペイロード(JSON)をファイルからそのまま読んで送る"
                         "（--dest から組み立てる代わり）")
    ap.add_argument("--soc", type=int,
                    help="ROUTE_CALCULATE の currentChargeInSoC を明示指定（既定: 車両の BATTERY_LEVEL）")
    ap.add_argument("--send", action="store_true", help="実際に送信する（実車への書き込み）")
    ap.add_argument("--show-location", action="store_true")
    ap.add_argument("--session", default=SESSION)
    args = ap.parse_args()

    with open(args.session, encoding="utf-8") as f:
        token = json.load(f)
    conn = Connection(token=token)
    account = PorscheConnectAccount(connection=conn)
    vehicle = await account.get_vehicle(args.vin)
    if vehicle is None:
        await conn.close()
        sys.exit(f"vehicle {args.vin} not found")

    await vehicle.get_stored_overview()
    gps = vehicle.data.get("GPS_LOCATION", {}) or {}
    cur = None
    if gps.get("latitude") is not None:
        cur = {"latitude": gps["latitude"], "longitude": gps["longitude"]}
    soc = vehicle.data.get("BATTERY_LEVEL", {})
    cur_soc = soc.get("percent") if isinstance(soc, dict) else None

    if args.show_location:
        print(json.dumps({"vin": args.vin, "current_location": cur,
                          "battery_percent": cur_soc, "raw_gps": gps},
                         indent=2, ensure_ascii=False))
        await conn.close()
        return

    # ---- GUIDANCE_START ペイロードの用意（ファイル読み or --dest から組立） ----
    from_json_payload = None
    if args.from_guidance_json:
        with open(args.from_guidance_json, encoding="utf-8") as f:
            from_json_payload = json.load(f)
        if from_json_payload.get("key") != "GUIDANCE_START":
            await conn.close()
            sys.exit("--from-guidance-json の key が GUIDANCE_START ではありません")
        gds = from_json_payload.get("payload", {}).get("guidanceDestinations", [])
        if not gds:
            await conn.close()
            sys.exit("--from-guidance-json に guidanceDestinations がありません")
        # ROUTE_CALCULATE の最終目的地用に各地点の座標・名称を取り出す
        dests = []
        for gd in gds:
            loc = gd["destination"]["locationTokens"]["geoLocation"][0]["location"]
            nm = gd["destination"]["locationTokens"]["geoLocation"][0].get("name", "")
            dests.append((loc["latitude"], loc["longitude"], nm or ""))
    else:
        if not args.dest:
            await conn.close()
            sys.exit("--dest 'lat,lng[,name]' が必要です（または --from-guidance-json）")
        dests = [parse_dest(d) for d in args.dest]

    # ---- optional ROUTE_CALCULATE (計算のみ。実POST は --send 時) ----
    if args.with_route_calc:
        start = None
        if args.start:
            la, ln, _ = parse_dest(args.start + ",") if "," in args.start else (None, None, None)
            start = {"latitude": float(args.start.split(",")[0]),
                     "longitude": float(args.start.split(",")[1])}
        else:
            start = cur
        if start is None:
            await conn.close()
            sys.exit("ROUTE_CALCULATE の始点が取れません（--start 指定か現在地取得が必要）")
        rc = {
            "key": "ROUTE_CALCULATE",
            "payload": {
                "spin": None,
                "vin": args.vin,
                "locations": {
                    "start": start,
                    "destination": {"latitude": dests[-1][0], "longitude": dests[-1][1]},
                },
                "minChargeAtDestinationInSoC": 10,
                "minChargeAtChargingStopsInSoC": 10,
                **({"currentChargeInSoC": args.soc if args.soc is not None else cur_soc}
                   if (args.soc is not None or cur_soc is not None) else {}),
                "traffic": True,
            },
        }
        print("=== ROUTE_CALCULATE (POST /connect/v1/vehicles/{vin}/commands) ===")
        print(json.dumps(rc, indent=2, ensure_ascii=False))
        if args.send:
            print("\n[SEND] ROUTE_CALCULATE 送信...")
            resp = await conn.post(f"/connect/v1/vehicles/{args.vin}/commands", json=rc)
            print("response:", json.dumps(resp, indent=2, ensure_ascii=False, default=str))
            await poll_status(conn, args.vin, resp)

    # ---- GUIDANCE_START (実車ナビへ送信) ----
    if from_json_payload is not None:
        payload = from_json_payload
    else:
        payload = {
            "key": "GUIDANCE_START",
            "payload": {
                "spin": None,
                "guidanceDestinations": [guidance_destination(la, ln, nm) for (la, ln, nm) in dests],
                "expirationTime": None,
                "routeOptions": ROUTE_OPTIONS,
                "evRouteOptions": EV_ROUTE_OPTIONS,
            },
        }
    print("\n=== GUIDANCE_START (POST /connect/v1/vehicles/{vin}/commands) ===")
    print(f"経由地 {len(dests)} 件: " + " -> ".join(nm or f"({la},{ln})" for la, ln, nm in dests))
    print(json.dumps(payload, indent=2, ensure_ascii=False))

    if not args.send:
        print("\n[dry-run] --send が無いので送信しません。")
        await conn.close()
        return

    print("\n[SEND] GUIDANCE_START 送信します（実車のナビへ書き込み）...")
    resp = await conn.post(f"/connect/v1/vehicles/{args.vin}/commands", json=payload)
    print("response:", json.dumps(resp, indent=2, ensure_ascii=False, default=str))
    await poll_status(conn, args.vin, resp)
    await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
