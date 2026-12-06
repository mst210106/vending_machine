"""金額計算（すべて整数・円）."""

from __future__ import annotations

from math import gcd
from typing import Mapping


def make_change(amount: int, inventory: Mapping[int, int]) -> dict[int, int] | None:
    """在庫の範囲で ``amount`` 円を払い出す、枚数が最小の組合せを返す。払えなければ ``None``。

    >>> make_change(300, {100: 5})
    {100: 3}
    >>> make_change(60, {50: 1, 10: 0}) is None
    True
    """
    if amount < 0:
        raise ValueError("金額が負です")
    if amount == 0:
        return {}
    denoms = sorted(d for d, c in inventory.items() if c > 0 and d > 0)
    if not denoms:
        return None
    g = 0
    for d in denoms:
        g = gcd(g, d)
    if amount % g:
        return None
    target = amount // g
    # 在庫上限つきの最小枚数 DP（金種ごとに使う枚数を決めていく）
    best: list[tuple[int, tuple[int, ...]] | None] = [None] * (target + 1)
    best[0] = (0, ())
    for d in denoms:
        unit = d // g
        limit = inventory[d]
        new: list[tuple[int, tuple[int, ...]] | None] = [None] * (target + 1)
        for a in range(target + 1):
            cand = None
            for k in range(0, min(limit, a // unit) + 1):
                prev = best[a - k * unit]
                if prev is None:
                    continue
                total = prev[0] + k
                if cand is None or total < cand[0]:
                    cand = (total, prev[1] + (k,))
            new[a] = cand
        best = new
    result = best[target]
    if result is None:
        return None
    return {d: k for d, k in zip(denoms, result[1]) if k > 0}


def yen(amount: int) -> str:
    return f"{amount:,}円"
