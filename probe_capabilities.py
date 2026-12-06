#!/usr/bin/env python3
"""Read-only capability probe for pyporscheconnectapi.

Uses an already-created session file (token) — performs NO login and
asks for NO password. Run AFTER logging in once with porschecli, which
writes the session file.

Usage (inside the Docker container):
    python /workspace/probe_capabilities.py /workspace/porsche.session
"""
import asyncio
import json
import sys

from pyporscheconnectapi.account import PorscheConnectAccount
from pyporscheconnectapi.connection import Connection


async def main(session_file: str) -> None:
    with open(session_file, encoding="utf-8") as f:
        token = json.load(f)

    conn = Connection(token=token)
    account = PorscheConnectAccount(connection=conn)

    vehicles = await account.get_vehicles()
    out = []
    for v in vehicles:
        try:
            await v.get_capabilities()
        except Exception as e:  # noqa: BLE001
            caps = {"error": repr(e)}
        else:
            caps = v.capabilities
        out.append(
            {
                "vin": v.vin,
                "modelName": v.data.get("modelName"),
                "year": v.data.get("modelType", {}).get("year"),
                "capabilities": caps,
            }
        )

    print(json.dumps(out, indent=2, ensure_ascii=False, default=str))
    await conn.close()


if __name__ == "__main__":
    session = sys.argv[1] if len(sys.argv) > 1 else "/workspace/porsche.session"
    asyncio.run(main(session))
