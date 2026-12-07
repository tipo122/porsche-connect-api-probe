#!/usr/bin/env bash
# List captured flows (method, URL, status), VINs masked.
#   ./analyze.sh                 all flows
#   ./analyze.sh porsche         only *.porsche.* hosts
#   ./analyze.sh ppa             only api.ppa.porsche.com (route/command API)
# Handshake failures (pinned hosts the app TRIED but we could not decrypt) are in
#   .work/mitm.log  (grep for "handshake failed").
source "$(cd "$(dirname "$0")" && pwd)/env.sh"
[ -f "$FLOWS" ] || die "no capture at $FLOWS (run ./up.sh + ./capture.sh first)"

filter="${1:-}"
addon="$WORK/_list_addon.py"
cat > "$addon" <<'PY'
import re
from mitmproxy import http
def response(flow: http.HTTPFlow):
    r = flow.request
    url = re.sub(r'WP[A-Z0-9]{15,}', 'VIN', r.pretty_url)
    st = flow.response.status_code if flow.response else '-'
    print(f"{r.method} {url} -> {st}", flush=True)
PY

out=$("$MITM" -nr "$FLOWS" -s "$addon" -q 2>/dev/null | tr -d '\r')
case "$filter" in
  porsche) echo "$out" | grep -i "porsche" ;;
  ppa)     echo "$out" | grep -i "api.ppa.porsche.com" ;;
  "")      echo "$out" ;;
  *)       echo "$out" | grep -i "$filter" ;;
esac
