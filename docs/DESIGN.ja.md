# 設計メモ（目的・アーキテクチャ・意思決定・次の一手）

[English](DESIGN.md) | **日本語**

> **現状（2026-12-08）**: 目的は達成済み。MCP サーバは別リポ [porsche-connect-mcp](https://github.com/tipo122/porsche-connect-mcp) に実装し、Cloud Run 上で claude.ai のカスタムコネクタとして動いている。CarPlay の Claude 音声モードから実車ナビへの送信まで確認した。確定事項と残る疑問は [FINDINGS](FINDINGS.ja.md) 冒頭の「まずここを読む」を参照。本ファイルの設計は当初案で、実装との差分は下の「実装での変更点」にまとめた。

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
    A -- "ROUTE_CALCULATE →<br/>GUIDANCE_START" --> P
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
    MCP->>Porsche: POST /commands (ROUTE_CALCULATE)
    MCP->>Porsche: POST /commands (GUIDANCE_START)
    Porsche->>Car: ナビに反映
    Porsche-->>MCP: PERFORMED（同期応答）
    MCP-->>Claude: 送信完了
```

### コマンド送信の内部（非同期型のコマンド）

> ナビ系の `ROUTE_CALCULATE` / `GUIDANCE_START` は同期応答（`result:"PERFORMED"`）で、ポーリングは不要（FINDINGS §10, §13.5）。下図は `ACCEPTED` を返すコマンドの場合。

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

## 実装での変更点（当初案との差分）

- **送信コマンド**: 当初は `DESTINATIONS_EDIT` を想定していたが、ナビに案内させるのは `ROUTE_CALCULATE` → `GUIDANCE_START`（FINDINGS §13）。`DESTINATIONS_EDIT` は保存済み目的地の編集にすぎない。
- **目的地の解決**: Porsche の POI 検索は地名を扱えない（FINDINGS §9.2）。地名と座標の住所解決には外部ジオコーダ（Nominatim）を使う。最終目的地の住所トークンが空だと `GUIDANCE_START` が 424 になるため、この解決は必須（FINDINGS §13.6）。
- **MCP エンドポイントの認証**: claude.ai のカスタムコネクタは Cloud Run の IAM 認証を通れない。そのため Cloud Run は未認証の呼び出しを受け付け、サーバ内に所有者専用の OAuth を実装した（FINDINGS §14.3）。
- **送信の安全策**: dry-run が既定。dry-run の結果を読み上げ、ユーザが口頭で了承したら、`plan_token` を付けて送る。
- **トークン**: Porsche の refresh token は更新のたびに入れ替わるため、保存先（ローカルファイル／Secret Manager）へ書き戻す。

## 現状

**済**: APK 解析、ライブでの capability・POI 検索・`ROUTE_CALCULATE`・`GUIDANCE_START` の確認、MCP サーバの実装（別リポ）、Cloud Run へのデプロイ、claude.ai コネクタの登録。iPhone / CarPlay の音声モードから、実車ナビへの送信と実際のナビゲーションまで確認した。

## 未解決・要確認

- 長距離ルートで、充電ストップが PCM に経由地として表示されるか。
- `guidanceDestinations[]` の件数上限。
- Cloud Run 上で、Porsche トークンの更新が Secret Manager に書き戻されるか。
- `avoid` / `sectionTypes` / `preferredMSPs` が取り得る具体値（enum）。

解決済み（当初の疑問）:
- POI 検索の正確なリクエスト本文 → FINDINGS §9.1（地理クエリのみ、`orderByDistance` は不可）。
- `DESTINATIONS_EDIT` の `snapshotId` の取得元 → `GET …?mf=DESTINATIONS` の `measurements[0].value.snapshotId`（FINDINGS §12.2）。
- `ROUTE_CALCULATE` の結果がナビに出るか → 出ない。`GUIDANCE_START` が要る（FINDINGS §10, §13）。
