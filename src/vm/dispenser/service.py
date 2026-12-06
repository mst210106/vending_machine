"""払出しモジュール: モータを回し、通過センサで検知したら止める."""

from __future__ import annotations

import logging

from ..bus import Bus, Message, topics as T
from ..hal.interfaces import DispenseMotor, DropSensor
from ..runtime import EventLoop, Timer

log = logging.getLogger(__name__)


class DispenserService:
    def __init__(self, loop: EventLoop, bus: Bus, motor: DispenseMotor, sensor: DropSensor, slots: list[int], timeout_s: float = 3.0) -> None:
        self._loop, self._bus, self._motor = loop, bus, motor
        self._slots = set(slots)
        self._timeout_s = timeout_s
        self._active: tuple[str, int] | None = None  # (txn, slot)
        self._timer: Timer | None = None
        sensor.on_detect(lambda: loop.call_soon(self._on_detect))
        bus.subscribe(T.DISPENSE, self._on_dispense)

    def _on_dispense(self, msg: Message) -> None:
        txn, slot = msg.payload["txn"], msg.payload["slot"]
        if self._active is not None:
            self._bus.publish(T.DISPENSE_RESULT, {"txn": txn, "slot": slot, "ok": False, "reason": "busy"})
            return
        if slot not in self._slots:
            self._bus.publish(T.DISPENSE_RESULT, {"txn": txn, "slot": slot, "ok": False, "reason": "unknown_slot"})
            return
        self._active = (txn, slot)
        self._motor.start(slot)  # モータは1台ずつ（電源容量のため）
        self._timer = self._loop.call_later(self._timeout_s, self._on_timeout)

    def _finish(self, ok: bool, reason: str | None = None) -> None:
        assert self._active is not None
        txn, slot = self._active
        self._motor.stop(slot)
        if self._timer:
            self._timer.cancel()
        self._active, self._timer = None, None
        payload = {"txn": txn, "slot": slot, "ok": ok}
        if reason:
            payload["reason"] = reason
        self._bus.publish(T.DISPENSE_RESULT, payload)

    def _on_detect(self) -> None:
        if self._active is None:
            log.warning("払出し中でないのに通過センサが反応しました（手の差込み等）")
            return
        self._finish(True)

    def _on_timeout(self) -> None:
        if self._active is not None:
            log.error("払出しタイムアウト: slot=%s", self._active[1])
            self._finish(False, "timeout")
