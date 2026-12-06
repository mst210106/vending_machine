"""チャットボット: Claude 応答（フェイクのクライアント）と非同期実行."""

import json
import time
from types import SimpleNamespace

import pytest

from vm.bus import InMemoryBus, topics as T
from vm.dialog.claude import ClaudeResponder
from vm.dialog.responders import DialogContext, Reply, Responder, RuleBasedResponder
from vm.dialog.service import DialogService
from vm.runtime import EventLoop

PRODUCTS = [
    {"slot": 1, "name": "ガムボール", "price": 100, "available": True, "description": "フルーツ味"},
    {"slot": 2, "name": "カプセルトイ", "price": 200, "available": False, "description": ""},
]


class FakeClient:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        stop, payload = r
        text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
        return SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(type="thinking"), SimpleNamespace(type="text", text=text)])


def ctx(**kw):
    return DialogContext(products=PRODUCTS, state="session", **kw)


def test_request_shape_and_reply():
    client = FakeClient([("end_turn", {"say": "ガムボールですね。", "select_slot": 1})])
    r = ClaudeResponder(client=client)
    reply = r.respond("ガムください", ctx(balance=100))
    assert reply.text == "ガムボールですね。"
    assert reply.intent == {"intent": "select", "slot": 1}
    call = client.calls[0]
    assert call["model"] == "claude-opus-5-5"
    assert call["fallbacks"] == "default" and call["betas"] == ["server-side-fallback-2026-07-01"]
    assert call["output_config"]["effort"] == "low"
    assert call["output_config"]["format"]["type"] == "json_schema"
    assert "1番: ガムボール（100円・販売中）" in call["system"]
    assert "2番: カプセルトイ（200円・売り切れ）" in call["system"]
    assert "投入金額: 100円" in call["messages"][-1]["content"]


def test_no_fallbacks_param_for_haiku():
    client = FakeClient([("end_turn", {"say": "はい", "select_slot": 0})])
    ClaudeResponder(client=client, model="claude-haiku-5-5").respond("こんにちは", ctx())
    assert "fallbacks" not in client.calls[0] and "betas" not in client.calls[0]


def test_invalid_or_soldout_slot_is_not_proposed():
    client = FakeClient([("end_turn", {"say": "どうぞ", "select_slot": 2}), ("end_turn", {"say": "どうぞ", "select_slot": 99})])
    r = ClaudeResponder(client=client)
    assert r.respond("カプセル", ctx()).intent is None  # 売り切れ
    assert r.respond("なにか", ctx()).intent is None  # 存在しない


def test_history_is_kept_trimmed_and_reset():
    client = FakeClient([("end_turn", {"say": f"返事{i}", "select_slot": 0}) for i in range(5)])
    r = ClaudeResponder(client=client, max_history_turns=2)
    for i in range(4):
        r.respond(f"発話{i}", ctx())
    assert len(r.history) == 4
    assert r.history[0]["role"] == "user" and "発話2" in r.history[0]["content"]
    r.reset()
    r.respond("新しいお客様", ctx())
    assert len(client.calls[-1]["messages"]) == 1


def test_refusal_returns_safe_text():
    client = FakeClient([("refusal", "")])
    reply = ClaudeResponder(client=client).respond("……", ctx())
    assert "お答えできません" in reply.text and reply.intent is None


def test_errors_raise_for_fallback():
    r = ClaudeResponder(client=FakeClient([("end_turn", "not json"), ("max_tokens", "{")]))
    with pytest.raises(Exception):
        r.respond("a", ctx())
    with pytest.raises(RuntimeError):
        r.respond("b", ctx())


def test_service_falls_back_to_rules_on_error():
    loop = EventLoop(virtual=True)
    bus = InMemoryBus(loop)
    DialogService(loop, bus, ClaudeResponder(client=FakeClient([RuntimeError("network down")])), fallback=RuleBasedResponder())
    bus.publish(T.PRODUCTS, {"products": PRODUCTS}, retain=True)
    bus.publish(T.HEARD, {"text": "ガムボールをください"})
    loop.run_ready()
    said = [m.payload["text"] for m in bus.history if m.topic == T.SAY]
    intents = [m.payload for m in bus.history if m.topic == T.INTENT]
    assert said == ["ガムボールですね。100円です。"]
    assert intents[0]["slot"] == 1


def test_service_resets_history_when_idle():
    class Spy(Responder):
        resets = 0

        def respond(self, text, ctx):
            return Reply("")

        def reset(self):
            Spy.resets += 1

    loop = EventLoop(virtual=True)
    bus = InMemoryBus(loop)
    DialogService(loop, bus, Spy())
    for state in ("session", "idle", "idle", "session", "idle"):
        bus.publish(T.CORE_STATE, {"state": state, "balance": 0, "selected": None})
    loop.run_ready()
    assert Spy.resets == 2


def test_realtime_worker_does_not_block_loop():
    class Slow(Responder):
        def respond(self, text, ctx):
            time.sleep(0.3)
            return Reply("遅い返事")

    loop = EventLoop(virtual=False)
    bus = InMemoryBus(loop)
    DialogService(loop, bus, Slow())
    bus.publish(T.HEARD, {"text": "こんにちは"})
    t0 = time.monotonic()
    loop.run_ready()
    assert time.monotonic() - t0 < 0.1  # 応答待ちでループが止まらない
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline and not any(m.topic == T.SAY for m in bus.history):
        loop.run_ready()
        time.sleep(0.02)
    assert [m.payload["text"] for m in bus.history if m.topic == T.SAY] == ["遅い返事"]
