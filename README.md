# porsche-connect-api-probe

Python の開発環境を Docker コンテナで再現するための最小構成。
Docker さえ入っていれば、どのPC・どのクラウドでも同じ環境を立ち上げられる。

## かんたん起動（Makefile・両環境対応）
環境（通常PC / クラウド）を自動判別するので、どちらでも同じコマンドでよい。
```bash
make          # ヘルプ（ターゲット一覧）
make up       # ビルドして起動
make shell    # コンテナ内シェル
make run      # サンプル実行
make down     # 停止・削除
```
クラウドでは `make` が dockerd 起動と CA 配置も自動で行う。
`make build APT=true` で git/build-essential 入りビルド（※クラウドでは apt 遮断のため不可）。

## 通常のPCでの使い方
```bash
git clone https://github.com/tipo122/porsche-connect-api-probe.git
cd porsche-connect-api-probe
docker compose up -d --build
docker compose exec dev bash
docker compose exec dev python src/hello.py
docker compose down
```
カレントディレクトリが `/workspace` にマウントされ、ホスト側の編集が即コンテナに反映される。
パッケージ追加は `requirements.txt` に書いて `docker compose up -d --build`。

`git` や C拡張ビルド用の `build-essential` が要るときだけ:
```bash
docker compose build --build-arg INSTALL_APT=true
```

## 社内プロキシ環境（TLS傍受あり）
CA証明書を `certs/` に置いてからビルドすれば、HTTPS傍受環境でも pip が通る。
```bash
cp /path/to/corporate-ca.crt certs/
docker compose up -d --build
```

## Anthropic クラウドサンドボックスでの再現
```bash
git clone https://github.com/tipo122/porsche-connect-api-probe.git
cd porsche-connect-api-probe
cp /root/.ccr/ca-bundle.crt certs/proxy-ca.crt
docker compose -f compose.yaml -f compose.cloud.yaml up -d --build
docker compose -f compose.yaml -f compose.cloud.yaml exec dev bash
```
（Dockerデーモンが止まっていれば先に `dockerd &` で起動。再起動のたびに必要。）

## ファイル構成
- `Dockerfile` … Python 3.13-slim ベース。CAは certs/ から取り込み、apt は任意。
- `compose.yaml` … 汎用の起動設定。
- `compose.cloud.yaml` … クラウド専用オーバーライド（ホストネット+プロキシ）。
- `requirements.txt` / `src/` … 依存とコード。

## Porsche Connect API の検証ワークフロー
自分の車両・自分の Porsche ID アカウントでの個人的な相互運用性検証を目的とした作業用メモ。

### 役割分担
- **jadx（APKデコンパイル）= ホスト側で実行。** Java 製ツールなので `brew install jadx`（Mac）等で入れ、出力はテキストなのでコンテナからも読める。
- **pyporscheconnectapi（送信テスト）= コンテナ内で実行。** 再現性のため `requirements.txt` に含めてある。

### 秘密情報・解析対象の置き場（いずれも .gitignore 済み。絶対にコミットしない）
- `data/session.json` … Porsche ログイントークン。**表示・外部送信禁止、自分のマシン内でのみ扱う。**
- `apk/` … 解析対象の `*.apkm` / `*.apk`。
- `out/` … jadx のデコンパイル出力。

### 手順の概略
```bash
# 1) ホスト側で APK をデコンパイル（例）
jadx -d out/jadx apk/com.porsche.one_*.apkm

# 2) コンテナを起動して送信テスト
make up
make shell
# コンテナ内: data/session.json を使って pyporscheconnectapi で読み取り→（明示の許可後に）送信
```

> 注意: `_send_command` 系はアカウントに**書き込む**。送信は毎回ペイロードを確認し、本人の明示的な許可を得てから。破壊的・不可逆な操作は送らない。リバースエンジニアリングは Porsche の規約に抵触する可能性があり、対象は自分の車両・アカウントに限る。
