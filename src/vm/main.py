"""実機（Raspberry Pi 4B）での起動.

    python -m vm.main                 # 実機
    python -m vm.main --hal mock      # 実機なし: ブラウザで http://localhost:8080/dev から操作
"""

from __future__ import annotations

import argparse
import logging
import os
import shutil
import signal
import threading
from typing import Any

from .app import Hardware, build_app
from .bus import InMemoryBus
from .bus import topics as T
from .config import int_keys, load_config, load_dotenv
from .dialog.responders import Responder, RuleBasedResponder
from .runtime import EventLoop

log = logging.getLogger("vm")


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


def make_tts(cfg: dict) -> Any:
    from .voice.tts import OpenJTalkTTS, RecordingTTS

    if cfg.get("voice", {}).get("tts") == "openjtalk":
        if shutil.which("open_jtalk") and shutil.which("aplay"):
            return OpenJTalkTTS()
        log.warning("open_jtalk が見つからないため、発話は画面とログにのみ出します")
    return RecordingTTS(echo=True)


def make_responder(cfg: dict) -> Responder:
    d = cfg.get("dialog", {})
    if d.get("engine", "rule") == "claude":
        try:
            from .dialog.claude import ClaudeResponder

            return ClaudeResponder(
                model=d.get("model", "claude-opus-5-5"), effort=d.get("effort", "low"),
                max_history_turns=d.get("max_history_turns", 6), timeout_s=d.get("timeout_s", 10.0),
            )
        except ImportError:
            log.warning("anthropic が未インストールのため、ルールベース応答で動かします（pip install '.[llm]'）")
    return RuleBasedResponder()


def catalog_phrases(products: list[dict]) -> list[str]:
    """商品名とキーワードを音声認識のヒントにする（重複なし・順序保持）."""
    out: list[str] = []
    for p in products:
        for w in [p.get("name", ""), *p.get("keywords", [])]:
            w = str(w).strip()
            if w and w not in out:
                out.append(w)
    return out


def make_recognizer(s: dict, extra_phrases: list[str] | None = None) -> Any:
    """``[stt]`` 設定から音声認識を作る。使えない（未設定・キーなし）なら None."""
    engine = s.get("engine", "none")
    if engine == "google":
        key_env = s.get("api_key_env", "GOOGLE_STT_API_KEY")
        endpoint = s.get("endpoint", "")
        local = "localhost" in endpoint or "127.0.0.1" in endpoint
        if not os.environ.get(key_env) and not local:
            log.warning("%s が未設定のため、音声入力は無効です", key_env)
            return None
        from .voice.stt import GoogleSpeechRecognizer

        kw = {"endpoint": endpoint} if endpoint else {}
        return GoogleSpeechRecognizer(
            api_key_env=key_env, language_code=s.get("language_code", "ja-JP"), model=s.get("model", ""),
            phrases=[*s.get("phrases", []), *(extra_phrases or [])] or None, **kw,
        )
    if engine == "whisper_api":
        key_env = s.get("api_key_env", "STT_API_KEY")
        base = s.get("base_url", "")
        if not os.environ.get(key_env) and "localhost" not in base and "127.0.0.1" not in base:
            log.warning("%s が未設定のため、音声入力は無効です", key_env)
            return None
        from .voice.stt import WhisperApiRecognizer

        return WhisperApiRecognizer(base, s.get("model", "whisper-1"), key_env)
    return None


def start_mic(cfg: dict, loop: EventLoop, app: Any) -> Any:
    s = cfg.get("stt", {})
    recognizer = make_recognizer(s, catalog_phrases(app.catalog.products()))
    if recognizer is None:
        return None
    from .voice.mic import MicListener

    mic = MicListener(
        loop, recognizer,
        on_text=app.voice.heard, is_listening=lambda: app.voice.listening, is_speaking=app.voice.is_speaking,
        device=s.get("device", "default"),
    )
    mic.start()
    return mic


