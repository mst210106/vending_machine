"""メッセージ契約（ペイロードの必須フィールドと型）.

すべてのメッセージは ``v``（契約バージョン）を持つ。互換性のない変更をする場合は
バージョンを上げ、ADR に記録すること（CLAUDE.md ルール2）。
ここに無いフィールドを追加で載せるのは自由（後方互換）。
"""

from __future__ import annotations

from typing import Any

from . import topics as T

CONTRACT_VERSION = 1

NoneType = type(None)

# topic -> {フィールド名: 型 or 型のタプル}
CONTRACTS: dict[str, dict[str, Any]] = {
    T.PERSON: {"present": bool},
    T.COIN_INSERTED: {"amount": int},
    T.CASH_STATUS: {"inventory": dict, "change_available": bool},
    T.CASH_PAYOUT_DONE: {"txn": str, "requested": int, "paid": int, "ok": bool},
    T.CASH_ACCEPTANCE: {"enabled": bool},
    T.CASH_PAYOUT: {"txn": str, "amount": int},
    T.CASH_SET_INVENTORY: {"inventory": dict},
    T.BUTTON: {"button": str},
    T.DISPENSE: {"txn": str, "slot": int},
    T.DISPENSE_RESULT: {"txn": str, "slot": int, "ok": bool},
    T.PRODUCTS: {"products": list},
    T.CATALOG_SET_STOCK: {"slot": int, "stock": int},
    T.CATALOG_UPSERT: {"product": dict},
    T.CORE_STATE: {"state": str, "balance": int, "selected": (int, NoneType)},
    T.SOLD: {"txn": str, "slot": int, "price": int},
    T.CORE_RESET: {"clear_balance": bool},
    T.CORE_STATS: {"sales_count": int, "sales_total": int, "by_slot": dict, "recent": list},
    T.SAY: {"text": str},
    T.HEARD: {"text": str},
    T.INTENT: {"intent": str},
}


class ContractError(ValueError):
    """契約に合わないメッセージ."""


def _type_ok(value: Any, expected: Any) -> bool:
    types = expected if isinstance(expected, tuple) else (expected,)
    for t in types:
        # bool は int のサブクラスなので、int を期待するところで bool を通さない
        if t is int and isinstance(value, bool):
            continue
        if isinstance(value, t):
            return True
    return False


def validate(topic: str, payload: dict[str, Any] | None) -> dict[str, Any]:
    """契約を検査し、``v`` を補ったペイロードを返す。"""
    if topic not in CONTRACTS:
        raise ContractError(f"未定義のトピックです: {topic}")
    data = dict(payload or {})
    data.setdefault("v", CONTRACT_VERSION)
    if data["v"] != CONTRACT_VERSION:
        raise ContractError(f"{topic}: 契約バージョン {data['v']} は未対応です")
    for name, expected in CONTRACTS[topic].items():
        if name not in data:
            raise ContractError(f"{topic}: 必須フィールド '{name}' がありません")
        if not _type_ok(data[name], expected):
            raise ContractError(f"{topic}: '{name}' の型が不正です（値: {data[name]!r}）")
    return data
