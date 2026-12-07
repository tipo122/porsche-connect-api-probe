#!/usr/bin/env bash
# Tear everything down: detach frida, stop mitmdump, kill device frida-server,
# shut down the emulator, clear the proxy. Capture file (.work/flows.mitm) is kept.
source "$(cd "$(dirname "$0")" && pwd)/env.sh"

pkill -f "driver_attach.py" 2>/dev/null || true
pkill -f "mitmdump .*-p $PROXY_PORT" 2>/dev/null || true

if "$ADB" get-state >/dev/null 2>&1; then
  "$ADB" shell settings delete global http_proxy >/dev/null 2>&1 || true
  "$ADB" shell "su 0 pkill -f frida-server" >/dev/null 2>&1 || true
  "$ADB" emu kill >/dev/null 2>&1 || true
fi

log "stopped. Capture kept at $FLOWS (delete .work/ to reclaim space)."
