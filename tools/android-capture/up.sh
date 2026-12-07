#!/usr/bin/env bash
# Boot the emulator, start frida-server + mitmdump, install the app if needed.
# Leaves the global proxy OFF so the OAuth login (Chrome custom tab) works with
# real certificates. Run ./capture.sh AFTER you have logged in.
source "$(cd "$(dirname "$0")" && pwd)/env.sh"

[ -f "$WORK/frida-server" ] || die "run ./setup.sh first"
mkdir -p "$WORK"

# 1) Emulator (background) -------------------------------------------------
if "$ADB" devices | grep -q emulator; then
  log "emulator already running"
else
  log "starting emulator '$AVD_NAME' (-writable-system)"
  "$EMULATOR" -avd "$AVD_NAME" -writable-system -no-snapshot -no-boot-anim -gpu auto \
    >"$WORK/emu.log" 2>&1 &
fi
log "waiting for boot..."
"$ADB" wait-for-device
until [ "$("$ADB" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" = "1" ]; do sleep 2; done
"$ADB" root >/dev/null 2>&1 || true
"$ADB" wait-for-device

# 2) Install the app on first run (split APKs) -----------------------------
if ! "$ADB" shell pm list packages 2>/dev/null | tr -d '\r' | grep -q "$APP_ID"; then
  if [ -n "$APK_DIR" ] && ls "$APK_DIR"/*.apk >/dev/null 2>&1; then
    log "installing $APP_ID from $APK_DIR"
    "$ADB" install-multiple "$APK_DIR"/*.apk
  else
    log "WARNING: $APP_ID not installed and no APKs in APK_DIR ($APK_DIR). Install it manually."
  fi
fi

# 3) frida-server on device ------------------------------------------------
"$ADB" push "$WORK/frida-server" /data/local/tmp/frida-server >/dev/null
"$ADB" shell "su 0 sh -c 'chmod 755 /data/local/tmp/frida-server; pkill -f frida-server 2>/dev/null; (/data/local/tmp/frida-server -D >/dev/null 2>&1 &); sleep 1; echo started'" | tr -d '\r'

# 4) mitmdump (background) -------------------------------------------------
if pgrep -f "mitmdump .*-p $PROXY_PORT" >/dev/null 2>&1; then
  log "mitmdump already listening on :$PROXY_PORT"
else
  log "starting mitmdump on 0.0.0.0:$PROXY_PORT -> $FLOWS"
  "$MITM" --listen-host 0.0.0.0 -p "$PROXY_PORT" --set block_global=false \
    --set stream_large_bodies=1m -w "$FLOWS" >"$WORK/mitm.log" 2>&1 &
fi

# 5) Proxy OFF for login ---------------------------------------------------
"$ADB" shell settings delete global http_proxy >/dev/null 2>&1 || true

cat <<EOF

[capture] Ready.
  1. In the emulator, open $APP_ID and LOG IN (you enter credentials + CAPTCHA).
     The login opens in Chrome; the proxy is OFF so it uses real certs.
  2. Once logged in and on the main screen, run:  ./capture.sh
     (that turns the proxy ON and attaches frida pin-bypass to the running app)
  3. Reproduce the action, then inspect with:     ./analyze.sh
EOF
