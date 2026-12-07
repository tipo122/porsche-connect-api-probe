#!/usr/bin/env bash
# One-time setup for the Android capture environment.
# Idempotent: safe to re-run. See README.md.
source "$(cd "$(dirname "$0")" && pwd)/env.sh"

mkdir -p "$WORK" "$WORK/frida-scripts"

# 1) Host tools (Homebrew) -------------------------------------------------
if ! command -v brew >/dev/null 2>&1; then die "Homebrew required (https://brew.sh)"; fi
[ -x "$SDKMANAGER" ] || { log "installing android-commandlinetools"; brew install --cask android-commandlinetools; }
command -v "$MITM" >/dev/null 2>&1 || [ -x "$MITM" ] || { log "installing mitmproxy"; brew install mitmproxy; }

# 2) SDK packages + system image ------------------------------------------
log "installing SDK packages (platform-tools, emulator, android-34, arm64 image)"
yes | "$SDKMANAGER" --licenses >/dev/null 2>&1 || true
"$SDKMANAGER" --install "platform-tools" "emulator" "platforms;android-34" "$SYSIMG" >/dev/null

# 3) AVD -------------------------------------------------------------------
if "$AVDMANAGER" list avd 2>/dev/null | grep -q "Name: $AVD_NAME"; then
  log "AVD '$AVD_NAME' already exists"
else
  log "creating AVD '$AVD_NAME'"
  echo no | "$AVDMANAGER" create avd -n "$AVD_NAME" -k "$SYSIMG" -d pixel_6 >/dev/null
fi

# 4) Python venv with frida 16.x (Java bridge) -----------------------------
if [ ! -x "$WORK/venv/bin/python" ]; then
  log "creating python venv"
  python3 -m venv "$WORK/venv"
fi
"$WORK/venv/bin/pip" install --quiet --upgrade pip >/dev/null 2>&1 || true
log "installing frida==$FRIDA_VERSION in venv"
"$WORK/venv/bin/pip" install --quiet "frida==$FRIDA_VERSION"

# 5) frida-server binary (matching version, android-arm64) -----------------
if [ ! -f "$WORK/frida-server" ]; then
  log "downloading frida-server $FRIDA_VERSION (android-arm64)"
  url="https://github.com/frida/frida/releases/download/${FRIDA_VERSION}/frida-server-${FRIDA_VERSION}-android-arm64.xz"
  curl -fsSL "$url" -o "$WORK/frida-server.xz"
  xz -d -f "$WORK/frida-server.xz"
  chmod +x "$WORK/frida-server"
fi

# 6) mitmproxy CA (generated on first run) ---------------------------------
CA="$HOME/.mitmproxy/mitmproxy-ca-cert.pem"
if [ ! -f "$CA" ]; then
  log "generating mitmproxy CA"
  "$MITM" -q >/dev/null 2>&1 &
  mp=$!; sleep 6; kill "$mp" 2>/dev/null || true
fi
[ -f "$CA" ] || die "mitmproxy CA not found at $CA"

# 7) frida interception/unpinning scripts (AGPL; downloaded, not vendored) --
log "downloading HTTP Toolkit frida scripts ($HTK_REF)"
# Upstream repo paths. The android-* scripts live under android/; the native-*
# hooks and config.js are at the repo root. We save each by basename so
# driver_attach.py can load them from a flat frida-scripts/ dir.
scripts=(
  native-connect-hook.js
  native-tls-hook.js
  android/android-disable-root-detection.js
  android/android-proxy-override.js
  android/android-system-certificate-injection.js
  android/android-certificate-unpinning.js
)
for s in "${scripts[@]}"; do
  curl -fsSL "$HTK_RAW/$s" -o "$WORK/frida-scripts/$(basename "$s")" \
    || die "download failed: $s (upstream layout may have changed; check $HTK_RAW/$s)"
done
# config.js template (repo root), with our CA + proxy injected below
curl -fsSL "$HTK_RAW/config.js" -o "$WORK/frida-scripts/config.js.tmpl" \
  || die "download failed: config.js"
python3 -I - "$CA" "$WORK/frida-scripts/config.js.tmpl" "$WORK/frida-scripts/config.js" \
  "$PROXY_HOST" "$PROXY_PORT" <<'PY'
import sys, re
ca, tmpl_path, out_path, phost, pport = sys.argv[1:6]
pem = re.search(r'-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----',
                open(ca).read(), re.S).group(0).strip()
tpl = open(tmpl_path).read()
tpl = re.sub(r'const CERT_PEM = `.*?`;', 'const CERT_PEM = `' + pem + '`;', tpl, count=1, flags=re.S)
tpl = re.sub(r"const PROXY_HOST = '.*?';", "const PROXY_HOST = '%s';" % phost, tpl, count=1)
tpl = re.sub(r'const PROXY_PORT = \d+;', 'const PROXY_PORT = %s;' % pport, tpl, count=1)
open(out_path, 'w').write(tpl)
print("config.js generated with CA + proxy %s:%s" % (phost, pport))
PY

log "setup complete. Next: ./up.sh"