def install_stop_handlers(loop: EventLoop, grace_s: float = 5.0) -> None:
    """Ctrl+C／SIGTERM で停止する。止まらなければ grace_s 秒後、または2回目の Ctrl+C で強制終了.

    Windows では Ctrl+Break（SIGBREAK）は既定動作のままにして、いつでも即時終了できるようにする。
    """
    count = [0]

    def force_exit() -> None:
        log.warning("停止に時間がかかっているため、強制終了します")
        os._exit(1)

    def handler(signum: int, frame: Any) -> None:
        count[0] += 1
        if count[0] > 1:
            os._exit(130)
        log.info("停止しています…（止まらなければもう一度 Ctrl+C で強制終了）")
        loop.stop()
        t = threading.Timer(grace_s, force_exit)
        t.daemon = True
        t.start()

    signal.signal(signal.SIGINT, handler)
    signal.signal(signal.SIGTERM, handler)


def mock_dev_control(mock: Any, app: Any):
    def control(action: str, data: dict) -> None:
        button = str(data.get("button") or "")
        if action == "come":
            mock.presence.present = True
        elif action == "leave":
            mock.presence.present = False
        elif action == "coin":
            mock.coin.insert(100)
        elif action == "fake":
            mock.coin.insert("fake")
        elif action == "press" and button in ("1", "2", "3", "return"):
            mock.buttons.press(button)
        elif action == "jam" and button.isdigit():
            mock.dispenser.jammed.add(int(button))
        elif action == "unjam":
            # 詰まりを取り除き、管理画面の「異常解除」と同じ指令で販売停止を解く（残高はそのまま）
            mock.dispenser.jammed.clear()
            app.bus.publish(T.CORE_RESET, {"clear_balance": False})
        elif action == "say":
            app.voice.heard(str(data.get("text", ""))[:200])

    return control


def main() -> None:
    ap = argparse.ArgumentParser(description="自動販売機（検証機）")
    ap.add_argument("--config", default="config/vm.toml")
    ap.add_argument("--hal", choices=["rpi", "mock"], default="rpi")
    ap.add_argument("--mic", action="store_true", help="モックでもマイク入力を使う")
    ap.add_argument("--port", type=int, help="Web画面のポート（設定ファイルより優先）")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    load_dotenv()
    cfg = load_config(args.config)
    loop = EventLoop()
    bus = InMemoryBus(loop)
    mock = None
    if args.hal == "rpi":
        hw = rpi_hardware(cfg)
    else:
        from .hal.mock import MockHardware

        mock = MockHardware(loop)
        hw = Hardware(mock.coin, mock.ejector, mock.buttons, mock.motor, mock.drop_sensor, mock.presence)

    app = build_app(loop, bus, hw, cfg, make_tts(cfg), responder=make_responder(cfg))

    from .ui.web import WebService

    w = cfg.get("web", {})
    web = WebService(
        loop, bus, host=w.get("host", "0.0.0.0"), port=args.port or w.get("port", 8080),
        images_dir=w.get("images_dir", "config/images"), admin_password=os.environ.get("VM_ADMIN_PASSWORD"),
        coin_note=w.get("coin_note", "100円玉だけ使えます"),
        dev_control=mock_dev_control(mock, app) if mock else None,
    )
    app.start()
    web.start()
    mic = start_mic(cfg, loop, app) if (args.hal == "rpi" or args.mic) else None
    if mock:
        log.info("モックで起動しました。ブラウザで http://localhost:%d/dev を開いて操作できます", web.port)

    install_stop_handlers(loop)
    log.info("起動しました。Ctrl+C で停止します（Windows で止まらないときは Ctrl+Break）。")
    try:
        loop.run_forever()
    finally:
        if mic:
            mic.stop()
        web.stop()
        app.close()
        log.info("停止しました")


if __name__ == "__main__":
    main()
