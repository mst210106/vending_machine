# メッセージ契約（トピック一覧） v1

モジュール間の連絡はこの表のメッセージだけで行う。定義の正本は `src/vm/bus/contracts.py`（必須フィールドと型）。
すべてのペイロードは `v`（契約バージョン, 現在 1）を持つ。**R** は retained（最新状態として保持され、後から購読しても届く）。

| トピック | 送信元 → 受信先 | 必須フィールド | 任意 | R | 意味 |
|---|---|---|---|---|---|
| `vm/vision/person` | vision → core | `present: bool` | | R | 人が来た／去った（状態が変わったときだけ） |
| `vm/cash/coin_inserted` | cash → core | `amount: int` | | | 硬貨を1枚受け付けた |
| `vm/cash/status` | cash → core | `inventory: {金額: 枚数}`, `change_available: bool` | | R | 釣銭チューブの在庫 |
| `vm/cash/payout_done` | cash → core | `txn`, `requested: int`, `paid: int`, `ok: bool` | `reason` | | 釣銭・返金の払出し結果 |
| `vm/cash/cmd/acceptance` | **core** → cash | `enabled: bool` | | | 硬貨受付の可否 |
| `vm/cash/cmd/payout` | **core** → cash | `txn`, `amount: int` | | | 釣銭・返金の払出し指令 |
| `vm/cash/cmd/set_inventory` | 管理者 → cash | `inventory` | | | 釣銭の補充・棚卸し |
| `vm/ui/button` | ui → core | `button: "select"\|"return"` | `slot: int` | | 物理ボタンの押下 |
| `vm/dispenser/cmd/dispense` | **core** → dispenser | `txn`, `slot: int` | | | 商品払出し指令 |
| `vm/dispenser/result` | dispenser → core | `txn`, `slot`, `ok: bool` | `reason` | | 払出し結果（通過センサで確認） |
| `vm/catalog/products` | catalog → core, dialog, ui | `products: list` | `price_unit` | R | 商品一覧（slot, id, name, price, stock, available, image, description, keywords） |
| `vm/catalog/cmd/set_stock` | 管理者 → catalog | `slot`, `stock` | | | 在庫の補充 |
| `vm/catalog/cmd/upsert` | 管理者 → catalog | `product: {slot, name, price, …}` | | | 商品の登録・変更（既存スロットのみ。products.json に保存） |
| `vm/core/state` | core → dialog, ui | `state`, `balance: int`, `selected: int\|null` | `person`, `unavailable`, `change_available` | R | 取引の状態 |
| `vm/core/sold` | core → catalog | `txn`, `slot`, `price` | | | 販売確定（在庫を減らす） |
| `vm/core/cmd/reset` | 管理者 → core | `clear_balance: bool` | | | 異常状態の解除 |
| `vm/core/stats` | core → ui(web) | `sales_count`, `sales_total`, `by_slot`, `recent` | | R | 売上の集計（管理画面用） |
| `vm/voice/cmd/say` | core, dialog → voice | `text` | | | 発話 |
| `vm/voice/heard` | voice → dialog | `text` | | | お客様の発話（音声認識結果） |
| `vm/dialog/intent` | dialog → core | `intent: "select"` | `slot` | | 商品選択の **提案**（払出しは起こせない） |

「管理者」は管理画面（`/admin`、Basic 認証）。管理画面はこれらの命令メッセージを送るだけで、他モジュールのファイルや DB を直接書き換えない。
商品画像だけは管理画面が `images_dir` に保存し、ファイル名を `upsert` で渡す（画像本体はバスに流さない）。

## 権限の流れ

```mermaid
flowchart LR
    subgraph 入力
        VIS[vision] -->|person| CORE
        CASH[cash] -->|coin_inserted / payout_done| CORE
        UI[ui] -->|button| CORE
        DSP[dispenser] -->|result| CORE
        DLG[dialog] -->|"intent（提案のみ）"| CORE
    end
    CORE{{"core<br/>★唯一の指令元"}}
    CORE -->|cmd/payout・cmd/acceptance| CASH
    CORE -->|cmd/dispense| DSP
    CORE -->|cmd/say| VOI[voice]
    CORE -->|sold| CAT[catalog]
```

## お金の安全規則（core）
1. 受け付けた硬貨は、どの状態でも必ず残高に入れる。
2. 代金は **払出しをセンサで確認してから** 残高から引く。払出し失敗なら全額返金し、そのスロットを停止する。
3. 釣銭・返金は **払い出しが完了してから** 残高から引く。
4. おつりが払えない組合せの購入は始めない。返金できない場合は `error` 状態で係員対応。
5. 状態は SQLite に毎回保存し、再起動時に復元する（途中だった払出しはお客様に不利にならない側に倒す）。
