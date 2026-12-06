"""MQTTトピック一覧（メッセージ契約）.

命名規則: ``vm/<モジュール>/<イベント>``、命令は ``vm/<モジュール>/cmd/<命令>``。
各トピックのペイロード定義は ``contracts.py``、説明は ``docs/architecture/messages.md``。
"""

# vision: 人物検知
PERSON = "vm/vision/person"

# payment-cash: 現金
COIN_INSERTED = "vm/cash/coin_inserted"
CASH_STATUS = "vm/cash/status"
CASH_PAYOUT_DONE = "vm/cash/payout_done"
CASH_ACCEPTANCE = "vm/cash/cmd/acceptance"
CASH_PAYOUT = "vm/cash/cmd/payout"
CASH_SET_INVENTORY = "vm/cash/cmd/set_inventory"

# ui: 物理ボタン
BUTTON = "vm/ui/button"

# dispenser: 商品払出し
DISPENSE = "vm/dispenser/cmd/dispense"
DISPENSE_RESULT = "vm/dispenser/result"

# catalog: 商品マスタ
PRODUCTS = "vm/catalog/products"
CATALOG_SET_STOCK = "vm/catalog/cmd/set_stock"
CATALOG_UPSERT = "vm/catalog/cmd/upsert"

# core: 取引
CORE_STATE = "vm/core/state"
SOLD = "vm/core/sold"
CORE_RESET = "vm/core/cmd/reset"
CORE_STATS = "vm/core/stats"

# voice: 音声
SAY = "vm/voice/cmd/say"
HEARD = "vm/voice/heard"

# dialog: チャットボット（提案のみ。金銭・払出しの権限はない）
INTENT = "vm/dialog/intent"
