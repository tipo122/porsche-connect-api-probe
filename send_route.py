#!/usr/bin/env python3
"""ROUTE_CALCULATE をTaycanに送るテスト用スクリプト。

デフォルトは dry-run（JSONを表示するだけ、送信しない）。
実際に送るときだけ --send を付ける。
認証は porsche.session のトークンを読むだけ（パスワード/S-PINは扱わない）。

使い方（コンテナ内）:
  # 現在地を表示
  python send_route.py --vin WP0... --show-location
  # dry-run（送る内容を確認）
  python send_route.py --vin WP0... --dest 48.1372,11.5756
  # 実送信
  python send_route.py --vin WP0... --dest 48.1372,11.5756 --send
"""
import argparse
import asyncio
import json
import sys

from pyporscheconnectapi.account import PorscheConnectAccount
from pyporscheconnectapi.connection import Connection

SESSION = "/workspace/porsche.session"


def parse_latlng(s: str):
    lat, lng = (float(x) for x in s.split(","))
    return {"latitude": lat, "longitude": lng}


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vin", required=True)
    ap.add_argument("--dest", help="lat,lng of destination")
    ap.add_argument("--start", help="lat,lng of start (default: 車の現在地)")
    ap.add_argument("--send", action="store_true", help="実際に送信する")
    ap.add_argument("--show-location", action="store_true")
    ap.add_argument("--session", default=SESSION)
    args = ap.parse_args()

    with open(args.session, encoding="utf-8") as f:
        token = json.load(f)
    conn = Connection(token=token)
    account = PorscheConnectAccount(connection=conn)
    vehicle = await account.get_vehicle(args.vin)
    if vehicle is None:
        sys.exit(f"vehicle {args.vin} not found")

    # 現在地（stored overview から）
    await vehicle.get_stored_overview()
    gps = vehicle.data.get("GPS_LOCATION", {})
    cur = None
    if gps.get("latitude") is not None:
        cur = {"latitude": gps["latitude"], "longitude": gps["longitude"]}
    elif gps.get("location"):
        cur = parse_latlng(gps["location"])

    if args.show_location:
        print(json.dumps({"vin": args.vin, "current_location": cur, "raw_gps": gps},
                         indent=2, ensure_ascii=False))
        await conn.close()
        return

    if not args.dest:
        sys.exit("--dest lat,lng が必要です")

    start = parse_latlng(args.start) if args.start else cur
    if start is None:
        sys.exit("始点が取れません（--start を指定するか、車の現在地が取得できる状態に）")

    payload = {
        "key": "ROUTE_CALCULATE",
        "payload": {
            "spin": None,
            "vin": args.vin,
            "locations": {"start": start, "destination": parse_latlng(args.dest)},
        },
    }

    print("=== 送信する内容（POST /app/connect/v1/vehicles/{vin}/commands） ===")
    print(json.dumps(payload, indent=2, ensure_ascii=False))

    if not args.send:
        print("\n[dry-run] --send が無いので送信しません。")
        await conn.close()
        return

    print("\n[SEND] 送信します...")
    resp = await conn.post(f"/connect/v1/vehicles/{args.vin}/commands", json=payload)
    print("response:", json.dumps(resp, indent=2, ensure_ascii=False, default=str))
    sid = (resp or {}).get("status", {}).get("id")
    if sid:
        import asyncio as _a
        for _ in range(20):
            await _a.sleep(2)
            st = await conn.get(f"/connect/v1/vehicles/{args.vin}/commands/{sid}")
            print("status:", json.dumps(st, ensure_ascii=False, default=str))
            res = (st or {}).get("status", {}).get("result")
            if res and res != "ACCEPTED" and res != "IN_PROGRESS":
                break
    await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
