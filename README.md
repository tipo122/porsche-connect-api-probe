# python-docker-dev

Python の開発環境を Docker コンテナで再現するための最小構成。
Docker さえ入っていれば、どのPC・どのクラウドでも同じ環境を立ち上げられる。

## 通常のPCでの使い方
```bash
git clone https://github.com/tipo122/python-docker-dev.git
cd python-docker-dev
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
git clone https://github.com/tipo122/python-docker-dev.git
cd python-docker-dev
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
