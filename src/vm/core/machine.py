"""取引コア（ステートマシン）.

**お金と商品を動かす指令を出せるのはこのモジュールだけ**（CLAUDE.md ルール1）。
チャットボットからの意図（intent）は「商品の選択」として扱うだけで、払出しの確定には
お客様の物理的な操作（硬貨投入・ボタン押下）を必要とする。

状態:
    idle        待機（人がいない・残高なし）
    session     接客中（人がいる、または残高がある）
    dispensing  商品払出し中
    paying_out  釣銭・返金の払出し中
    error       釣銭不足などで人の対応が必要
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Any, Callable

from ..bus import Bus, Message, topics as T
from ..common.money import make_change
from ..runtime import EventLoop
from .store import CoreStore

log = logging.getLogger(__name__)

IDLE, SESSION, DISPENSING, PAYING_OUT, ERROR = "idle", "session", "dispensing", "paying_out", "error"


def _default_hour() -> int:
    return datetime.now().hour


class CoreService:
    def __init__(self, loop: EventLoop, bus: Bus, store: CoreStore, hour_fn: Callable[[], int] = _default_hour) -> None:
        self._loop, self._bus, self._store, self._hour = loop, bus, store, hour_fn
        self.state = IDLE
        self.balance = 0
        self.selected: int | None = None
        self.person = False
        self.products: dict[int, dict[str, Any]] = {}
        self.cash_inventory: dict[int, int] = {}
        self.unavailable: set[int] = set()  # 払出し失敗したスロット（管理者リセットまで販売停止）
        self.txn: dict[str, Any] | None = None  # 払出し中の取引
        self.payout: dict[str, Any] | None = None  # 払出し中の釣銭・返金
        self._accepting: bool | None = None

        self._recover()
        bus.subscribe(T.PRODUCTS, self._on_products)
        bus.subscribe(T.CASH_STATUS, self._on_cash_status)
        bus.subscribe(T.PERSON, self._on_person)
        bus.subscribe(T.COIN_INSERTED, self._on_coin)
        bus.subscribe(T.BUTTON, self._on_button)
        bus.subscribe(T.INTENT, self._on_intent)
        bus.subscribe(T.DISPENSE_RESULT, self._on_dispense_result)
        bus.subscribe(T.CASH_PAYOUT_DONE, self._on_payout_done)
        bus.subscribe(T.CORE_RESET, self._on_reset)
        self._publish()
        self._publish_stats()

    # ================================================================
    # 復元・永続化・配信
    # ================================================================
    def _recover(self) -> None:
        saved = self._store.load()
        if not saved:
            return
        self.balance = int(saved.get("balance", 0))
        self.state = saved.get("state", IDLE)
        self.unavailable = set(saved.get("unavailable", []))
        if self.state == DISPENSING:
            # 商品が出たか不明。代金は「払出し確認後に差し引く」ので残高は保全されている（お客様に不利にしない）
            self._store.log_event("recovered_during_dispense", txn=saved.get("txn"), balance=self.balance)
            self.state = SESSION
        elif self.state == PAYING_OUT:
            # 何枚出たか不明。残高は「払出し完了後に差し引く」ので全額残っている → 過払いの可能性を記録
            self._store.log_event("recovered_during_payout", payout=saved.get("payout"), balance=self.balance)
            self.state = SESSION
        if self.state == IDLE and self.balance > 0:
            self.state = SESSION
        log.info("状態を復元しました: state=%s balance=%d", self.state, self.balance)
        self._persist()

    def _persist(self) -> None:
        self._store.save({
            "state": self.state, "balance": self.balance, "txn": self.txn, "payout": self.payout,
            "unavailable": sorted(self.unavailable),
        })

    def _publish(self) -> None:
        self._bus.publish(T.CORE_STATE, {
            "state": self.state, "balance": self.balance, "selected": self.selected, "person": self.person,
            "unavailable": sorted(self.unavailable),
            "change_available": any(v > 0 for v in self.cash_inventory.values()),
        }, retain=True)
        self._update_acceptance()

    def _publish_stats(self) -> None:
        self._bus.publish(T.CORE_STATS, self._store.stats(), retain=True)

    def _set_state(self, state: str) -> None:
        if state != self.state:
            log.info("状態: %s → %s", self.state, state)
        self.state = state
        self._persist()
        self._publish()

    def _update_acceptance(self) -> None:
        prices = [p["price"] for s, p in self.products.items() if self._available(s)]
        enabled = self.state in (IDLE, SESSION) and bool(prices) and self.balance < max(prices, default=0)
        if enabled != self._accepting:
            self._accepting = enabled
            self._bus.publish(T.CASH_ACCEPTANCE, {"enabled": enabled})

    def _say(self, text: str) -> None:
        self._bus.publish(T.SAY, {"text": text})

    def _available(self, slot: int) -> bool:
        p = self.products.get(slot)
        return bool(p and p.get("available") and slot not in self.unavailable)

    def _greeting(self) -> str:
        h = self._hour()
        greet = "おはようございます" if 5 <= h < 10 else "こんにちは" if 10 <= h < 18 else "こんばんは"
        return f"いらっしゃいませ、{greet}。AIがご案内します。商品のことは声で聞いてください。"

    def _maybe_idle(self) -> None:
        if self.state == SESSION and self.balance == 0 and not self.person:
            self.selected = None
            self._set_state(IDLE)

    # ================================================================
    # 入力イベント
    # ================================================================
    def _on_products(self, msg: Message) -> None:
        self.products = {p["slot"]: p for p in msg.payload["products"]}
        self._publish()

    def _on_cash_status(self, msg: Message) -> None:
        self.cash_inventory = {int(k): int(v) for k, v in msg.payload["inventory"].items()}
        self._publish()

    def _on_person(self, msg: Message) -> None:
        self.person = msg.payload["present"]
        if self.person and self.state == IDLE:
            self._set_state(SESSION)
            self._say(self._greeting())
        elif not self.person:
            self._publish()
            self._maybe_idle()

    def _on_coin(self, msg: Message) -> None:
        amount = msg.payload["amount"]
        self.balance += amount  # どの状態でも、受け付けたお金は必ず残高に入れる
        self._store.log_event("coin", amount=amount, balance=self.balance)
        if self.state == IDLE:
            self.state = SESSION
        self._persist()
        if self.state != SESSION:
            self._publish()
            return
        if not self._try_purchase():
            p = self.products.get(self.selected) if self.selected else None
            if p and self._available(self.selected):  # type: ignore[arg-type]
                self._say(f"{self.balance}円入りました。あと{p['price'] - self.balance}円です。")
            else:
                self._say(f"{self.balance}円入りました。商品のボタンを押してください。")
        self._publish()

    def _on_button(self, msg: Message) -> None:
        button = msg.payload["button"]
        if self.state in (DISPENSING, PAYING_OUT):
            return  # 動作中のボタンは無視
        if self.state == ERROR:
            self._say("ただいま調整中です。係員をお呼びください。")
            return
        if button == "return":
            if self.balance > 0:
                self._start_payout(self.balance, "return")
            return
        if button == "select" and isinstance(msg.payload.get("slot"), int):
            self._select(msg.payload["slot"], physical=True)

    def _on_intent(self, msg: Message) -> None:
        """チャットボットからの提案。選択状態を変えるだけで、払出しは直接起こさない。"""
        if msg.payload["intent"] != "select" or not isinstance(msg.payload.get("slot"), int):
            return
        if self.state in (IDLE, SESSION):
            self._select(msg.payload["slot"], physical=False)

    # ================================================================
    # 選択・購入
    # ================================================================
    def _select(self, slot: int, *, physical: bool) -> None:
        p = self.products.get(slot)
        if p is None:
            return
        if self.state == IDLE:
            self.state = SESSION
        if not self._available(slot):
            if physical:
                self._say(f"申し訳ありません。{p['name']}は売り切れです。")
            if self.selected == slot:
                self.selected = None
            self._set_state(self.state)
            return
        self.selected = slot
        if self.balance >= p["price"]:
            if physical:
                self._try_purchase()
            else:
                self._say(f"よろしければ{slot}番のボタンを押してください。")
        elif physical:
            self._say(f"{p['name']}は{p['price']}円です。あと{p['price'] - self.balance}円入れてください。")
        else:
            self._say(f"お金を入れてください。あと{p['price'] - self.balance}円です。")
        self._set_state(self.state)

    def _try_purchase(self) -> bool:
        """選択済みで残高が足りれば払出しを始める。始めたら True。"""
        slot = self.selected
        if slot is None or not self._available(slot):
            return False
        price = self.products[slot]["price"]
        if self.balance < price:
            return False
        change = self.balance - price
        if change > 0 and make_change(change, self.cash_inventory) is None:
            self._say("申し訳ありません。おつりが不足しています。返却ボタンを押して、ちょうどの金額でお願いします。")
            return False
        self._start_dispense(slot, price)
        return True

    def _start_dispense(self, slot: int, price: int) -> None:
        self.txn = {"id": uuid.uuid4().hex[:12], "slot": slot, "price": price}
        self._set_state(DISPENSING)
        self._bus.publish(T.DISPENSE, {"txn": self.txn["id"], "slot": slot})

    def _on_dispense_result(self, msg: Message) -> None:
        if self.txn is None or msg.payload["txn"] != self.txn["id"]:
            log.warning("想定外の払出し結果を無視しました: %s", msg.payload)
            return
        txn, self.txn = self.txn, None
        if msg.payload["ok"]:
            self.balance -= txn["price"]  # 代金は「払出しを確認してから」差し引く
            self._store.record_sale(txn["id"], txn["slot"], txn["price"])
            self._bus.publish(T.SOLD, {"txn": txn["id"], "slot": txn["slot"], "price": txn["price"]})
            self._publish_stats()
            self.selected = None
            if self.balance > 0:
                self._start_payout(self.balance, "change")
            else:
                self._set_state(SESSION)
                self._say("ありがとうございました。商品をお取りください。")
                self._maybe_idle()
        else:
            self.unavailable.add(txn["slot"])
            self._store.log_event("dispense_failed", txn=txn["id"], slot=txn["slot"], reason=msg.payload.get("reason"))
            self.selected = None
            self._say("申し訳ありません。商品をお出しできませんでした。")
            if self.balance > 0:
                self._start_payout(self.balance, "refund")
            else:
                self._set_state(SESSION)

    # ================================================================
    # 釣銭・返金
    # ================================================================
    def _start_payout(self, amount: int, reason: str) -> None:
        self.payout = {"id": uuid.uuid4().hex[:12], "amount": amount, "reason": reason}
        self._set_state(PAYING_OUT)
        self._bus.publish(T.CASH_PAYOUT, {"txn": self.payout["id"], "amount": amount})

    def _on_payout_done(self, msg: Message) -> None:
        if self.payout is None or msg.payload["txn"] != self.payout["id"]:
            log.warning("想定外の払出し完了を無視しました: %s", msg.payload)
            return
        payout, self.payout = self.payout, None
        paid = msg.payload["paid"]
        self.balance -= paid  # 残高は「払い出してから」差し引く
        self._store.log_event("payout", reason=payout["reason"], requested=payout["amount"], paid=paid, ok=msg.payload["ok"])
        if not msg.payload["ok"]:
            self._set_state(ERROR)
            self._say("申し訳ありません。おつりが不足しているため、お金をお返しできません。係員をお呼びください。")
            return
        self._set_state(SESSION)
        if payout["reason"] == "change":
            self._say(f"おつり{paid}円をお取りください。ありがとうございました。")
        elif payout["reason"] == "return":
            self._say(f"{paid}円を返却しました。")
        else:
            self._say(f"{paid}円を返金しました。")
        self._maybe_idle()

    def _on_reset(self, msg: Message) -> None:
        """管理者操作: 異常状態の解除（必要なら残高を手作業で精算した上でクリア）。"""
        self._store.log_event("admin_reset", balance=self.balance, clear_balance=msg.payload["clear_balance"])
        if msg.payload["clear_balance"]:
            self.balance = 0
        self.selected, self.txn, self.payout = None, None, None
        self.unavailable.clear()
        self.state = SESSION
        self._set_state(SESSION if (self.person or self.balance) else IDLE)
