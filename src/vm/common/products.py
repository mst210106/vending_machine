"""商品登録データの検証（catalog と管理画面で共通に使う純粋関数）."""

from __future__ import annotations

import re
from typing import Any

MAX_NAME = 20
MAX_DESC = 80
IMAGE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}\.(png|jpe?g|webp|svg)$")


class ProductError(ValueError):
    pass


def validate_product(p: dict[str, Any], price_unit: int) -> dict[str, Any]:
    """1商品分を検証し、正規化したコピーを返す。不正なら ProductError。"""
    out: dict[str, Any] = {}
    slot = p.get("slot")
    if not isinstance(slot, int) or isinstance(slot, bool) or slot < 1:
        raise ProductError("スロット番号が不正です")
    out["slot"] = slot
    out["id"] = str(p.get("id") or f"slot{slot}")
    name = str(p.get("name", "")).strip()
    if not name or len(name) > MAX_NAME:
        raise ProductError(f"商品名は1〜{MAX_NAME}文字にしてください")
    out["name"] = name
    price = p.get("price")
    if not isinstance(price, int) or isinstance(price, bool) or price <= 0 or price % price_unit:
        raise ProductError(f"価格は {price_unit} 円単位の正の整数（税込）にしてください")
    if price > 10_000:
        raise ProductError("価格が大きすぎます（10,000円まで）")
    out["price"] = price
    desc = str(p.get("description", "")).strip()
    if len(desc) > MAX_DESC:
        raise ProductError(f"説明は{MAX_DESC}文字以内にしてください")
    out["description"] = desc
    kws = p.get("keywords", [])
    if isinstance(kws, str):
        kws = [k for k in re.split(r"[,、\s]+", kws) if k]
    if not isinstance(kws, list) or len(kws) > 10:
        raise ProductError("キーワードは10個までです")
    out["keywords"] = [str(k).strip()[:20] for k in kws if str(k).strip()]
    image = p.get("image", "")
    if image and not IMAGE_RE.match(str(image)):
        raise ProductError("画像ファイル名が不正です")
    out["image"] = image or ""
    if "stock" in p:
        stock = p["stock"]
        if not isinstance(stock, int) or isinstance(stock, bool) or stock < 0:
            raise ProductError("在庫は0以上の整数にしてください")
        out["stock"] = stock
    return out
