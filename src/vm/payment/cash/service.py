"""現金モジュール: 硬貨の計数と、釣銭・返金の払出し."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from ...bus import Bus, Message, topics as T
from ...common.money import make_change
from ...common.storage import load_json, save_json
from ...hal.interfaces import CoinEjector, CoinInput
from ...runtime import EventLoop, Timer

log = logging.getLogger(__name__)


@dataclass
class CashConfig:
    pulses_to_value: dict[int, int] = field(default_factory=lambda: {1: 100})  # パルス数 → 金額
    pulse_gap_s: float = 0.15  # これ以上パルスが途切れたら1枚分の区切り
    initial_inventory: dict[int, int] = field(default_factory=lambda: {100: 10})  # 釣銭チューブの初期枚数
    eject_push_s: float = 0.35
    eject_retract_s: float = 0.35
    accepted_coins_to_tube: bool = False  # 受け付けた硬貨がチューブへ落ちる構造なら True


class CashService:
    def __init__(self, loop: EventLoop, bus: Bus, coin: CoinInput, ejector: CoinEjector, cfg: CashConfig, state_path: str | Path) -> None:
        self._loop, self._bus, self._coin, self._ejector, self._cfg = loop, bus, coin, ejector, cfg
        self._state_path = Path(state_path)
        saved = load_json(self._state_path, None)
        inv = saved["inventory"] if saved else cfg.initial_inventory
        self.inventory: dict[int, int] = {int(k): int(v) for k, v in inv.items()}
        self._pulses = 0
        self._pulse_timer: Timer | None = None
        self._paying = False

        coin.on_pulse(lambda: loop.call_soon(self._on_pulse))
        coin.set_enabled(False)
        bus.subscribe(T.CASH_ACCEPTANCE, self._on_acceptance)
        bus.subscribe(T.CASH_PAYOUT, self._on_payout)
        bus.subscribe(T.CASH_SET_INVENTORY, self._on_set_inventory)
        self._save_and_publish()

    # ---- 投入 -------------------------------------------------------
    def _on_pulse(self) -> None:
        self._pulses += 1
        if self._pulse_timer:
            self._pulse_timer.cancel()
        self._pulse_timer = self._loop.call_later(self._cfg.pulse_gap_s, self._on_coin_complete)

    def _on_coin_complete(self) -> None:
        pulses, self._pulses = self._pulses, 0
        value = self._cfg.pulses_to_value.get(pulses)
        if value is None:
            # 受け付けた硬貨の金額が不明 → お金は機内にあるので記録を残す（運用で確認）
            log.error("不明なパルス数 %d を受信しました（金額不明の硬貨）", pulses)
            return
        if self._cfg.accepted_coins_to_tube and value in self.inventory:
            self.inventory[value] += 1
            self._save_and_publish()
        self._bus.publish(T.COIN_INSERTED, {"amount": value})

    def _on_acceptance(self, msg: Message) -> None:
        self._coin.set_enabled(msg.payload["enabled"])

    # ---- 払出し -----------------------------------------------------
    def _on_payout(self, msg: Message) -> None:
        txn, amount = msg.payload["txn"], msg.payload["amount"]
        if self._paying:
            log.error("払出し中に次の払出し指令を受けました: %s", txn)
            self._bus.publish(T.CASH_PAYOUT_DONE, {"txn": txn, "requested": amount, "paid": 0, "ok": False, "reason": "busy"})
            return
        plan = make_change(amount, self.inventory)
        if plan is None:
            log.error("釣銭不足で %d 円を払い出せません（在庫 %s）", amount, self.inventory)
            self._bus.publish(T.CASH_PAYOUT_DONE, {"txn": txn, "requested": amount, "paid": 0, "ok": False, "reason": "insufficient_change"})
            return
        coins = [d for d, n in sorted(plan.items(), reverse=True) for _ in range(n)]
        self._paying = True
        self._eject_next(txn, amount, coins, paid=0)

    def _eject_next(self, txn: str, requested: int, coins: list[int], paid: int) -> None:
        if not coins:
            self._paying = False
            self._save_and_publish()
            self._bus.publish(T.CASH_PAYOUT_DONE, {"txn": txn, "requested": requested, "paid": paid, "ok": True})
            return
        denom = coins[0]
        self._ejector.push(denom)
        self.inventory[denom] -= 1
        self._save()  # 1枚ごとに記録（途中で電源が落ちても在庫がずれにくい）

        def retract() -> None:
            self._ejector.retract(denom)
            self._loop.call_later(self._cfg.eject_retract_s, self._eject_next, txn, requested, coins[1:], paid + denom)

        self._loop.call_later(self._cfg.eject_push_s, retract)

    def _on_set_inventory(self, msg: Message) -> None:
        """管理者による釣銭の補充・棚卸し。"""
        self.inventory = {int(k): int(v) for k, v in msg.payload["inventory"].items()}
        self._save_and_publish()

    # ---- 状態 -------------------------------------------------------
    def _save(self) -> None:
        save_json(self._state_path, {"inventory": {str(k): v for k, v in self.inventory.items()}})

    def _save_and_publish(self) -> None:
        self._save()
        self._bus.publish(
            T.CASH_STATUS,
            {"inventory": {str(k): v for k, v in self.inventory.items()}, "change_available": any(v > 0 for v in self.inventory.values())},
            retain=True,
        )
