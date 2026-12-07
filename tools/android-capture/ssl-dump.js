// Dump BoringSSL plaintext at the TLS boundary (before encrypt / after decrypt).
// Unlike the mitmproxy path, this needs no proxy and no pin bypass: we read the
// bytes inside the app, so certificate pinning, mTLS and HTTP keep-alive
// connection pooling are all irrelevant. Loaded by ssl-driver.py.
//
// Why this exists: the mitmproxy capture (capture.sh) only sees NEW connections
// made through the proxy after frida attaches. A request reusing a direct
// connection established at app startup (e.g. the keep-alive to
// api.ppa.porsche.com) never reaches the proxy and shows no decrypted flow.
// Hooking SSL_write/SSL_read catches it regardless. See docs/FINDINGS.md §13.4.
(function () {
  function hook(name, isWrite) {
    var p = Module.findExportByName("libssl.so", name);
    if (!p) { console.log("[!] no export " + name); return; }
    Interceptor.attach(p, {
      onEnter: function (a) {
        this.buf = a[1];
        this.num = a[2].toInt32();
      },
      onLeave: function (ret) {
        var n = isWrite ? this.num : ret.toInt32();
        if (!n || n <= 0) return;
        // size filters: requests of interest are a few hundred bytes+; cap dumps
        if (isWrite && n < 120) return;
        if (!isWrite && (n < 48 || n > 8192)) return;
        var len = n < 16384 ? n : 16384;
        try {
          var data = Memory.readByteArray(this.buf, len);
          send({ dir: isWrite ? "W" : "R", n: n, ssl: this.buf.toString() }, data);
        } catch (e) {}
      }
    });
    console.log("[+] hooked " + name);
  }
  hook("SSL_write", true);
  hook("SSL_read", false);
})();
