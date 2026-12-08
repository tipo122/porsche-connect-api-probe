# porsche-connect-api-probe

[English](README.md) | **日本語**

Porsche Connect API を解析し、**Claude との会話からルート/充電プランを作って自分の Porsche（Taycan）のナビに送る**ためのプロジェクト。本リポは API の解析記録と検証スクリプト。完成した MCP サーバは別リポ [porsche-connect-mcp](https://github.com/tipo122/porsche-connect-mcp) にある。

> **状態（2026-12-08）: 目的は達成済み。** iPhone / CarPlay の Claude 音声モードから会話だけで、車の状態の読み取り → 充電込みのルート計画 → 口頭確認 → 実車 PCM ナビへの送信 → 実際のナビゲーションまで動いた。
>
> 初めて読む人は、まず [`docs/FINDINGS.ja.md`](docs/FINDINGS.ja.md) 冒頭の「まずここを読む」（確定事項と未確認事項の一覧）を見る。

## アーキテクチャ（概要）

```mermaid
flowchart LR
    C["Claude（会話・CarPlay 音声）"] -- "MCP (streamable HTTP)<br/>+ OAuth" --> M["MCP サーバ<br/>(Cloud Run)"]
    M -- "POI検索 / chargepoint" --> P["Porsche API<br/>api.ppa.porsche.com/app"]
    M -- "ROUTE_CALCULATE →<br/>GUIDANCE_START" --> P
    P --> CAR["Taycan のナビ"]
```

詳細な構成図・送信シーケンスは [`docs/DESIGN.ja.md`](docs/DESIGN.ja.md) を参照。

## 判明したこと（要約）

- **ルートを車に送る手順**: `ROUTE_CALCULATE` → `GUIDANCE_START` の 2 本を `POST https://api.ppa.porsche.com/app/connect/v1/vehicles/{VIN}/commands` に続けて送る（ボディ `{"key": "<コマンド>", "payload": {...}}`）。純正アプリの通信を復号して確認し、API クライアントからも実車への送信に成功した（[FINDINGS §13](docs/FINDINGS.ja.md)）。
- **`ROUTE_CALCULATE`** は計算だけで、ナビには出ない。出発時の SoC と最低 SoC の指定が必須（無いと 400 `45F01`）。
- **`GUIDANCE_START`** は、先に `ROUTE_CALCULATE` を送っていないか、最終目的地の住所トークンが空だと 424 になる。
- **地名の解決**: Porsche の API ではできない（アプリは Google Places を使う）。外部ジオコーダ（Nominatim）で座標と住所を得れば送れる。
- **充電スポット**: Porsche の POI 検索（`pois/search`）で取れる。`orderByDistance` を付けると 400 になる。
- **`DESTINATIONS_EDIT`** は保存済み目的地の編集で、ナビの案内は始めない。
- **認証**: `identity.porsche.com`（CAPTCHA あり）。ログインは手元で一度だけ行い、以後は refresh token を使う。refresh token は更新のたびに入れ替わるので、保存先へ書き戻す。
- **残る未確認**: 長距離ルートの充電ストップが PCM に経由地として表示されるか、など（一覧は [FINDINGS](docs/FINDINGS.ja.md) 冒頭）。

## これまでにやったこと

- APK（`com.porsche.one` v21.26.48）の逆コンパイル解析で、送信エンドポイント、`ROUTE_CALCULATE` の payload、コマンド/計測値の一覧、解決用 API を特定した（[FINDINGS](docs/FINDINGS.ja.md)）。
- `pyporscheconnectapi` でログインし、ライブで車両 capability、POI 検索、保存目的地、`ROUTE_CALCULATE` を確認した。
- エミュレータ上の純正アプリの TLS を frida でフックし、「車に送信」の中身が `ROUTE_CALCULATE` → `GUIDANCE_START` であることを確定した（[§13.4](docs/FINDINGS.ja.md)）。
- `send_guidance.py` から実車へ送信し、PCM への反映を確認した（[§13.5–13.6](docs/FINDINGS.ja.md)）。
- オーケストレーション実験（会話 → API 解決 → プラン取得 → 独立した物理モデルでの検証）。消費量は Porsche の計算と −4% で一致した（[ORCHESTRATION](docs/ORCHESTRATION.ja.md)）。
- MCP サーバを別リポで実装し、Cloud Run＋OAuth で claude.ai のカスタムコネクタとして運用。CarPlay 音声モードからの実使用まで確認した（[§14](docs/FINDINGS.ja.md)）。

## 開発環境（Docker）

Python 3.13 のコンテナを立て、リポジトリを `/workspace` にマウントする。環境（通常PC / クラウド）を自動判別。

```bash
make          # ヘルプ
make up       # ビルドして起動
make shell    # コンテナ内シェル
make run      # サンプル実行（src/hello.py）
make down     # 停止・削除
```

パッケージ追加は `requirements.txt` に書いて `make up`（または `docker compose up -d --build`）。
現在 `requirements.txt` に `pyporscheconnectapi` を含む。

### 検証スクリプトの使い方（コンテナ内 `/workspace`）

事前に一度ログインしてトークンを作る（password と CAPTCHA は手元で入力）:
```bash
make shell
# コンテナ内で:
porschecli -e <PorscheのEmail> -s /workspace/porsche.session -j list
#   CAPTCHA が出たら porsche_captcha.html をブラウザで開いて文字を入力
```

capability 確認（読み取り専用）:
```bash
docker compose exec -T dev python /workspace/probe_capabilities.py /workspace/porsche.session
```

ルート計算テスト（`ROUTE_CALCULATE`。既定は dry-run。実送信は `--send`）:
```bash
docker compose exec -T dev python /workspace/send_route.py --vin <VIN> --dest <lat,lng>        # dry-run
docker compose exec -T dev python /workspace/send_route.py --vin <VIN> --dest <lat,lng> --send  # 実送信
```

車への送信テスト（`GUIDANCE_START`。純正アプリの「車に送信」= §13.4 の実測構造を再現。既定 dry-run）:
```bash
# dry-run（単一／多拠点。最後が最終目的地）
docker compose exec -T dev python /workspace/send_guidance.py --vin <VIN> --dest "<lat,lng,name>"
docker compose exec -T dev python /workspace/send_guidance.py --vin <VIN> --dest "<lat,lng,A>" --dest "<lat,lng,B>"
# 実車のナビへ送信（要・内容確認）
docker compose exec -T dev python /workspace/send_guidance.py --vin <VIN> --dest "<lat,lng,name>" --send
```

> ⚠️ `--send` は実車への外向き操作（特に `GUIDANCE_START` は車のナビに書き込む）。送信前に内容（JSON）を確認すること。
> `porsche.session`（トークン）・`porsche_captcha.html`・`out/` は `.gitignore` 済み。VIN 等はコミットしない。

## 通常PCでの素の起動
```bash
git clone https://github.com/tipo122/porsche-connect-api-probe.git
cd porsche-connect-api-probe
docker compose up -d --build
docker compose exec dev bash
docker compose down
```
`git` や C拡張ビルドが要るときだけ `docker compose build --build-arg INSTALL_APT=true`。

## 社内プロキシ環境（TLS傍受あり）
CA証明書を `certs/` に置いてからビルドすれば HTTPS 傍受環境でも pip が通る。
```bash
cp /path/to/corporate-ca.crt certs/
docker compose up -d --build
```

## Anthropic クラウドサンドボックスでの再現
```bash
cp /root/.ccr/ca-bundle.crt certs/proxy-ca.crt
docker compose -f compose.yaml -f compose.cloud.yaml up -d --build
docker compose -f compose.yaml -f compose.cloud.yaml exec dev bash
```
（Dockerデーモンが止まっていれば先に `dockerd &`。）

## ファイル構成
- `Dockerfile` / `compose.yaml` / `compose.cloud.yaml` / `Makefile` … 開発環境。
- `requirements.txt` / `src/` … 依存とサンプル。
- `probe_capabilities.py` / `send_route.py` / `send_guidance.py` / `porsche_api.py` … API 検証スクリプト。
- `docs/` … 設計・解析ドキュメント（各ファイルに英語版 `*.md` がある）:
  - [`DESIGN.ja.md`](docs/DESIGN.ja.md) … 目的・アーキテクチャ・意思決定・次の一手。
  - [`FINDINGS.ja.md`](docs/FINDINGS.ja.md) … API リバースエンジニアリング結果。
  - [`API_SURFACE.ja.md`](docs/API_SURFACE.ja.md) … エンドポイント/コマンド/計測値の一覧。
  - [`ROUTE_CALCULATE.ja.md`](docs/ROUTE_CALCULATE.ja.md) … ROUTE_CALCULATE payload 詳細。
  - [`ORCHESTRATION.ja.md`](docs/ORCHESTRATION.ja.md) … 会話→API解決→プラン取得→独立物理検証の実験ログ。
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
