# オーケストレーション実験ログ — Claude が Porsche API を叩いてルートを組む

[English](ORCHESTRATION.md) | **日本語**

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
- 各ストップの `chargingParkUuid` も取得できる。純正アプリの送信コードでは、該当する充電地点に `vwPoiReference` と充電スポット情報を付ける（[FINDINGS §13](FINDINGS.ja.md)）。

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
- **修正プランの車への送信**: `ROUTE_CALCULATE` → `GUIDANCE_START` で送れる。実車の PCM への反映も確認済み（[FINDINGS §13.5–13.6, §14](FINDINGS.ja.md)）。外部計算の消費量/充電時間をそのまま強制する口は無い。本物の車への書き込みのため、送信は毎回ユーザの明示承認が必要。

## 5. 安全・運用メモ
- ROUTE_CALCULATE は計算のみだが車コマンドチャネルへの POST のため、Claude Code の auto モードでは安全分類器がブロックする。実行には権限モードの切替（都度承認）またはユーザ承認が必要。
- 車への確定（`GUIDANCE_START`/`DESTINATIONS_EDIT`）は外部書き込み。payload 提示 → ユーザ承認 → 送信、の順を厳守。
- VIN・トークン・位置を含む生データはコミットしない（`.gitignore` 済み、一時ファイルは都度削除）。

## 6. 走行ペースと充電ストップ最適化（2026-12-06 追記）

### 6.1 ペース感度（+15mph の比較）
独立物理モデルで走行ペースを変えて比較（実標高・実気象、Taycan 4S CT 想定）。

| ペース | 総消費 | 効率 | 走行時間(532mi) |
|---|---|---|---|
| 75 mph（基準） | 172 kWh | 323 Wh/mi | 7.1 h |
| **85 mph（≒制限70+15）** | **200 kWh** | **375 Wh/mi** | **6.3 h** |

- +15mph で**総消費 約+16%**。走行は −約50分だが、増えた消費分の充電で +約10〜15分 → **ネット約35〜40分短縮**。
- **速度は API に送れない**（ROUTE_CALCULATE/GUIDANCE_START に速度入力なし）。速く走る前提を車に反映したいときは、速度ではなく `evRouteOptions.minChargeAtChargingStops` / `minChargeAtDestination`（SoC下限）を上げる。

### 6.2 「出発SoC ≤ 80%」制約下のストップ最適化
85mph では、元の3ストップのままだと長レグで**出発82〜83%が必要**＝70%超のテーパ領域に入り充電が遅くなる。これを避けるため、以下で停車を再配置する最適化を実装・実行した。

- **候補充電器**: ライブ `POST …/pois/search`（perimeter をルート沿い複数点）で取得。**CCS対応（`type2_ccs` 等）・DC≥150kW のみ**（Taycan は CCS。Tesla専用コネクタは除外。Porsche 公式プランも CCS の EA を選ぶ）。
- **消費**: 指定ペースの物理モデルで累積消費 E(d) を算出。
- **充電時間**: Taycan 800V のテーパ曲線（~250kW@<40% → ~80kW@75–80%）で区間積分。
- **最適化**: 出発≤80% / 各停車到着≥10% / 目的地≥10–15% を満たしつつ停車数最小＋テーパ回避（高速域に収める）で配置。

**結果（85mph・出発≤80%・自宅≥15%）**:

| # | スポット | 地点 | 出力 | 到着→出発 | 充電 |
|---|---|---|---|---|---|
| 1 | Monta PowerStation | Baker ~101mi | 360kW | 23%→80% | 17分 |
| 2 | Electrify America (Comfort Inn) | Mojave ~221mi | 350kW | 20%→80% | 18分 |
| 3 | Electrify America (Harris Ranch) | Coalinga ~384mi | 350kW | 15%→79% | 19分 |
| 🏁 | 自宅 | Sunnyvale 533mi | — | 到着15% | — |

