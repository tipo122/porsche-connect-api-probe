#!/usr/bin/env bash
# Turn the global proxy ON and attach the frida pin-bypass to the running
# (logged-in) app. Run this AFTER you have logged in (see up.sh).
source "$(cd "$(dirname "$0")" && pwd)/env.sh"

[ -x "$WORK/venv/bin/python" ] || die "run ./setup.sh first"
"$ADB" get-state >/dev/null 2>&1 || die "no device; run ./up.sh first"

# Proxy ON (Chrome login is done; from here the app routes through mitm).
"$ADB" shell settings put global http_proxy "$PROXY_HOST:$PROXY_PORT" >/dev/null
log "global proxy = $PROXY_HOST:$PROXY_PORT"

# Attach frida (stays in foreground; Ctrl-C to detach).
log "attaching frida pin-bypass (Ctrl-C to stop)"
exec "$WORK/venv/bin/python" "$HERE/driver_attach.py" "$WORK/frida-scripts"
