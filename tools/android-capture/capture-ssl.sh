#!/usr/bin/env bash
# Capture decrypted TLS plaintext by hooking BoringSSL (SSL_write/SSL_read) with
# frida. No proxy, no pin bypass: this sees requests on reused keep-alive
# connections that the mitmproxy path (capture.sh) misses. See FINDINGS §13.4.
# Run AFTER ./up.sh and after logging in. The output file holds real tokens / VIN
# / GPS in plaintext -> it lives in .work/ (gitignored); never commit it.
source "$(cd "$(dirname "$0")" && pwd)/env.sh"

[ -x "$WORK/venv/bin/python" ] || die "run ./setup.sh first"
"$ADB" get-state >/dev/null 2>&1 || die "no device; run ./up.sh first"

# Proxy OFF: the app talks directly to the real servers (pinning satisfied); we
# read the plaintext inside the app, so no proxy is needed or wanted here.
"$ADB" shell settings delete global http_proxy >/dev/null 2>&1 || true
log "global proxy OFF (SSL hook reads plaintext in-app; no MITM)"

# Make sure the app is in the foreground so its pid is stable.
"$ADB" shell am start -n "$APP_ACTIVITY" >/dev/null 2>&1 || true

: > "$SSL_DUMP"
log "dumping SSL_write/SSL_read plaintext -> $SSL_DUMP (Ctrl-C to stop)"
exec "$WORK/venv/bin/python" "$HERE/ssl-driver.py" "$SSL_DUMP" "$HERE/ssl-dump.js"
