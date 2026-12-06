"""物理ボタン: 押下をメッセージに変換し、ボタンLEDに「選べる商品」を表示する."""

from __future__ import annotations

from ..bus import Bus, Message, topics as T
from ..hal.interfaces import ButtonId, ButtonPanel
from ..runtime import EventLoop


class ButtonService:
    def __init__(self, loop: EventLoop, bus: Bus, panel: ButtonPanel) -> None:
        self._bus, self._panel = bus, panel
        self._products: list[dict] = []
        panel.on_press(lambda b: loop.call_soon(self._on_press, b))
        bus.subscribe(T.PRODUCTS, self._on_products)

    def _on_press(self, button: ButtonId) -> None:
        if button == "return":
            self._bus.publish(T.BUTTON, {"button": "return"})
        elif button.isdigit():
            self._bus.publish(T.BUTTON, {"button": "select", "slot": int(button)})

    def _on_products(self, msg: Message) -> None:
        for p in msg.payload["products"]:
            self._panel.set_lamp(str(p["slot"]), bool(p["available"]))
