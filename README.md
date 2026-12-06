# python-docker-dev

Python の開発環境を Docker コンテナで再現するための最小構成。

## 必要なもの
- Docker / Docker Compose が使えるPC

## 使い方
```bash
docker compose up -d --build   # ビルドして起動
docker compose exec dev bash   # コンテナ内でシェル
docker compose exec dev python src/hello.py
docker compose down            # 停止・削除
```

カレントディレクトリが `/workspace` にマウントされるので、ホスト側で編集した
ファイルはそのままコンテナから見えます。パッケージを足すときは
`requirements.txt` に追記して `docker compose up -d --build`。

## 社内プロキシ環境
CA証明書が必要な場合は `certs/` に `*.crt` を置いてから build してください
（自動で信頼ストアに取り込まれます）。

## Anthropic クラウドサンドボックス専用
`compose.cloud.yaml` を重ねて使います（詳細はファイル内コメント参照）。
通常のPCでは使いません。
