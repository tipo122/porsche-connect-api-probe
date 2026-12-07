#!/usr/bin/env bash
# Shared environment for the Android capture toolkit. Sourced by the other scripts.
# Override any value by exporting it before running a script.

set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export HERE
export WORK="${WORK:-$HERE/.work}"

# Toolchain locations (Homebrew defaults; override if yours differ)
export ANDROID_SDK_ROOT="${ANDROID_SDK_ROOT:-/opt/homebrew/share/android-commandlinetools}"
export ANDROID_HOME="$ANDROID_SDK_ROOT"
export ADB="$ANDROID_SDK_ROOT/platform-tools/adb"
export EMULATOR="$ANDROID_SDK_ROOT/emulator/emulator"
export SDKMANAGER="${SDKMANAGER:-$(command -v sdkmanager || echo "$ANDROID_SDK_ROOT/cmdline-tools/latest/bin/sdkmanager")}"
export AVDMANAGER="${AVDMANAGER:-$(command -v avdmanager || echo "$ANDROID_SDK_ROOT/cmdline-tools/latest/bin/avdmanager")}"
export MITM="${MITM:-/opt/homebrew/bin/mitmdump}"

# Target app / device
export AVD_NAME="${AVD_NAME:-porsche}"
export SYSIMG="${SYSIMG:-system-images;android-34;google_apis;arm64-v8a}"
export APP_ID="${APP_ID:-com.porsche.one}"
export APP_ACTIVITY="${APP_ACTIVITY:-com.porsche.one/de.porsche.product.MainActivity}"

# Where split APKs live for a first-time install (base.apk + split_config.*.apk).
# Point this at your own extracted APK directory. Leave empty to skip auto-install.
export APK_DIR="${APK_DIR:-$HOME/apk/porsche-one-21.26.48/extracted}"

# Capture plumbing
export PROXY_HOST="${PROXY_HOST:-10.0.2.2}"   # host loopback as seen from the emulator
export PROXY_PORT="${PROXY_PORT:-8080}"
export FRIDA_VERSION="${FRIDA_VERSION:-16.7.19}"  # 16.x bundles the Java bridge the scripts need
export FLOWS="$WORK/flows.mitm"
export SSL_DUMP="${SSL_DUMP:-$WORK/ssl-plaintext.bin}"   # SSL_write/SSL_read plaintext dump (capture-ssl.sh)

# Pinned frida interception/unpinning scripts (AGPL; downloaded by setup.sh, never vendored).
export HTK_REF="${HTK_REF:-main}"
export HTK_RAW="https://raw.githubusercontent.com/httptoolkit/frida-interception-and-unpinning/${HTK_REF}"

log() { printf '\033[1;34m[capture]\033[0m %s\n' "$*"; }
die() { printf '\033[1;31m[capture] ERROR:\033[0m %s\n' "$*" >&2; exit 1; }
