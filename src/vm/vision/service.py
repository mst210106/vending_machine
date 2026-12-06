"""人物検知モジュール.

一定間隔で「画角内に人がいるか」を判定し、状態が変わったときだけ ``vm/vision/person`` を送る。
誤検知でいきなり挨拶しないよう、連続 ``enter_frames`` 回の検知で「来た」、
``leave_s`` 秒検知が途切れたら「去った」とみなす。
画像はメモリ上で判定に使うだけで、保存・送信しない（プライバシー方針）。
"""

from __future__ import annotations

import logging
import threading

from ..bus import Bus, topics as T
from ..hal.interfaces import PresenceSensor
from ..runtime import EventLoop

log = logging.getLogger(__name__)


class VisionService:
    def __init__(self, loop: EventLoop, bus: Bus, sensor: PresenceSensor, interval_s: float = 0.5, enter_frames: int = 2, leave_s: float = 5.0) -> None:
        self._loop, self._bus, self._sensor = loop, bus, sensor
        self._interval, self._enter_frames, self._leave_s = interval_s, enter_frames, leave_s
        self.present = False
        self._hits = 0
        self._last_seen = float("-inf")
        self._stop = threading.Event()
        bus.publish(T.PERSON, {"present": False}, retain=True)

    def start(self) -> None:
        if self._loop.virtual:
            self._loop.call_later(self._interval, self._tick_virtual)
        else:  # 実機: 検知処理（数十〜数百ms）でループを止めないよう別スレッドで回す
            threading.Thread(target=self._thread, name="vision", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def _tick_virtual(self) -> None:
        self.feed(self._sensor.person_in_view())
        self._loop.call_later(self._interval, self._tick_virtual)

    def _thread(self) -> None:
        while not self._stop.wait(self._interval):
            try:
                seen = self._sensor.person_in_view()
            except Exception:
                log.exception("人物検知に失敗しました")
                continue
            self._loop.call_soon(self.feed, seen)

    def feed(self, seen: bool) -> None:
        now = self._loop.time()
        if seen:
            self._hits += 1
            self._last_seen = now
            if not self.present and self._hits >= self._enter_frames:
                self._set(True)
        else:
            self._hits = 0
            if self.present and now - self._last_seen >= self._leave_s:
                self._set(False)

    def _set(self, present: bool) -> None:
        self.present = present
        self._bus.publish(T.PERSON, {"present": present}, retain=True)
