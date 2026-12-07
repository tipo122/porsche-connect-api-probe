# Android アプリ通信キャプチャ環境

My Porsche アプリ（`com.porsche.one`）を Android エミュレータで動かし、TLS ピンニングを
無効化して HTTPS を復号・採取するための再現環境。`docs/FINDINGS.md` §13.1b の採取に使用。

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

## キャプチャ健全性の確認

「Send で何も飛ばない」が本物か（ただ取れていないだけでないか）は、`api.ppa.porsche.com`
が復号できているかで判定する。`./analyze.sh ppa` に 200 応答が出ていれば本丸APIは捕捉できている。
ピン済みホスト（`checks.ppa.porsche.com` / `identity.porsche.com` 等）でも、接続すれば
`.work/mitm.log` に `server connect` の痕跡が残る。Send 時にそのどちらも出なければ、本当に
クラウドへ通信していない。

## 注意

- `.work/flows.mitm` には VIN・個人データ・トークンが**平文**で含まれる。コミット・共有しない
  （`.gitignore` 済み）。`analyze.sh` の出力は VIN のみマスク。
- QUIC/UDP(443) は mitm で捕捉されない。アプリの観測通信は全て TCP だが、留意。
- 単一アプリバージョン・単一環境での手順。アプリ更新で UI 座標やフローは変わりうる。
