"""Raspberry Pi 4B 実機用 HAL（検証機）.

配線は ``docs/phase1_prototype_plan.md`` §2.3〜2.4。
依存: ``gpiozero``（Raspberry Pi OS に標準）、
``adafruit-circuitpython-pca9685`` と ``adafruit-circuitpython-motor``（サーボ）。

※ 実機未検証。部品到着後に hardware-engineer の手順で確認すること。
"""

from __future__ import annotations

import logging
from typing import Any, Callable

from .interfaces import ButtonId, ButtonPanel, CoinEjector, CoinInput, DispenseMotor, DropSensor

log = logging.getLogger(__name__)


class RpiCoinInput(CoinInput):
    """12V 電子式セレクタ → PC817 → GPIO（立下りで1パルス）。受付可否は MOSFET で 12V を入切。"""

    def __init__(self, pulse_pin: int = 17, enable_pin: int = 23, enable_active_high: bool = True) -> None:
        from gpiozero import Button, DigitalOutputDevice

        self._pulse = Button(pulse_pin, pull_up=True, bounce_time=None)
        self._enable = DigitalOutputDevice(enable_pin, active_high=enable_active_high, initial_value=False)

    def on_pulse(self, callback: Callable[[], None]) -> None:
        self._pulse.when_pressed = lambda: callback()

    def set_enabled(self, enabled: bool) -> None:
        self._enable.value = 1 if enabled else 0


class RpiButtonPanel(ButtonPanel):
    def __init__(self, pins: dict[ButtonId, int], lamp_pins: dict[ButtonId, int] | None = None, bounce_time: float = 0.05) -> None:
        from gpiozero import Button, LED

        self._buttons = {bid: Button(pin, pull_up=True, bounce_time=bounce_time) for bid, pin in pins.items()}
        self._lamps = {bid: LED(pin) for bid, pin in (lamp_pins or {}).items()}
        self._cb: Callable[[ButtonId], None] | None = None
        for bid, btn in self._buttons.items():
            btn.when_pressed = (lambda b=bid: self._cb and self._cb(b))

    def on_press(self, callback: Callable[[ButtonId], None]) -> None:
        self._cb = callback

    def set_lamp(self, button: ButtonId, on: bool) -> None:
        lamp = self._lamps.get(button)
        if lamp is not None:
            lamp.on() if on else lamp.off()


class Pca9685:
    """PCA9685 を1つだけ初期化して共有する。"""

    _instance: Any = None

    @classmethod
    def get(cls) -> Any:
        if cls._instance is None:
            import board
            import busio
            from adafruit_pca9685 import PCA9685

            pca = PCA9685(busio.I2C(board.SCL, board.SDA))
            pca.frequency = 50
            cls._instance = pca
        return cls._instance


class RpiDispenseMotor(DispenseMotor):
    """連続回転サーボ（MG996R 360°型など）。停止時はパルスを止めて完全に脱力させる。"""

    def __init__(self, channels: dict[int, int], throttle: float = 0.6) -> None:
        from adafruit_motor import servo

        pca = Pca9685.get()
        self._pca = pca
        self._channels = channels
        self._servos = {slot: servo.ContinuousServo(pca.channels[ch]) for slot, ch in channels.items()}
        self._throttle = throttle

    def start(self, slot: int) -> None:
        self._servos[slot].throttle = self._throttle

    def stop(self, slot: int) -> None:
        self._pca.channels[self._channels[slot]].duty_cycle = 0


class RpiCoinEjector(CoinEjector):
    """SG90 で 100円チューブの最下段を押し出す。"""

    def __init__(self, channels: dict[int, int], push_angle: float = 90, rest_angle: float = 0) -> None:
        from adafruit_motor import servo

        pca = Pca9685.get()
        self._servos = {d: servo.Servo(pca.channels[ch]) for d, ch in channels.items()}
        self._push, self._rest = push_angle, rest_angle
        for s in self._servos.values():
            s.angle = rest_angle

    def push(self, denomination: int) -> None:
        self._servos[denomination].angle = self._push

    def retract(self, denomination: int) -> None:
        self._servos[denomination].angle = self._rest


class RpiDropSensor(DropSensor):
    """IR ブレークビーム（受光側出力がビーム遮断で LOW になる型を想定。逆なら active_low=False）。"""

    def __init__(self, pin: int = 26, active_low: bool = True) -> None:
        from gpiozero import Button

        self._btn = Button(pin, pull_up=active_low, bounce_time=0.01)

    def on_detect(self, callback: Callable[[], None]) -> None:
        self._btn.when_pressed = lambda: callback()
