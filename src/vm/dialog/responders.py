"""応答生成.

``Responder`` を差し替えることで、ルールベース ⇄ LLM（クラウド）を切り替える。
応答は「発話テキスト」と「意図（任意）」の組で返す。意図は core への **提案** であり、
お金や払出しを直接動かすことはできない。
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass
class DialogContext:
    products: list[dict[str, Any]] = field(default_factory=list)
    state: str = "idle"
    balance: int = 0
    selected: int | None = None


@dataclass
class Reply:
    text: str
    intent: dict[str, Any] | None = None


class Responder(ABC):
    @abstractmethod
    def respond(self, text: str, ctx: DialogContext) -> Reply: ...

    def reset(self) -> None:
        """接客が終わったときに会話の記憶を消す。"""
        return None


def _norm(s: str) -> str:
    return re.sub(r"[\s　、。！？!?]", "", s)


class RuleBasedResponder(Responder):
    """オフラインでも動く最小限の応答（LLM 障害時のフォールバックにも使う）。"""

    def respond(self, text: str, ctx: DialogContext) -> Reply:
        t = _norm(text)
        available = [p for p in ctx.products if p.get("available")]

        for p in ctx.products:  # 商品名（またはキーワード）が含まれていたら選択の提案
            keys = [_norm(p["name"]), *[_norm(k) for k in p.get("keywords", [])]]
            if any(k and k in t for k in keys):
                if not p.get("available"):
                    return Reply(f"申し訳ありません。{p['name']}は売り切れです。")
                return Reply(f"{p['name']}ですね。{p['price']}円です。", {"intent": "select", "slot": p["slot"]})

        if re.search(r"タダ|ただで|無料|おまけ", t):
            return Reply("申し訳ありませんが、商品はお金を入れてからのお渡しになります。")
        if re.search(r"返して|返金|返却|おつり|お釣り", t):
            return Reply("お金の返却は、返却ボタンを押してください。")
        if "おすすめ" in t or "オススメ" in t:
            if not available:
                return Reply("申し訳ありません。ただいま全て売り切れです。")
            p = available[0]
            return Reply(f"おすすめは{p['name']}、{p['price']}円です。{p.get('description', '')}")
        if re.search(r"いくら|値段|価格|何円", t) or re.search(r"何がある|なにがある|メニュー|商品|売って", t):
            if not available:
                return Reply("申し訳ありません。ただいま全て売り切れです。")
            items = "、".join(f"{p['slot']}番の{p['name']}が{p['price']}円" for p in available)
            return Reply(f"{items}です。")
        if re.search(r"ありがとう|さようなら|バイバイ", t):
            return Reply("ありがとうございました。またどうぞ。")
        if re.search(r"こんにちは|こんばんは|おはよう", t):
            return Reply("いらっしゃいませ。商品のご案内ができます。")
        return Reply("すみません、もう一度お願いします。商品の案内やおすすめをお答えできます。")
