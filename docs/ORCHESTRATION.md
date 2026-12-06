# オーケストレーション実験ログ — Claude が Porsche API を叩いてルートを組む

- 日付: 2026-12-06
- 目的: 自然言語の依頼を、Claude 自身が Porsche API を叩いて解決し、必要な点はユーザに聞きながら、ルート/充電プランのペイロードに組み立てられるかを実証する。
- 認証: `porsche.session`（§FINDINGS のトークン）。パスワード/S-PIN/CAPTCHA は扱わない。

## 1. 依頼とフロー

依頼: 「今いる場所から自宅のサニーベルまでナビして」。

Claude が実行した解決ステップ（すべてライブ API）:

1. **現在地の取得** — Taycan の `GET …?mf=GPS_LOCATION`（`get_stored_overview`）→ 車の現在地（ラスベガス）。
2. **「自宅」の解決** — `GET …?mf=DESTINATIONS` の保存目的地から **`Home` 属性**のエントリを発見 → サニーベル(CA) の座標。住所をユーザに尋ねる必要はなかった（API で解決）。
3. **出発 SoC** — `BATTERY_LEVEL`（`main_battery_level`）を読み、payload の `currentChargeInSoC` に設定。
4. **ペイロード組立 → ROUTE_CALCULATE** — §FINDINGS 10 の通り計算のみ。結果（routes）を整形して提示。

> 「聞く必要がある点はユーザに聞く」フローは、本来は自宅住所の確認ステップだったが、保存目的地 API で解決できたため不要になった。地名のフリーテキスト検索は Google Places 委譲のため（§FINDINGS 9.2）、API では解決できないケースではユーザ確認にフォールバックする設計。

## 2. 取得した公式プラン（例）

- ルート: ラスベガス → 自宅(サニーベル)、**856 km / 532 mi**、走行 約8時間46分。
- 充電 **3回**（いずれも Electrify America 350kW、Plug&Charge 対応）: Baker → Mojave → Coalinga(Harris Ranch)。
- 合計充電 約28分、出発 SoC 69% → 到着 SoC 10%、総消費 179 kWh。
- 各ストップの `chargingParkUuid` も取得でき、`GUIDANCE_START` の経由地として固定可能（§FINDINGS 11）。

## 3. 独立した物理モデルによる妥当性検証

Porsche のプランが妥当かを、Claude が独立に再計算して検証した（Porsche プランナーの置き換えではなくクロスチェック）。

- **ルート形状**: ROUTE_CALCULATE の `legs[].points`（約11,566点）を ~6km 間隔に 142 点へダウンサンプル。
- **標高**: Open-Elevation（**POST ボディ**に座標、URL には出さない）。約 20–4,520 ft、Tehachapi/Tejon 峠越えを含む。
- **気象**: Open-Meteo の実データ 6 点（座標は 0.1° 丸め）。49–60°F、風 弱〜中。
- **消費モデル**: 縦方向ダイナミクス（空気抵抗 0.5ρ·CdA·v² ＋ 転がり抵抗 ＋ 勾配位置エネルギー ＋ 回生 ＋ 空調/補機）。
  - 車両(Taycan 4S Cross Turismo)想定: 質量 2,400 kg, CdA 0.61 ㎡, Crr 0.011, 駆動効率 0.90, 回生 0.65, 使用可能電池 85.5 kWh。
  - ペース: 定速 **75 mph**（仮定、明示）。

結果:

| 区間 | 距離 | Porsche | モデル | 到着SoC |
|---|---|---|---|---|
| Las Vegas → Baker | 89 mi | 29.3 kWh | 28.5 kWh | 36% |
| Baker → Mojave | 130 mi | 48.7 kWh | 49.9 kWh | 10% |
| Mojave → Coalinga | 163 mi | 51.5 kWh | 50.1 kWh | 11% |
| Coalinga → 自宅 | 149 mi | 49.4 kWh | 44.0 kWh | 17% |
| **合計** | **532 mi** | **179 kWh** | **173 kWh** | — |

- **独立計算は Porsche と −4%（173 vs 179 kWh）で一致** → この気象・75mph なら 3 ストップ計画は妥当。最小余裕は Mojave 到着の 10%。
- 効率換算: モデル 325 Wh/mi（≈3.08 mi/kWh）／Porsche 336 Wh/mi。

### 限界・前提（正直な記載）
- 75mph 定速を全線に適用（市街地の発着・トラフィックは無視）。空気抵抗は概ね速度²なので 80mph だと総消費 +8〜10% 増、Mojave の 10% 余裕が厳しくなる。
- CdA/Crr/効率は CT の文献推定値、気象は「現在値」を走行時間帯の代理として使用、HVAC は簡易モデル。
- 外部へ送るのは座標のみ（識別情報なし）。標高は POST ボディ、気象は丸めた数点のみ。一時データは処理後に削除。

## 4. 速度/消費率・出発SoC・修正送信（Q&A の要点）

- **希望速度・希望消費率の指定**: ROUTE_CALCULATE には該当入力が無い（§FINDINGS 10）。消費モデルは車種依存で内部決定。調整は `chargingStopsStrategy` / `minCharge*` / `avoid` / 充電事業者優先などで行う。
- **出発 SoC**: `currentChargeInSoC` で設定可能（ライブ BATTERY_LEVEL を使用）。任意値での再計算も可能。
- **単位**: 応答は SI 固定。インペリアル表示はクライアント側変換（本ドキュメントの表は変換済み）。
- **修正プランの車への送信**: `GUIDANCE_START` で目的地＋経由地（充電park UUID 固定）＋回避/充電制約を送れる（§FINDINGS 11）。外部計算の消費量/充電時間をそのまま強制する口は無い。本物の車への書き込みのため、送信は毎回ユーザの明示承認が必要。

## 5. 安全・運用メモ
- ROUTE_CALCULATE は計算のみだが車コマンドチャネルへの POST のため、Claude Code の auto モードでは安全分類器がブロックする。実行には権限モードの切替（都度承認）またはユーザ承認が必要。
- 車への確定（`GUIDANCE_START`/`DESTINATIONS_EDIT`）は外部書き込み。payload 提示 → ユーザ承認 → 送信、の順を厳守。
- VIN・トークン・位置を含む生データはコミットしない（`.gitignore` 済み、一時ファイルは都度削除）。
