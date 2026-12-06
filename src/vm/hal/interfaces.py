"""ハードウェア抽象化（HAL）のインタフェース.

ハードに依存するコードはこのインタフェースの実装（``mock.py`` / ``rpi.py``）にだけ書く。
コールバックはハードのスレッドから呼ばれることがあるため、利用側は
``EventLoop.call_soon`` でループへ渡すこと。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Callable

ButtonId = str  # "1", "2", "3", "return"


class CoinInput(ABC):
    """コインセレクタ。受け付けた硬貨1枚ごとに所定数のパルスを出す。"""

    @abstractmethod
    def on_pulse(self, callback: Callable[[], None]) -> None: ...

    @abstractmethod
    def set_enabled(self, enabled: bool) -> None:
        """受付の可否（False のとき投入された硬貨は返却口へ戻る）。"""


class CoinEjector(ABC):
    """釣銭・返却用の硬貨押出し機構（金種ごと）。"""

    @abstractmethod
    def push(self, denomination: int) -> None:
        """押出し位置へ動かす（1枚落ちる）。"""

    @abstractmethod
    def retract(self, denomination: int) -> None:
        """待機位置へ戻す。"""


class ButtonPanel(ABC):
    @abstractmethod
    def on_press(self, callback: Callable[[ButtonId], None]) -> None: ...

    def set_lamp(self, button: ButtonId, on: bool) -> None:  # LED は任意
        return None


class DispenseMotor(ABC):
    """商品払出しモータ（スロットごと）。"""

    @abstractmethod
    def start(self, slot: int) -> None: ...

    @abstractmethod
    def stop(self, slot: int) -> None: ...


class DropSensor(ABC):
    """取出口手前の通過センサ。商品が落ちたら通知する。"""

    @abstractmethod
    def on_detect(self, callback: Callable[[], None]) -> None: ...


class PresenceSensor(ABC):
    """「いま画角内に人がいるか」を1回判定する（画像は保存しない）。"""

    @abstractmethod
    def person_in_view(self) -> bool: ...
