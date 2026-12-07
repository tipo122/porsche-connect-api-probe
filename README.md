# porsche-connect-api-probe

Porsche Connect API を解析し、**Claude との会話からルート/充電プランを作って自分の Porsche（Taycan）のナビに送る**ことを目指すプロジェクト。
最終形は Python 製の API を **Google Cloud Run 上で MCP サーバとして動かし**、Claude から車へルートを送れるようにする。

> 詳細は [`docs/`](docs/) を参照。開発を再開するとき・Claude が読み返すときは、まず
> [`docs/DESIGN.md`](docs/DESIGN.md)（目的・設計・次の一手）と [`docs/FINDINGS.md`](docs/FINDINGS.md)（API解析結果）を読む。

## アーキテクチャ（概要）

```mermaid
flowchart LR
    C["Claude（会話）"] -- "MCP (HTTP/SSE)" --> M["MCP サーバ<br/>(Cloud Run)"]
    M -- "POI検索 / chargepoint" --> P["Porsche API<br/>api.ppa.porsche.com/app"]
    M -- "ROUTE_CALCULATE /<br/>DESTINATIONS_EDIT" --> P
    P --> CAR["Taycan のナビ"]
```

詳細な構成図・送信シーケンスは [`docs/DESIGN.md`](docs/DESIGN.md) を参照。

> ### 注意: アプリの「車に送信」はクラウド非経由（実機確認）／多拠点のクラウド遠隔経路は未発見
> アプリの「車に送信」は、**単一目的地・多拠点（経由地つき順序ルート）とも Porsche クラウドを一切使わない**ことを、Android エミュレータ＋frida TLSピン無効化＋mitmproxy の実機トラフィック採取で確認した（[`docs/FINDINGS.md`](docs/FINDINGS.md) §13.1b）。本丸 API `api.ppa.porsche.com` は復号できており（＝クラウドを叩けば必ず見える）、送信時はどの Porsche ホストにも接続していない。ルートの経路計算自体は **Google ルーティング**（`geomobileservices-pa.googleapis.com`）。
> ただし**ローカル送信（CARIAD GenX：BLE/IAP2/WiFi）そのものは実車・BLE の無いエミュレータでは直接観測していない**。直接確認できたのは「クラウドに送っていない」事実。
>
> **確定しているのは**: クラウド遠隔で確実に投入できるのは**単一目的地**（`DESTINATIONS_EDIT` ＋ `CS_DESTINATION_SYNC`、アプリの Send とは別経路）まで。**多拠点順序ルートにはクラウド遠隔の等価経路が見つかっていない**。

## ゴールと現状

**ゴール**: 会話 → ルート/充電プラン作成 → Porsche ナビへ送信（MCP on Cloud Run）。

**済**
- Docker ベースの再現可能な Python 環境（本リポジトリ）。
- APK (`com.porsche.one` v21.26.48) の逆コンパイル解析 → `ROUTE_CALCULATE` の payload・送信エンドポイント・コマンド/計測値一覧・解決用API を特定（[`docs/FINDINGS.md`](docs/FINDINGS.md)）。
- `pyporscheconnectapi` でログイン → ライブで車両 capability を確認（Taycan で `ROUTE_CALCULATE` / `DESTINATIONS_EDIT` 有効）。
- 検証スクリプト `probe_capabilities.py` / `send_route.py`（既定 dry-run）/ `porsche_api.py`（ライブ・ヘルパ）。
- **ライブで確認**: 充電POI検索 `POST …/pois/search`（perimeter）、保存目的地 `GET …?mf=DESTINATIONS`（`Home` から自宅解決）、`ROUTE_CALCULATE`（**計算のみ**で充電プランを返す）。
- **オーケストレーション実験**（会話→API解決→プラン取得→独立検証）を実施。Claude の独立物理モデルが Porsche の消費と −4% で一致（[`docs/ORCHESTRATION.md`](docs/ORCHESTRATION.md)）。
- **走行ペース感度**（+15mph で消費+16%）と、**出発SoC≤80%制約のテーパ考慮・充電ストップ最適化**（CCSライブ検索で停車再配置）を実装・検証（[`docs/ORCHESTRATION.md`](docs/ORCHESTRATION.md) §6）。

- **送信経路の切り分け**（[`docs/FINDINGS.md`](docs/FINDINGS.md) §12–§13）: `DESTINATIONS_EDIT`（単一目的地）はライブ送信・削除まで検証済。**実機トラフィック採取（§13.1b）で、アプリの「車に送信」は単一・多拠点ともクラウド非経由と確認**（プランニングは Google ルーティング）。多拠点のクラウド遠隔等価経路は未発見。`GUIDANCE_START` の対応可否は別途要検証。

**次**: 単一目的地の遠隔投入（`DESTINATIONS_EDIT` ＋ `CS_DESTINATION_SYNC`）を前提に、`ROUTE_CALCULATE` 計算と組み合わせた MCP サーバ雛形 → Cloud Run デプロイ。詳細は [`docs/DESIGN.md`](docs/DESIGN.md)。

## 要点（API）

- コマンド送信: `POST https://api.ppa.porsche.com/app/connect/v1/vehicles/{VIN}/commands`、ボディ `{ "key": "<CommandType>", "payload": {...} }`。
- ルート計算: `ROUTE_CALCULATE`（座標＋min SoC。充電はサーバ自動計画、特定充電器はID明示も可）。
- ナビに名前付き目的地を送る: `DESTINATIONS_EDIT`（`destinationEntry` に名前・住所・座標）。
- 解決(ジオコーディング/充電器検索)は Porsche の POI検索・chargepoint API を使う（返るIDが payload と噛み合う）。
- ライブラリ: [`pyporscheconnectapi`](https://github.com/cjne/pyporscheconnectapi)（新API対応）。認証は `identity.porsche.com`、CAPTCHA あり。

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

ルート送信テスト（既定は dry-run。実送信は `--send`）:
```bash
docker compose exec -T dev python /workspace/send_route.py --vin <VIN> --dest <lat,lng>        # dry-run
docker compose exec -T dev python /workspace/send_route.py --vin <VIN> --dest <lat,lng> --send  # 実送信
```

> ⚠️ `--send` は実車への外向き操作。送信前に内容（JSON）を確認すること。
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
- `probe_capabilities.py` / `send_route.py` … API 検証スクリプト。
- `docs/` … 設計・解析ドキュメント:
  - [`DESIGN.md`](docs/DESIGN.md) … 目的・アーキテクチャ・意思決定・次の一手。
  - [`FINDINGS.md`](docs/FINDINGS.md) … API リバースエンジニアリング結果。
  - [`API_SURFACE.md`](docs/API_SURFACE.md) … エンドポイント/コマンド/計測値の一覧。
  - [`ROUTE_CALCULATE.md`](docs/ROUTE_CALCULATE.md) … ROUTE_CALCULATE payload 詳細。
  - [`ORCHESTRATION.md`](docs/ORCHESTRATION.md) … 会話→API解決→プラン取得→独立物理検証の実験ログ。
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
