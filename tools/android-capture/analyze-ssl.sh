#!/usr/bin/env bash
# Summarise the SSL plaintext dump: HTTP request lines (method + path + Host) and
# command keys/results, with VIN masked. Bodies may contain tokens/coordinates,
# so this prints only request lines and {key,status} markers, not full bodies.
#   ./analyze-ssl.sh              porsche requests + command keys (default)
#   ./analyze-ssl.sh all          every captured HTTP request line
#   ./analyze-ssl.sh <substr>     only lines containing <substr>
source "$(cd "$(dirname "$0")" && pwd)/env.sh"
[ -f "$SSL_DUMP" ] || die "no dump at $SSL_DUMP (run ./capture-ssl.sh first)"

filter="${1:-porsche}"
python3 -I - "$SSL_DUMP" "$filter" <<'PY'
import sys, re
data = open(sys.argv[1], "rb").read()
filt = sys.argv[2]
txt = data.decode("latin1", "replace")
def mask(s): return re.sub(r"WP[A-Z0-9]{15,}", "{VIN}", s)
seen = set()
out = []
# HTTP request lines + their Host header
for m in re.finditer(r"(?m)^(GET|POST|PUT|PATCH|DELETE) (\S+) HTTP/1\.[01]", txt):
    line = mask(m.group(0))
    tail = txt[m.end():m.end()+3000]   # POST headers can be ~1.8KB (large JWT) before Host
    host = re.search(r"(?mi)^Host: (\S+)", tail)
    clen = re.search(r"(?mi)^Content-Length: (\d+)", tail)
    entry = "%s  Host:%s%s" % (line, host.group(1) if host else "?",
                               ("  Content-Length:%s" % clen.group(1)) if clen else "")
    out.append(("req", entry))
# command keys in request bodies and responses
for m in re.finditer(r'"key":"([A-Z_]+)"(?:,"status":\{"result":"([A-Z_]+)")?', txt):
    out.append(("key", 'key=%s%s' % (m.group(1), ("  result=%s" % m.group(2)) if m.group(2) else "")))
for kind, e in out:
    # command keys always print (no host/secret); request lines honour the filter
    if kind == "req" and filt != "all" and filt.lower() not in e.lower():
        continue
    if e not in seen:
        seen.add(e); print(e)
PY
