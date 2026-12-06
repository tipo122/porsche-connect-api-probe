# 設計メモ（目的・アーキテクチャ・意思決定・次の一手）

## 目的（最終ゴール）

Claude との会話中に **ルート作成・充電プランを作り、それを自分の Porsche（Taycan）のナビに送る**。
そのために Python の API を **Google Cloud 上でホストし、MCP サーバとして動かす**。Claude から
ルート/目的地を自分の車へ送れるようにする。

## 確定した方針（ユーザー選択）

- **ホスティング: Google Cloud Run**（常時起動の HTTP エンドポイントが必要なリモート MCP に最適。Secret Manager でトークン管理、scale-to-zero で低コスト）。
- **ルート計算: Porsche 純正 `ROUTE_CALCULATE`**（サーバ側で充電ストップ込みEVルートを計算。追加の外部ルーティングAPI不要）。
- **最初のマイルストーン: 実機で送信コマンドを検証**（どのコマンドでナビに反映されるかを1回テスト送信して特定）。

## アーキテクチャ

```mermaid
flowchart TB
    U["ユーザー"] --> C["Claude（会話）"]
    C -- "MCP (HTTP/SSE)" --> M

    subgraph CR["Cloud Run: Python MCP サーバ"]
        direction TB
        M["MCP ツール層"]
        M --> T1["search_destination(text)"]
        M --> T2["search_chargers(area/route)"]
        M --> T3["plan_route(start, dest, minSoC)"]
        M --> T4["send_to_car(mode)"]
        A["payload 組立（決定的）"]
        T3 --> A
        T4 --> A
        SEC[("Secret Manager<br/>refresh token")] --> M
    end

    T1 -- "POI検索" --> P
    T2 -- "chargepoint" --> P
    A -- "ROUTE_CALCULATE /<br/>DESTINATIONS_EDIT" --> P
    P["Porsche API<br/>api.ppa.porsche.com/app"] --> CAR["Taycan のナビ"]
```

> Claude は意図を渡して候補から選ぶだけ。解決（ジオコーディング/充電器ID）と payload 組立は MCP サーバが Porsche API 由来の値で決定的に行う。

### 役割分担（重要な原則）
- **Claude は「意図」を渡し、候補から選ぶだけ。** payload の ID・座標を**捏造しない**。
- **MCP サーバが「解決＋組立」を担う。** ジオコーディングも充電器IDも Porsche API から取得し、
  リバース済みの payload スキーマ（`docs/FINDINGS.md`）を型付き関数で決定的に組み立てる。
- 理由: Porsche 由来の ID（`vwPoiReference`/`chargingParkUuid`）が payload とそのまま噛み合う／認証が1本で済む／外部APIキー不要。

### 2つのモード
1. **座標＋SoC → 充電はサーバ自動**（素直・まず実装）: 目的地名→ジオコーディング→`ROUTE_CALCULATE`（min SoC 指定）。充電計画は Porsche 任せ。
2. **特定充電器を明示指定**: POI/充電器検索でID取得 → `chargingParkID`/`chargingParkId` に入れて `ROUTE_CALCULATE`。

### 送信フロー（例: ルート作成 → 車に送る）

```mermaid
sequenceDiagram
    actor User as ユーザー
    participant Claude
    participant MCP as MCP (Cloud Run)
    participant Porsche as Porsche API
    participant Car as Taycan

    User->>Claude: 「○○へ、到着時30%、急速充電優先」
    Claude->>MCP: search_destination("○○")
    MCP->>Porsche: POST /poi-search/.../pois/search
    Porsche-->>MCP: 候補 [name, lat/lng, vwPoiReference]
    MCP-->>Claude: 候補リスト
    Claude->>MCP: plan_route(start, dest, minSoC=30)
    MCP->>Porsche: POST /commands (ROUTE_CALCULATE)
    Porsche-->>MCP: routes + 充電ストップ(ID付き)
    MCP-->>Claude: ルート要約（充電/所要時間）
    Claude->>User: ルート提示して確認
    User->>Claude: 送信OK
    Claude->>MCP: send_to_car(dest/route)
    MCP->>Porsche: POST /commands (DESTINATIONS_EDIT / ROUTE_CALCULATE)
    Porsche->>Car: ナビに反映
    Porsche-->>MCP: ACCEPTED → status ポーリング完了
    MCP-->>Claude: 送信完了
```

### コマンド送信の内部（全コマンド共通）

```mermaid
sequenceDiagram
    participant MCP as MCP サーバ
    participant API as Porsche API

    MCP->>API: POST /app/connect/v1/vehicles/{VIN}/commands<br/>{ key, payload }
    API-->>MCP: { status: { id, result: ACCEPTED } }
    loop 完了まで
        MCP->>API: GET /commands/{id}
        API-->>MCP: status（IN_PROGRESS / SUCCESS / ERROR）
    end
```

### 認証（クラウド）
- ログイン（email+password＋CAPTCHA）は **一度だけユーザーが実行**（Claude は password/CAPTCHA を扱わない）。
- 得た **refresh token を Cloud の Secret Manager に保存** → サービスは以後それで自動更新。
- MCP エンドポイント自体にも認証を掛ける（公開しない）。

## 実装メモ

- ベースは `pyporscheconnectapi`（新API対応、コマンド送信実装あり）。
- **未実装を自前で足す**: `ROUTE_CALCULATE` 送信、`DESTINATIONS_EDIT` 送信、POI検索、chargepoint 検索は
  `connection.get/post` で該当パスを叩くラッパを追加（`docs/FINDINGS.md` の仕様どおり）。
- MCP は Python の MCP SDK で実装し、streamable HTTP で Cloud Run に載せる。

## 安全上の扱い

- 車への送信は**外向き操作**。送信前に内容（JSON）を提示して**都度確認**する（`send_route.py` は既定 dry-run）。
- トークン類（`porsche.session`, `porsche_captcha.html`, `out/`）は `.gitignore` 済み。VIN 等の個人情報は
  コミットするドキュメントに書かない。

## 現状と次の一手

**済**: 環境構築（Docker/jadx）、APK 解析（ROUTE_CALCULATE payload・送信エンドポイント・コマンド/計測値一覧・
解決API）、ライブ capability 確認（Taycan で `ROUTE_CALCULATE`/`DESTINATIONS_EDIT` 有効）、
dry-run スクリプト作成。

**次**（どれから着手するか要相談）:
1. `search_destination`（POI検索）を実機で読み取りテスト（名前→座標＋参照IDが返るか）。
2. `ROUTE_CALCULATE` を min SoC 付きで1回テスト送信 → 応答の `chargingParkUuid` 等を確認。
3. `DESTINATIONS_EDIT` の dry-run（snapshotId 取得＋名前付き destinationEntry 組立）。
4. MCP サーバ雛形（ツール定義）→ Cloud Run デプロイ → Secret Manager でトークン。

## 未解決・要確認

- `avoid` / `sectionTypes` / `preferredMSPs` が取り得る具体値（enum）。
- POI検索 `search` の正確なリクエスト本文（tokens/area の必須項目）。
- `DESTINATIONS_EDIT` の `snapshotId` の正確な取得元（`DESTINATIONS` measurement のスナップショット）。
- `ROUTE_CALCULATE` 応答がナビに自動表示されるか、`DESTINATIONS_EDIT` 併用が要るか（実機検証で確定）。
