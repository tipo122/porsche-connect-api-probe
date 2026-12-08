# ROUTE_CALCULATE API ペイロード構造

[English](ROUTE_CALCULATE.md) | **日本語**

> **その後ライブで確認したこと（[FINDINGS](FINDINGS.ja.md) §10, §13.5）:**
> - 実際の通信では封筒のキーは `"type"` ではなく **`"key"`**: `{"key": "ROUTE_CALCULATE", "payload": {...}}`。
> - スキーマ上はすべて任意だが、バックエンドは **`currentChargeInSoC` と `minChargeAtDestinationInSoC` / `minChargeAtChargingStopsInSoC` を必須**とする。無いと 400 `45F01`。
> - 応答は同期（`result: "PERFORMED"`）で、ルートは車のナビには**出ない**。車への送信は `GUIDANCE_START`。
> - `chargingParkID` は Porsche の充電パーク UUID（`ROUTE_CALCULATE` の応答や POI 検索で得る）で、`waypointType` は `"chargingWaypoint"` / `"stopover"`。末尾の例はスキーマの説明用で、実際に採取したリクエストではない。

- 解析対象: `com.porsche.one` v21.26.48（APKMirror `.apkm` の `base.apk`）
- 逆コンパイル: jadx 1.5.7 → `~/apk/porsche-one-21.26.48/out/`
- 直列化: kotlinx.serialization（`@Serializable`）
- バックエンド: `https://api.ppa.porsche.com`（pre: `api.pre.ppa.porsche.com`）経由の PAF (Porsche App Framework) 車両コマンド

関連クラス（`de/porsche/app/api/connect/vehicledata/model/`）:
`CommandType`（`ROUTE_CALCULATE` を含む enum）, `RouteCalculateCommand`（外側エンベロープ）, `RouteCalculationCommandPayload`（本体）, `Waypoint`, `Locations`, `Point`, `ChargingDestination`, `SpinHash`。

---

## 外側エンベロープ `RouteCalculateCommand`

| JSON キー | 型 | 必須 | 備考 |
|---|---|---|---|
| `payload` | RouteCalculationCommandPayload | ✔ 必須 | 下記 |
| `type` | String | 任意 | 既定値 `"ROUTE_CALCULATE"` |

```json
{
  "type": "ROUTE_CALCULATE",
  "payload": { ... }
}
```

---

## 本体 `payload`（全20フィールド・すべて任意）

| JSON キー | 型 | 既定 | 内容 |
|---|---|---|---|
| `spin` | SpinHash | null | S-PIN ハッシュ（下記） |
| `additionalWaypoints` | Waypoint[] | `[]` | 経由地 |
| `alternativeRoutePaths` | Int | null | 代替ルート数 |
| `arriveAt` | String | null | 到着希望時刻（ISO8601想定） |
| `avoid` | String[] | `[]` | 回避条件（有料道路など） |
| `chargingDestination` | ChargingDestination | null | 充電目的地 |
| `chargingStopsStrategy` | String | null | 充電停止戦略 |
| `currentChargeInSoC` | Int | null | 現在のバッテリー残量 [%] |
| `departAt` | String | null | 出発希望時刻 |
| `locations` | Locations | null | 出発地/目的地（下記） |
| `minChargeAtChargingStopsInSoC` | Int | null | 充電ストップ時の最低SoC [%] |
| `minChargeAtDestinationInSoC` | Int | null | 目的地到着時の最低SoC [%] |
| `nearbyServices` | String[] | `[]` | 付近サービス |
| `preferredMSPs` | String[] | `[]` | 優先 MSP（充電事業者） |
| `preferredPlugAndChargeProviders` | String[] | `[]` | 優先 Plug&Charge 事業者 |
| `sectionTypes` | String[] | `[]` | 区間タイプ |
| `traffic` | Boolean | null | 渋滞考慮 |
| `vehicleHasElectricTollCollectionTransponder` | String | null | ETC トランスポンダ有無 |
| `vehicleHasPlugAdapter` | Boolean | `false` | プラグアダプタ有無 |
| `vin` | String | null | 車両VIN |

> すべて `encodeDefaults` 対象のため、既定値と同じフィールドは JSON に出力されない場合があります。

---

## ネストした型

### `Locations`
| キー | 型 |
|---|---|
| `start` | Point |
| `destination` | Point |

### `Point`
| キー | 型 |
|---|---|
| `latitude` | Double |
| `longitude` | Double |

### `Waypoint`（`additionalWaypoints[]` の要素）
| キー | 型 | 必須 |
|---|---|---|
| `waypoint` | Point | ✔ |
| `chargingParkID` | String | null許容 |
| `waypointType` | String | ✔ |
| `pauseTimeInSeconds` | Int | ✔ |

### `ChargingDestination`
| キー | 型 |
|---|---|
| `chargingParkId` | String |

### `SpinHash`
| キー | 型 |
|---|---|
| `hash` | String |
| `challenge` | String |

---

## 送信リクエストの組み立て（`domain/connect/routecalculation/service/i.java`）

`RouteCalculationParameters` を上記 payload にマッピングし、
`RouteCalculateCommand` を生成 → PAF の車両コマンドチャネル
（`de.porsche.mobile.paf.service.vehicle.core`）で送信。
応答 DTO は `RouteCalculationCommandResultDto` / `...ResultDataDto`。

### 送信エンドポイント（特定済み）

`de.porsche.mobile.paf.service.vehicle.network.u.b()` で ktor リクエストを構築:

```
POST /v1/vehicles/{VIN}/commands
Body: RouteCalculateCommand の JSON（Content-Type: application/json）
```

ベース URL は `connect/common/util/b.java` などの DI で環境別に設定（`defaultRequest`）:

| 環境 | 完全な URL |
|---|---|
| 本番 | `https://api.ppa.porsche.com/app/connect/v1/vehicles/{VIN}/commands` |
| pre | `https://api.pre.ppa.porsche.com/app/connect/v1/vehicles/{VIN}/commands` |
| staging | `https://api.staging.ppa.porsche.com/app/connect/v1/vehicles/{VIN}/commands` |

**付随ヘッダ**（DI の `defaultRequest` + インターセプタで付与）:
- `apikey` / `X-API-KEY: app-<キー>`
- `Authorization: Bearer <OAuthトークン>`（`HttpSend` インターセプタ）
- `User-Agent`、クライアントID ヘッダ（`g.a()`）

> `{VIN}` はパスに入り、ボディ内の `payload.vin` とは別。
> `POI_SEND_TO_CAR` など他コマンドも同じ `/v1/vehicles/{VIN}/commands` に
> `type` 違いで POST される共通エンドポイントです。

---

## 組み立て JSON の例（スキーマの説明用）

```json
{
  "type": "ROUTE_CALCULATE",
  "payload": {
    "vin": "WP0ZZZ...",
    "locations": {
      "start":       { "latitude": 48.8339, "longitude": 9.1829 },
      "destination": { "latitude": 48.1372, "longitude": 11.5756 }
    },
    "additionalWaypoints": [
      {
        "waypoint": { "latitude": 48.40, "longitude": 10.00 },
        "chargingParkID": "DE*ION*E123",
        "waypointType": "CHARGING",
        "pauseTimeInSeconds": 1800
      }
    ],
    "currentChargeInSoC": 62,
    "minChargeAtDestinationInSoC": 20,
    "minChargeAtChargingStopsInSoC": 10,
    "avoid": ["TOLL_ROADS"],
    "traffic": true,
    "vehicleHasPlugAdapter": false
  }
}
```
