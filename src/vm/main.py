"""実機（Raspberry Pi 4B）での起動.

    python -m vm.main --config config/vm.toml
    python -m vm.main --hal mock   # 実機なしで実時間動作の確認（入力はできない）
"""

from __future__ import annotations

import argparse
import logging
import signal

from .app import Hardware, build_app
from .bus import InMemoryBus
from .config import int_keys, load_config
from .runtime import EventLoop


def rpi_hardware(cfg: dict) -> Hardware:
    from .hal.rpi import RpiButtonPanel, RpiCoinEjector, RpiCoinInput, RpiDispenseMotor, RpiDropSensor
    from .vision.camera import HogCameraPresence

    h = cfg["hal"]["rpi"]
    return Hardware(
        coin=RpiCoinInput(h["coin_pulse_pin"], h["coin_enable_pin"], h.get("coin_enable_active_high", True)),
        ejector=RpiCoinEjector(int_keys(h["ejector_channels"]), h["ejector_push_angle"], h["ejector_rest_angle"]),
        buttons=RpiButtonPanel(h["buttons"], h.get("button_lamps")),
        motor=RpiDispenseMotor(int_keys(h["dispense_channels"]), h["dispense_throttle"]),
        drop_sensor=RpiDropSensor(h["drop_sensor_pin"], h.get("drop_sensor_active_low", True)),
        presence=HogCameraPresence(h.get("camera_index", 0)),
    )


def main() -> None:
    ap = argparse.ArgumentParser(description="自動販売機（検証機）")
    ap.add_argument("--config", default="config/vm.toml")
    ap.add_argument("--hal", choices=["rpi", "mock"], default="rpi")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    cfg = load_config(args.config)
    loop = EventLoop()
    bus = InMemoryBus(loop)
    if args.hal == "rpi":
        hw = rpi_hardware(cfg)
    else:
        from .hal.mock import MockHardware

        m = MockHardware(loop)
        hw = Hardware(m.coin, m.ejector, m.buttons, m.motor, m.drop_sensor, m.presence)

    if cfg.get("voice", {}).get("tts") == "openjtalk":
        from .voice.tts import OpenJTalkTTS

        tts = OpenJTalkTTS()
    else:
        from .voice.tts import RecordingTTS

        tts = RecordingTTS(echo=True)

    app = build_app(loop, bus, hw, cfg, tts)
    app.start()
    signal.signal(signal.SIGINT, lambda *_: loop.stop())
    signal.signal(signal.SIGTERM, lambda *_: loop.stop())
    logging.info("起動しました。Ctrl+C で停止します。")
    try:
        loop.run_forever()
    finally:
        app.close()


if __name__ == "__main__":
    main()
