"""プロセス内バス（シミュレータ・テスト・検証機の単一プロセス運用向け）.

MQTT と同じ契約・同じ配送の性質（非同期配送、retained）を持つので、
モジュール側のコードは MQTT に切り替えても変更不要。
"""

from __future__ import annotations

import logging
from typing import Any

from ..runtime import EventLoop
from .base import Bus, Handler, Message, topic_matches
from .contracts import validate

log = logging.getLogger(__name__)


class InMemoryBus(Bus):
    def __init__(self, loop: EventLoop) -> None:
        self._loop = loop
        self._subs: list[tuple[str, Handler]] = []
        self._retained: dict[str, Message] = {}
        self.history: list[Message] = []  # テスト・デバッグ用の送信履歴

    def publish(self, topic: str, payload: dict[str, Any] | None = None, *, retain: bool = False) -> None:
        data = validate(topic, payload)
        msg = Message(topic, data, retained=False)
        self.history.append(msg)
        log.debug("publish %s %s", topic, data)
        if retain:
            self._retained[topic] = Message(topic, data, retained=True)
        for pattern, handler in list(self._subs):
            if topic_matches(pattern, topic):
                self._loop.call_soon(handler, msg)

    def subscribe(self, pattern: str, handler: Handler) -> None:
        self._subs.append((pattern, handler))
        for topic, msg in self._retained.items():
            if topic_matches(pattern, topic):
                self._loop.call_soon(handler, msg)
