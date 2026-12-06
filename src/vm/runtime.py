"""イベントループ.

全モジュールのコールバックを **1本のスレッドで順番に** 実行する。
- ハードウェア（GPIO割込み等）の別スレッドからは ``call_soon`` で処理を投入する（スレッド安全）。
- ``virtual=True`` では時刻を ``advance()`` で進める。シミュレータとテストで、
  タイムアウトや待ち時間を実時間を待たずに決定論的に再現できる。
"""

from __future__ import annotations

import heapq
import itertools
import logging
import queue
import threading
import time
from typing import Any, Callable

log = logging.getLogger(__name__)

Callback = Callable[..., Any]


class Timer:
    """``call_later`` の戻り値。``cancel()`` で取り消せる。"""

    __slots__ = ("when", "callback", "args", "cancelled")

    def __init__(self, when: float, callback: Callback, args: tuple) -> None:
        self.when = when
        self.callback = callback
        self.args = args
        self.cancelled = False

    def cancel(self) -> None:
        self.cancelled = True


class EventLoop:
    def __init__(self, virtual: bool = False) -> None:
        self.virtual = virtual
        self._now = 0.0
        self._timers: list[tuple[float, int, Timer]] = []
        self._seq = itertools.count()
        self._ready: queue.SimpleQueue = queue.SimpleQueue()
        self._lock = threading.Lock()
        self._stop = threading.Event()

    # ---- 時刻・登録 -------------------------------------------------
    def time(self) -> float:
        return self._now if self.virtual else time.monotonic()

    def call_soon(self, callback: Callback, *args: Any) -> None:
        """次の機会に実行する（どのスレッドから呼んでもよい）。"""
        self._ready.put((callback, args))

    def call_later(self, delay: float, callback: Callback, *args: Any) -> Timer:
        timer = Timer(self.time() + max(0.0, delay), callback, args)
        with self._lock:
            heapq.heappush(self._timers, (timer.when, next(self._seq), timer))
        if not self.virtual:
            self._ready.put(None)  # 待機中のループを起こす
        return timer

    # ---- 実行 -------------------------------------------------------
    def _run(self, callback: Callback, args: tuple) -> None:
        try:
            callback(*args)
        except Exception:  # 1つのモジュールの例外で全体を止めない
            log.exception("コールバックで例外が発生しました: %r", callback)

    def run_ready(self, limit: int = 100_000) -> None:
        """投入済みの処理をすべて実行する。"""
        count = 0
        while True:
            try:
                item = self._ready.get_nowait()
            except queue.Empty:
                return
            if item is None:
                continue
            self._run(*item)
            count += 1
            if count > limit:
                raise RuntimeError("イベントが収束しません（メッセージの無限ループの可能性）")

    def _next_when(self) -> float | None:
        with self._lock:
            while self._timers and self._timers[0][2].cancelled:
                heapq.heappop(self._timers)
            return self._timers[0][0] if self._timers else None

    def _pop_due(self, now: float) -> Timer | None:
        with self._lock:
            while self._timers:
                when, _, timer = self._timers[0]
                if timer.cancelled:
                    heapq.heappop(self._timers)
                    continue
                if when <= now:
                    heapq.heappop(self._timers)
                    return timer
                return None
        return None

    def advance(self, seconds: float) -> None:
        """（仮想時刻のみ）時刻を ``seconds`` 進め、その間に期限が来るタイマーを順に実行する。"""
        if not self.virtual:
            raise RuntimeError("advance() は virtual=True のときだけ使えます")
        target = self._now + seconds
        self.run_ready()
        while True:
            nxt = self._next_when()
            if nxt is None or nxt > target:
                break
            self._now = max(self._now, nxt)
            timer = self._pop_due(self._now)
            if timer is not None:
                self._run(timer.callback, timer.args)
            self.run_ready()
        self._now = target
        self.run_ready()

    def run_forever(self) -> None:
        """（実時刻のみ）``stop()`` が呼ばれるまで処理を続ける。"""
        if self.virtual:
            raise RuntimeError("run_forever() は virtual=False のときだけ使えます")
        self._stop.clear()
        while not self._stop.is_set():
            self.run_ready()
            while (timer := self._pop_due(self.time())) is not None:
                self._run(timer.callback, timer.args)
                self.run_ready()
            nxt = self._next_when()
            timeout = 0.5 if nxt is None else min(0.5, max(0.0, nxt - self.time()))
            try:
                item = self._ready.get(timeout=timeout)
            except queue.Empty:
                continue
            if item is not None:
                self._run(*item)

    def stop(self) -> None:
        self._stop.set()
        self._ready.put(None)
