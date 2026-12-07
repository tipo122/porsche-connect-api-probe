#!/usr/bin/env python3
"""Attach frida to the running (logged-in) app and dump SSL_write/SSL_read
plaintext to a file. No proxy, no pin bypass: we read inside the app's TLS lib,
so pinning/mTLS/connection-pool reuse don't matter. See docs/FINDINGS.md §13.4.

Usage: ssl-driver.py <out_file> <ssl-dump.js>
Reads ADB and APP_ID from the environment (see env.sh).
Run with the frida 16.x venv python (frida 17 dropped the bundled Java bridge).
"""
import os, sys, time, subprocess, frida

OUT = sys.argv[1]
SCRIPT = sys.argv[2]
ADB = os.environ.get("ADB", "adb")
APP_ID = os.environ.get("APP_ID", "com.porsche.one")

out = open(OUT, "wb")
dev = frida.get_usb_device(timeout=10)

pidout = subprocess.run([ADB, "shell", "pidof", APP_ID], capture_output=True, text=True).stdout.split()
if not pidout:
    raise SystemExit("app %s is not running (launch it first)" % APP_ID)
pid = int(pidout[0])
print("attaching to pid", pid, flush=True)

def on_msg(m, data):
    if m.get("type") == "send":
        p = m["payload"]
        out.write(("\n===%s n=%d ssl=%s len=%d===\n" % (
            p["dir"], p["n"], p["ssl"], len(data) if data else 0)).encode())
        if data:
            out.write(data)
        out.flush()
    else:
        print("[frida]", m.get("stack") or m.get("description") or m, flush=True)

# frida-server right after start can need a couple of retries.
session = None
for i in range(5):
    try:
        session = dev.attach(pid); break
    except frida.TimedOutError as e:
        print("attach retry %d: %s" % (i + 1, e), flush=True); time.sleep(2)
if session is None:
    raise SystemExit("could not attach to pid %d" % pid)

script = session.create_script(open(SCRIPT).read())
script.on("message", on_msg)
script.load()
print("loaded; SSL plaintext capture is live. Reproduce your action now.", flush=True)
while True:
    time.sleep(3600)
