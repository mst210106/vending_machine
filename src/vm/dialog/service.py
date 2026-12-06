"""チャットボットモジュール: お客様の発話に応答し、商品選択を core に提案する.

実機（実時間ループ）では応答生成（クラウド API で数秒かかる）を別スレッドで行い、
イベントループ（硬貨・ボタン・払出し）を止めない。失敗時はルールベースにフォールバックする。
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from dataclasses import replace

from ..bus import Bus, Message, topics as T
from ..runtime import EventLoop
from .responders import DialogContext, Reply, Responder

log = logging.getLogger(__name__)


class DialogService:
    def __init__(self, loop: EventLoop, bus: Bus, responder: Responder, fallback: Responder | None = None) -> None:
        self._loop, self._bus, self._responder, self._fallback = loop, bus, responder, fallback
        self.ctx = DialogContext()
        self._jobs: queue.Queue[tuple[str, DialogContext]] | None = None
        if not loop.virtual:
            self._jobs = queue.Queue(maxsize=3)
            threading.Thread(target=self._worker, name="dialog", daemon=True).start()
        bus.subscribe(T.PRODUCTS, self._on_products)
        bus.subscribe(T.CORE_STATE, self._on_state)
        bus.subscribe(T.HEARD, self._on_heard)

    def _on_products(self, msg: Message) -> None:
        self.ctx.products = msg.payload["products"]

    def _on_state(self, msg: Message) -> None:
        p = msg.payload
        was_idle = self.ctx.state == "idle"
        self.ctx.state, self.ctx.balance, self.ctx.selected = p["state"], p["balance"], p["selected"]
        if p["state"] == "idle" and not was_idle:
            self._responder.reset()  # 接客が終わったら会話を忘れる

    def _on_heard(self, msg: Message) -> None:
        text = msg.payload["text"]
        snapshot = replace(self.ctx, products=list(self.ctx.products))
        if self._jobs is None:
            self._publish(self._respond(text, snapshot))
            return
        try:
            self._jobs.put_nowait((text, snapshot))
        except queue.Full:
            log.warning("応答待ちが多いため発話を1件捨てました")

    def _worker(self) -> None:
        assert self._jobs is not None
        while True:
            text, ctx = self._jobs.get()
            t0 = time.monotonic()
            reply = self._respond(text, ctx)
            log.info("応答生成 %.2f 秒", time.monotonic() - t0)
            self._loop.call_soon(self._publish, reply)

    def _respond(self, text: str, ctx: DialogContext) -> Reply | None:
        try:
            return self._responder.respond(text, ctx)
        except Exception as exc:
            # 通信断・認証未設定など。1行だけ記録して、ルールベースで応答を続ける
            log.warning("応答生成に失敗しました（%s: %s）。ルールベースで応答します", type(exc).__name__, str(exc)[:120])
            log.debug("詳細", exc_info=True)
            if self._fallback is None:
                return None
            return self._fallback.respond(text, ctx)

    def _publish(self, reply: Reply | None) -> None:
        if reply is None:
            return
        if reply.text:
            self._bus.publish(T.SAY, {"text": reply.text})
        if reply.intent:
            self._bus.publish(T.INTENT, reply.intent)
