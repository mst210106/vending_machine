"""バスの共通インタフェース."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass(frozen=True)
class Message:
    topic: str
    payload: dict[str, Any] = field(default_factory=dict)
    retained: bool = False


Handler = Callable[[Message], None]


def topic_matches(pattern: str, topic: str) -> bool:
    """MQTT のワイルドカード（``+``: 1階層, ``#``: 以下すべて）で照合する。"""
    p_parts = pattern.split("/")
    t_parts = topic.split("/")
    for i, p in enumerate(p_parts):
        if p == "#":
            return True
        if i >= len(t_parts):
            return False
        if p != "+" and p != t_parts[i]:
            return False
    return len(p_parts) == len(t_parts)


class Bus(ABC):
    """モジュール間の唯一の連絡手段。"""

    @abstractmethod
    def publish(self, topic: str, payload: dict[str, Any] | None = None, *, retain: bool = False) -> None:
        """メッセージを送る。``retain=True`` は「最新の状態」として保持され、後から購読した側にも届く。"""

    @abstractmethod
    def subscribe(self, pattern: str, handler: Handler) -> None:
        """パターンに合うメッセージを受け取る。ハンドラはイベントループ上で呼ばれる。"""