- 全停車の出発が **80%以内**（80/80/79%）に収まり、テーパ領域をほぼ使わない。充電合計 54分／走行 6.3h／総計 約7.4h。
- 元の公式停車（Baker 89mi 起点）だと 85mph では出発82〜83%＝80%違反。**1本目を ~101mi に後ろ倒し＋各到着を 15〜23% まで使う**ことで3ストップのまま80%以内を達成。

### 6.3 構造的な制約（重要）
- **停車ごとの「上限SoC」フィールドは API に無い**。`minChargeAtChargingStops` は下限のみ。したがって「≤80%」は**停車の配置**で達成する設計で、実走時に車が再プランすれば80%超を選ぶ可能性は残る（ハードキャップではない）。
- `guidanceDestinations` の要素構造は、その後の復号観測とライブ送信で確定した（[FINDINGS §13.4–13.6](FINDINGS.ja.md)）。各要素は `destination`（`entryType`・住所トークン・座標など）を持つエントリで、下の 6.4 の形ではない。
- テーパ曲線・車両諸元（質量/CdA/Crr/効率）は推定値。充電器は Porsche POI DB 由来の実在スポット。

### 6.4 修正版 GUIDANCE_START ペイロード（当時の推定・**実際の構造とは異なる**）

> この例は逆コンパイルからの推定で、実際の `guidanceDestinations[]` の要素は [FINDINGS §13.4](FINDINGS.ja.md) の形。送信できる実装は [porsche-connect-mcp](https://github.com/tipo122/porsche-connect-mcp) を参照。

```json
{
  "key": "GUIDANCE_START",
  "payload": {
    "spin": null,
    "guidanceDestinations": [
      {"chargingParkID": "<Baker/Monta UUID>",     "waypointType": "chargingWaypoint", "pauseTimeInSeconds": 0},
      {"chargingParkID": "<Mojave EA UUID>",        "waypointType": "chargingWaypoint", "pauseTimeInSeconds": 0},
      {"chargingParkID": "<Coalinga EA UUID>",      "waypointType": "chargingWaypoint", "pauseTimeInSeconds": 0},
      {"waypoint": {"latitude": <自宅の緯度>, "longitude": <自宅の経度>}, "chargingParkID": null, "waypointType": "destination", "pauseTimeInSeconds": 0}
    ],
    "expirationTime": null,
    "routeOptions": {"avoidTollRoads": false, "avoidVignette": false, "avoidMotorways": false, "avoidFerries": false, "avoidCarTrains": false, "avoidSeasonallyLimited": false, "preferHighPass": false, "avoidHovLanes": false},
    "evRouteOptions": {"tripPlaner": true, "minChargeAtDestination": 15, "minChargeAtChargingStops": 15, "preferPlugAndCharge": true, "preferSelectedPartner": false, "allowChargingPlugAdapter": false}
  }
}
```
→ 実 UUID は実行時にライブ ROUTE_CALCULATE / POI 検索から取得して埋める。送信は `GUIDANCE_START` の構造をライブ検証し、ユーザ承認を得てから。

### 6.5 次段階（2026-12-08 時点の状況）
1. **送信実験** — **実施済み**（FINDINGS §13.5–13.6）: `GUIDANCE_START`（まずは最小構成＝目的地のみ、次に充電ウェイポイント付き）を実際に車へ送り、応答・ナビ反映・payload 構造を検証した。
2. **自動化サービス実装** — [porsche-connect-mcp](https://github.com/tipo122/porsche-connect-mcp) で**一部実装済み**（FINDINGS §14）: 現在地/目的地の解決 → ROUTE_CALCULATE → GUIDANCE_START を、送信前の明示確認付きで Cloud Run 上に実装した。**未実装**: 走行ペースを引数に取ること、物理モデル、再配置のための CCS ライブ検索、§6.1–6.2 のテーパ最適化。
