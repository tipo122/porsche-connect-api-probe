# Android app traffic capture environment

**English** | [日本語](README.ja.md)

A reproducible setup that runs the My Porsche app (`com.porsche.one`) on an Android emulator and decrypts and captures its HTTPS
traffic. Used for the captures in `docs/FINDINGS.md` §13. There are two capture methods:

- **mitmproxy method** (`capture.sh`): disables TLS pinning and decrypts through a proxy. Easy, but it
  **cannot capture requests that reuse keep-alive connections opened at app start** (§13.4).
- **SSL plaintext hook method** (`capture-ssl.sh`, recommended): hooks `SSL_write`/`SSL_read` in `libssl.so` with frida and reads the
  plaintext inside the app. No proxy needed, unaffected by pinning, mTLS or connection pooling, so it misses nothing of the above.
  For strongly pinned hosts like `api.ppa.porsche.com` this is the reliable one.

> **What it is for**: observing, in plaintext, which endpoints the app actually talks to for "Send to vehicle" and route planning.
> Assumes macOS (Apple Silicon) + Homebrew.

## How it works (why this setup)

- **frida is pinned to 16.x.** frida 17 no longer bundles the Java bridge, so okhttp unpinning (a Java hook) does not work.
- **Attach, don't spawn.** This app exits immediately under frida spawn. Attach afterwards to the running, logged-in process
  (which also keeps the login UI state).
- **Leave out the fallback auto-patcher.** `android-certificate-unpinning-fallback.js` corrupts the ART heap and triggers a GC abort
  (SIGABRT), so it is not used.
- **Don't touch APEX / SELinux.** Modifying the conscrypt APEX cacerts breaks `selinux_android_setcontext` and the app no longer starts.
  The CA is not put in the system store; frida injects it at runtime instead.
- **Proxy OFF while logging in.** Login happens in a Chrome custom tab, which does not trust the mitm CA, so HSTS rejects it.
  Log in with the proxy OFF (real certificates), then turn the proxy ON and capture only the main process with frida.

## Prerequisites

- macOS / Apple Silicon, [Homebrew](https://brew.sh)
- The split APKs of `com.porsche.one` (`base.apk` + `split_config.*.apk`). Point `APK_DIR` in `env.sh` at that directory
  (otherwise install manually).

The unpinning scripts ([HTTP Toolkit frida-interception-and-unpinning](https://github.com/httptoolkit/frida-interception-and-unpinning),
**AGPL-3.0**) are **not bundled in this repository**; `setup.sh` fetches them into `.work/`.

## Usage

```bash
cd tools/android-capture
./setup.sh      # first time only: prepares the SDK, AVD, frida-server, venv, CA and scripts
./up.sh         # starts the emulator + frida-server + mitmdump (proxy OFF)
```

1. Open the app in the emulator and **log in** (enter your ID, password and CAPTCHA yourself).
2. Once you are back on the main screen after logging in:

```bash
./capture.sh    # proxy ON + attach frida unpinning to the running process (Ctrl-C to stop)
```

3. Perform the operation you want to observe in the app ("Send to vehicle", etc.).
4. Check what was captured in another terminal:

```bash
./analyze.sh            # all flows (VIN masked)
./analyze.sh porsche    # only *.porsche.*
./analyze.sh ppa        # only api.ppa.porsche.com (route / command API)
# connection attempts that could not be decrypted (pinned): grep 'handshake failed' .work/mitm.log
```

5. When done:

```bash
./down.sh       # stops all processes, shuts down the emulator, clears the proxy (.work/flows.mitm is kept)
```

### SSL plaintext hook method (recommended; used for the capture in §13.4)

Hosts that mitmproxy misses because of pinning or reused connections (such as `api.ppa.porsche.com`) are captured reliably here,
by reading the plaintext at the TLS boundary. After `up.sh`, while logged in:

```bash
./capture-ssl.sh        # proxy OFF + SSL_write/SSL_read hooks on the running process (Ctrl-C to stop)
```

Perform the operation ("Send to vehicle", etc.) and check the capture in another terminal:

```bash
./analyze-ssl.sh            # porsche request lines + command keys (VIN masked)
./analyze-ssl.sh all        # all HTTP request lines
```

Example (one "Send to vehicle" of a multi-stop route):

```
POST /app/connect/v1/vehicles/{VIN}/commands HTTP/1.1  Host:api.ppa.porsche.com  Content-Length:690
POST /app/connect/v1/vehicles/{VIN}/commands HTTP/1.1  Host:api.ppa.porsche.com  Content-Length:6256
key=ROUTE_CALCULATE
key=GUIDANCE_START  result=PERFORMED
```

## Checking the capture is complete (the mitmproxy pitfall)

mitmproxy **only sees new connections opened through the proxy after frida attaches**. Requests that reuse a direct keep-alive
connection opened at app start bypass the proxy entirely, and not even a `server connect` appears in `.work/mitm.log`.
In §13.4 this blind spot first led to the wrong conclusion that "Send makes no cloud traffic" (the pcap did show sends to that host).

So **never conclude "nothing in `./analyze.sh ppa` = no cloud traffic"**. For hosts that use keep-alive like api.ppa,
**re-check with the SSL plaintext hook method (`capture-ssl.sh`)**. If `./analyze-ssl.sh` shows `POST …/commands` and `key=…`,
the capture worked.

## Cautions

- `.work/flows.mitm` and `.work/ssl-plaintext.bin` contain VINs, personal data, tokens and GPS coordinates **in plaintext**.
  Never commit or share them (`.work/` is in `.gitignore`). `analyze.sh` / `analyze-ssl.sh` mask VINs in their output, but never
  let the full dumps leave your machine.
- QUIC/UDP (443) is not captured by mitm (the SSL hook method can read QUIC too if it goes through libssl).
- These steps are for a single app version and a single environment. App updates may change UI coordinates and flows.
