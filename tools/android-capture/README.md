# Android アプリ通信キャプチャ環境

My Porsche アプリ（`com.porsche.one`）を Android エミュレータで動かし、HTTPS を復号・採取
するための再現環境。`docs/FINDINGS.md` §13 の採取に使用。採取方式は2通り：

- **mitmproxy 方式**（`capture.sh`）: TLS ピン無効化＋プロキシで復号。手軽だが、
  **起動時に確立済みの keep-alive 接続を再利用するリクエストは捕捉できない**（§13.4）。
- **SSL 平文フック方式**（`capture-ssl.sh`、推奨）: `libssl.so` の `SSL_write`/`SSL_read`
  を frida でフックしてアプリ内の平文を読む。プロキシ不要・ピン止め/mTLS/接続プール無関係で、
  上記の取り逃しが無い。`api.ppa.porsche.com` のようにピンが強いホストはこちらが確実。

> **何に使うか**: アプリの「車に送信」やプランニングが実際にどのエンドポイントへ通信するかを
> 平文で観測する。macOS (Apple Silicon) + Homebrew 前提。

## 仕組み（なぜこの構成か）

- **frida は 16.x 固定**。frida 17 は Java ブリッジを同梱しなくなり、okhttp のピン無効化
  （Java フック）が動かない。
- **spawn ではなく attach**。このアプリは frida spawn で即終了する。ログイン済みの稼働
  プロセスに後付けアタッチする（ログインUI状態も保てる）。
- **フォールバック自動パッチャは外す**。`android-certificate-unpinning-fallback.js` は
  ART ヒープを壊して GC Abort（SIGABRT）を起こすため、使わない。
- **APEX / SELinux には触らない**。conscrypt APEX の cacerts をいじると `selinux_android_setcontext`
  が壊れてアプリが起動しなくなる。CA はシステムストアに入れず、frida のランタイム注入で済ませる。
- **ログイン時はプロキシ OFF**。ログインは Chrome カスタムタブで行われ、mitm の CA を信頼しない
  ため HSTS で弾かれる。ログインはプロキシ OFF（本物の証明書）で通し、ログイン後に
  プロキシ ON ＋ frida で本体プロセスだけを捕捉する。

## 前提

- macOS / Apple Silicon、[Homebrew](https://brew.sh)
- `com.porsche.one` の split APK 群（`base.apk` + `split_config.*.apk`）。`env.sh` の
  `APK_DIR` をそのディレクトリに向ける（無ければ手動インストール）。

ピン無効化スクリプト（[HTTP Toolkit frida-interception-and-unpinning](https://github.com/httptoolkit/frida-interception-and-unpinning)、
**AGPL-3.0**）は **リポジトリに同梱せず** `setup.sh` が `.work/` に取得する。

## 使い方

```bash
cd tools/android-capture
./setup.sh      # 初回のみ: SDK/AVD/frida-server/venv/CA/スクリプト一式を用意
./up.sh         # エミュレータ + frida-server + mitmdump 起動（プロキシ OFF）
```

1. エミュレータでアプリを開き **ログイン**（ID・パスワード・CAPTCHA は自分で入力）。
2. ログインしてメイン画面に戻ったら：

```bash
./capture.sh    # プロキシ ON ＋ frida ピン無効化を稼働プロセスへアタッチ（Ctrl-C で停止）
```

3. 観測したい操作（「車に送信」など）をアプリで実行。
4. 別ターミナルで採取内容を確認：

```bash
./analyze.sh            # 全フロー（VIN マスク）
./analyze.sh porsche    # *.porsche.* のみ
./analyze.sh ppa        # api.ppa.porsche.com（ルート/コマンドAPI）のみ
# 復号できなかった（ピン済み）接続試行: grep 'handshake failed' .work/mitm.log
```

5. 終了：

```bash
./down.sh       # 全プロセス停止・エミュレータ終了・プロキシ解除（.work/flows.mitm は保持）
```

### SSL 平文フック方式（推奨・§13.4 の採取に使用）

mitmproxy がピン止めや既存接続の再利用で取り逃すホスト（`api.ppa.porsche.com` など）は、
TLS 境界の平文を直接読むこちらで確実に採れる。`up.sh` 後、ログイン済みの状態で：

```bash
./capture-ssl.sh        # proxy OFF ＋ SSL_write/SSL_read フックを稼働プロセスへ（Ctrl-C で停止）
```

別ターミナルで操作（「車に送信」など）を実行し、採取内容を確認：

```bash
./analyze-ssl.sh            # porsche のリクエスト行＋コマンドキー（VIN マスク）
./analyze-ssl.sh all        # 全 HTTP リクエスト行
```

例（多拠点ルートの「車に送信」1 回）:

```
POST /app/connect/v1/vehicles/{VIN}/commands HTTP/1.1  Host:api.ppa.porsche.com  Content-Length:690
POST /app/connect/v1/vehicles/{VIN}/commands HTTP/1.1  Host:api.ppa.porsche.com  Content-Length:6256
key=ROUTE_CALCULATE
key=GUIDANCE_START  result=PERFORMED
```

## キャプチャ健全性の確認（mitmproxy 方式の落とし穴）

mitmproxy は **frida アタッチ後にプロキシ経由で張られた新規接続しか見えない**。アプリ起動時に
確立済みの直結 keep-alive 接続を再利用したリクエストはプロキシを素通りし、`.work/mitm.log` に
`server connect` すら残らない。実際、§13.4 ではこの盲点により「Send でクラウド通信ゼロ」と
誤判定していた（pcap には当該宛先への送信があった）。

したがって **「`./analyze.sh ppa` に何も出ない＝クラウド非通信」と結論しない**こと。api.ppa の
ような keep-alive を使うホストは **SSL 平文フック方式（`capture-ssl.sh`）で再確認**する。
`./analyze-ssl.sh` に `POST …/commands` と `key=…` が出れば捕捉できている。

## 注意

- `.work/flows.mitm` と `.work/ssl-plaintext.bin` には VIN・個人データ・トークン・GPS 座標が
  **平文**で含まれる。コミット・共有しない（`.work/` は `.gitignore` 済み）。`analyze.sh` /
  `analyze-ssl.sh` の出力は VIN をマスクするが、完全なダンプそのものは外に出さない。
- QUIC/UDP(443) は mitm で捕捉されない（SSL フック方式なら QUIC でも libssl 経由なら読める）。
- 単一アプリバージョン・単一環境での手順。アプリ更新で UI 座標やフローは変わりうる。
- 単一アプリバージョン・単一環境での手順。アプリ更新で UI 座標やフローは変わりうる。
