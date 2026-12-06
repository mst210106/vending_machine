"""商品カタログ: 商品の登録情報（設定ファイル）と在庫（状態ファイル）を管理し、一覧を配信する."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from ..bus import Bus, Message, topics as T
from ..common.storage import load_json, save_json

log = logging.getLogger(__name__)

REQUIRED = ("slot", "id", "name", "price")


class CatalogError(ValueError):
    pass


def load_products(path: str | Path) -> tuple[int, list[dict[str, Any]]]:
    """商品登録ファイルを読み、検証する。戻り値は (価格の単位, 商品リスト)。"""
    data = load_json(path, None)
    if data is None:
        raise CatalogError(f"商品ファイルがありません: {path}")
    unit = int(data.get("price_unit", 1))
    products = data.get("products", [])
    slots = set()
    for p in products:
        for k in REQUIRED:
            if k not in p:
                raise CatalogError(f"商品に '{k}' がありません: {p}")
        if not isinstance(p["price"], int) or p["price"] <= 0 or p["price"] % unit:
            raise CatalogError(f"{p['name']}: 価格は {unit} 円単位の正の整数（税込）にしてください")
        if p["slot"] in slots:
            raise CatalogError(f"スロット {p['slot']} が重複しています")
        slots.add(p["slot"])
    if len(products) < 3:
        log.warning("登録商品が3品目未満です（要件 R-10）")
    return unit, sorted(products, key=lambda p: p["slot"])


class CatalogService:
    def __init__(self, bus: Bus, products_path: str | Path, stock_path: str | Path) -> None:
        self._bus = bus
        self.price_unit, self._products = load_products(products_path)
        self._stock_path = Path(stock_path)
        saved = load_json(self._stock_path, {})
        self.stock: dict[int, int] = {p["slot"]: int(saved.get(str(p["slot"]), p.get("stock", 0))) for p in self._products}
        bus.subscribe(T.SOLD, self._on_sold)
        bus.subscribe(T.CATALOG_SET_STOCK, self._on_set_stock)
        self._save_and_publish()

    def products(self) -> list[dict[str, Any]]:
        out = []
        for p in self._products:
            item = {k: v for k, v in p.items() if k != "stock"}
            item["stock"] = self.stock[p["slot"]]
            item["available"] = item["stock"] > 0
            out.append(item)
        return out

    def _on_sold(self, msg: Message) -> None:
        slot = msg.payload["slot"]
        if slot in self.stock:
            self.stock[slot] = max(0, self.stock[slot] - 1)
            self._save_and_publish()

    def _on_set_stock(self, msg: Message) -> None:
        slot, stock = msg.payload["slot"], msg.payload["stock"]
        if slot in self.stock and stock >= 0:
            self.stock[slot] = stock
            self._save_and_publish()

    def _save_and_publish(self) -> None:
        save_json(self._stock_path, {str(k): v for k, v in self.stock.items()})
        self._bus.publish(T.PRODUCTS, {"products": self.products(), "price_unit": self.price_unit}, retain=True)
