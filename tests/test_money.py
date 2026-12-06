import pytest

from vm.common.money import make_change


def test_single_denomination():
    assert make_change(300, {100: 5}) == {100: 3}


def test_zero():
    assert make_change(0, {100: 0}) == {}


def test_insufficient_inventory():
    assert make_change(300, {100: 2}) is None


def test_not_representable():
    assert make_change(150, {100: 5}) is None


def test_minimum_coins_mixed():
    assert make_change(380, {500: 1, 100: 5, 50: 2, 10: 10}) == {100: 3, 50: 1, 10: 3}


def test_respects_limits_where_greedy_would_fail():
    # 10円が足りず 50円×2 で払う必要があるケース
    assert make_change(100, {100: 0, 50: 2, 10: 1}) == {50: 2}


def test_negative_raises():
    with pytest.raises(ValueError):
        make_change(-10, {10: 1})
