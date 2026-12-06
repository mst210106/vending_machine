"""チャットボットモジュール: お客様の発話に応答し、商品選択を core に提案する."""

from __future__ import annotations

import logging

from ..bus import Bus, Message, topics as T
from .responders import DialogContext, Responder

log = logging.getLogger(__name__)


class DialogService:
    def __init__(self, bus: Bus, responder: Responder, fallback: Responder | None = None) -> None:
        self._bus, self._responder, self._fallback = bus, responder, fallback
        self.ctx = DialogContext()
        bus.subscribe(T.PRODUCTS, self._on_products)
        bus.subscribe(T.CORE_STATE, self._on_state)
        bus.subscribe(T.HEARD, self._on_heard)

    def _on_products(self, msg: Message) -> None:
        self.ctx.products = msg.payload["products"]

    def _on_state(self, msg: Message) -> None:
        p = msg.payload
        self.ctx.state, self.ctx.balance, self.ctx.selected = p["state"], p["balance"], p["selected"]

    def _on_heard(self, msg: Message) -> None:
        text = msg.payload["text"]
        try:
            reply = self._responder.respond(text, self.ctx)
        except Exception:
            log.exception("応答生成に失敗しました。フォールバックします")
            if self._fallback is None:
                return
            reply = self._fallback.respond(text, self.ctx)
        if reply.text:
            self._bus.publish(T.SAY, {"text": reply.text})
        if reply.intent:
            self._bus.publish(T.INTENT, reply.intent)
