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

> ### 多拠点ルート送信の検証状況
> Android 版 My Porsche v21.26.48 の Porsche Charging Planner で「車に送信」を押すと、**Porsche クラウド（`api.ppa.porsche.com`）へ `POST …/vehicles/{VIN}/commands` が送られる**。エミュレータ上で `libssl.so` の TLS を frida でフックして平文を採取し、本文が `ROUTE_CALCULATE` に続く **`GUIDANCE_START` ＋順序付き `guidanceDestinations[]`**（応答 `result:"PERFORMED"`）であることを確認した。この復号 `SSL_write`（8,076B）は別途の pcap が記録した 8,098B の送信と一致する（[解析と実測](docs/FINDINGS.md#13-多拠点ルートの車に送信apk解析と通信観測)）。
>
> 同じ経由地が同じ順序で実車の PCM に届いたか、および API クライアントからの直接送信（§12.1 は 424）は未確認。

## ゴールと現状

**ゴール**: 会話 → ルート/充電プラン作成 → Porsche ナビへ送信（MCP on Cloud Run）。

**済**
- Docker ベースの再現可能な Python 環境（本リポジトリ）。
- APK (`com.porsche.one` v21.26.48) の逆コンパイル解析 → `ROUTE_CALCULATE` の payload・送信エンドポイント・コマンド/計測値一覧・解決用API を特定（[`docs/FINDINGS.md`](docs/FINDINGS.md)）。
- `pyporscheconnectapi` でログイン → ライブで車両 capability を確認（Taycan で `ROUTE_CALCULATE` / `DESTINATIONS_EDIT` 有効）。
- 検証スクリプト `probe_capabilities.py` / `send_route.py`（`ROUTE_CALCULATE`、既定 dry-run）/ `send_guidance.py`（`GUIDANCE_START`＝車への送信、既定 dry-run）/ `porsche_api.py`（ライブ・ヘルパ）。
- **ライブで確認**: 充電POI検索 `POST …/pois/search`（perimeter）、保存目的地 `GET …?mf=DESTINATIONS`（`Home` から自宅解決）、`ROUTE_CALCULATE`（**計算のみ**で充電プランを返す）。
- **オーケストレーション実験**（会話→API解決→プラン取得→独立検証）を実施。Claude の独立物理モデルが Porsche の消費と −4% で一致（[`docs/ORCHESTRATION.md`](docs/ORCHESTRATION.md)）。
- **走行ペース感度**（+15mph で消費+16%）と、**出発SoC≤80%制約のテーパ考慮・充電ストップ最適化**（CCSライブ検索で停車再配置）を実装・検証（[`docs/ORCHESTRATION.md`](docs/ORCHESTRATION.md) §6）。

- **送信経路の切り分け**（[FINDINGS §12–13](docs/FINDINGS.md)）。`DESTINATIONS_EDIT` は単一の目的地メモリ項目の追加・削除を検証済み。多拠点ルートは純正アプリが `GUIDANCE_START`（`POST …/commands`）で Porsche クラウドへ送ることを**復号通信で確定**（§13.4）。残るは API クライアントからの直接送信（§12.1 は 424）と PCM への反映の検証。

**次**。PCM で経由地の順序を照合し、単一目的地の登録と `ROUTE_CALCULATE` の計算を足場に MCP サーバの実装を進める。詳細は [DESIGN](docs/DESIGN.md)。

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
