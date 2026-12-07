#!/usr/bin/env python3
"""Attach frida to the already-running (logged-in) app and load the pin-bypass
scripts. Attach (not spawn): the app exits immediately when frida spawns it, and
attaching to the live process also preserves the login UI state.

The fallback auto-patcher (android-certificate-unpinning-fallback.js) is
deliberately excluded: its bytecode patching corrupts the ART heap and triggers
a "GC tried to mark invalid reference" SIGABRT under this app.

Usage: driver_attach.py <scripts_dir>
Reads ADB, APP_ID, APP_ACTIVITY from the environment (see env.sh).
Run with the frida 16.x venv python (frida 17 dropped the bundled Java bridge).
"""
import os, sys, time, subprocess, pathlib, frida

scripts_dir = pathlib.Path(sys.argv[1])
ADB = os.environ.get("ADB", "adb")
APP_ID = os.environ.get("APP_ID", "com.porsche.one")
APP_ACTIVITY = os.environ.get("APP_ACTIVITY", "com.porsche.one/de.porsche.product.MainActivity")

ORDER = [
    "config.js", "native-connect-hook.js", "native-tls-hook.js",
    "android-disable-root-detection.js", "android-proxy-override.js",
    "android-system-certificate-injection.js", "android-certificate-unpinning.js",
]
src = "\n".join((scripts_dir / f).read_text() for f in ORDER)

def on_msg(m, _data):
    print("[ERROR]" if m.get("type") == "error" else "[MSG]",
          m.get("stack") or m.get("description") or m.get("payload"), flush=True)

dev = frida.get_usb_device(timeout=10)

# Ensure the app is running; attach as soon as its pid appears.
subprocess.run([ADB, "shell", "am", "start", "-n", APP_ACTIVITY],
               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
pid = None
for _ in range(30):
    out = subprocess.run([ADB, "shell", "pidof", APP_ID], capture_output=True, text=True).stdout.strip()
    if out:
        pid = int(out.split()[0]); break
    time.sleep(0.5)
if pid is None:
    raise SystemExit("app %s is not running" % APP_ID)
print("attaching to pid", pid, flush=True)

session = dev.attach(pid)
script = session.create_script(src)
script.on("message", on_msg)
script.load()
print("pin-bypass loaded; capture is live. Reproduce your action now.", flush=True)
while True:
    time.sleep(3600)
