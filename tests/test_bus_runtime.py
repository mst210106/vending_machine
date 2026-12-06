import pytest

from vm.bus import ContractError, InMemoryBus, topic_matches, topics as T, validate
from vm.runtime import EventLoop


def test_topic_wildcards():
    assert topic_matches("vm/#", "vm/cash/status")
    assert topic_matches("vm/+/status", "vm/cash/status")
    assert not topic_matches("vm/+/status", "vm/cash/cmd/status")
    assert topic_matches("vm/cash/status", "vm/cash/status")


def test_contract_validation():
    assert validate(T.COIN_INSERTED, {"amount": 100})["v"] == 1
    with pytest.raises(ContractError):
        validate(T.COIN_INSERTED, {})
    with pytest.raises(ContractError):
        validate(T.COIN_INSERTED, {"amount": True})  # bool は int として通さない
    with pytest.raises(ContractError):
        validate("vm/unknown", {})


def test_retained_delivered_to_late_subscriber():
    loop = EventLoop(virtual=True)
    bus = InMemoryBus(loop)
    bus.publish(T.PERSON, {"present": True}, retain=True)
    got = []
    bus.subscribe(T.PERSON, got.append)
    loop.run_ready()
    assert got and got[0].payload["present"] is True and got[0].retained


def test_virtual_timers_run_in_order_and_cancel():
    loop = EventLoop(virtual=True)
    out = []
    loop.call_later(2, out.append, "b")
    loop.call_later(1, out.append, "a")
    t = loop.call_later(1.5, out.append, "x")
    t.cancel()
    loop.advance(1.0)
    assert out == ["a"]
    loop.advance(5)
    assert out == ["a", "b"]
    assert loop.time() == 6.0
