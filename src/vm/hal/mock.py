"""モック HAL（PCシミュレータ・テスト用）.

実機の振る舞い（受付停止中の硬貨は戻る、払出しは少し遅れてセンサが反応する、
中身が空・詰まりだとセンサが反応しない 等）を再現する。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Callable

from ..runtime import EventLoop
from .interfaces import (
    ButtonId,
    ButtonPanel,
    CoinEjector,
    CoinInput,
    DispenseMotor,
    DropSensor,
    PresenceSensor,
)

log = logging.getLogger(__name__)


class MockCoinInput(CoinInput):
    def __init__(self, loop: EventLoop, pulses_per_coin: dict[int, int] | None = None, pulse_interval: float = 0.05) -> None:
        self._loop = loop
        self._cb: Callable[[], None] | None = None
        self.enabled = False
        self.pulses_per_coin = pulses_per_coin or {100: 1}
        self.pulse_interval = pulse_interval
        self.rejected: list[str] = []  # 返却口に戻った硬貨

    def on_pulse(self, callback: Callable[[], None]) -> None:
        self._cb = callback

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled

    def insert(self, coin: int | str) -> bool:
        """硬貨を入れる。受け付けたら True。``coin`` が対応外（偽硬貨など）なら弾く。"""
        if not self.enabled or coin not in self.pulses_per_coin:
            self.rejected.append(str(coin))
            return False
        for i in range(self.pulses_per_coin[coin]):  # type: ignore[index]
            if self._cb:
                self._loop.call_later(i * self.pulse_interval, self._cb)
        return True


class MockCoinEjector(CoinEjector):
    def __init__(self) -> None:
        self.dispensed: list[int] = []  # 返却口に出た硬貨
        self._pushed: set[int] = set()

    def push(self, denomination: int) -> None:
        if denomination in self._pushed:
            log.warning("押出し中に再度 push されました: %s", denomination)
        self._pushed.add(denomination)
        self.dispensed.append(denomination)

    def retract(self, denomination: int) -> None:
        self._pushed.discard(denomination)


class MockButtonPanel(ButtonPanel):
    def __init__(self) -> None:
        self._cb: Callable[[ButtonId], None] | None = None
        self.lamps: dict[ButtonId, bool] = {}

    def on_press(self, callback: Callable[[ButtonId], None]) -> None:
        self._cb = callback

    def set_lamp(self, button: ButtonId, on: bool) -> None:
        self.lamps[button] = on

    def press(self, button: ButtonId) -> None:
        if self._cb:
            self._cb(button)


@dataclass
class MockDispenser:
    """モータとセンサを1つにまとめた払出し機構の模型。"""

    loop: EventLoop
    hopper: dict[int, int] = field(default_factory=lambda: {1: 10, 2: 10, 3: 10})  # 物理的な中身
    drop_delay: float = 0.6
    jammed: set[int] = field(default_factory=set)
    delivered: list[int] = field(default_factory=list)  # 取出口に出た商品のスロット番号

    def __post_init__(self) -> None:
        self._sensor_cb: Callable[[], None] | None = None
        self._running: dict[int, object] = {}
        self.motor = _MockMotor(self)
        self.sensor = _MockSensor(self)

    def _start(self, slot: int) -> None:
        if slot in self._running:
            return
        if self.hopper.get(slot, 0) <= 0 or slot in self.jammed:
            self._running[slot] = None  # 回るが何も落ちない
            return
        self._running[slot] = self.loop.call_later(self.drop_delay, self._drop, slot)

    def _stop(self, slot: int) -> None:
        timer = self._running.pop(slot, None)
        if timer is not None:
            timer.cancel()  # type: ignore[attr-defined]

    def _drop(self, slot: int) -> None:
        if slot not in self._running:
            return
        self.hopper[slot] -= 1
        self.delivered.append(slot)
        self._running[slot] = None  # 回り続けるが、次の区画が来る前にセンサ検知で止まる想定
        if self._sensor_cb:
            self._sensor_cb()


class _MockMotor(DispenseMotor):
    def __init__(self, owner: MockDispenser) -> None:
        self._o = owner

    def start(self, slot: int) -> None:
        self._o._start(slot)

    def stop(self, slot: int) -> None:
        self._o._stop(slot)


class _MockSensor(DropSensor):
    def __init__(self, owner: MockDispenser) -> None:
        self._o = owner

    def on_detect(self, callback: Callable[[], None]) -> None:
        self._o._sensor_cb = callback


class MockPresence(PresenceSensor):
    def __init__(self) -> None:
        self.present = False

    def person_in_view(self) -> bool:
        return self.present


@dataclass
class MockHardware:
    loop: EventLoop

    def __post_init__(self) -> None:
        self.coin = MockCoinInput(self.loop)
        self.ejector = MockCoinEjector()
        self.buttons = MockButtonPanel()
        self.dispenser = MockDispenser(self.loop)
        self.motor = self.dispenser.motor
        self.drop_sensor = self.dispenser.sensor
        self.presence = MockPresence()
