"""全モジュールの組み立て（単一プロセス運用）."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .bus import Bus
from .catalog.service import CatalogService
from .config import int_keys
from .core.machine import CoreService
from .core.store import CoreStore
from .dialog.responders import Responder, RuleBasedResponder
from .dialog.service import DialogService
from .dispenser.service import DispenserService
from .hal.interfaces import ButtonPanel, CoinEjector, CoinInput, DispenseMotor, DropSensor, PresenceSensor
from .payment.cash.service import CashConfig, CashService
from .runtime import EventLoop
from .ui.buttons import ButtonService
from .vision.service import VisionService
from .voice.service import VoiceService
from .voice.tts import TextToSpeech


@dataclass
class Hardware:
    coin: CoinInput
    ejector: CoinEjector
    buttons: ButtonPanel
    motor: DispenseMotor
    drop_sensor: DropSensor
    presence: PresenceSensor


@dataclass
class App:
    loop: EventLoop
    bus: Bus
    core: CoreService
    cash: CashService
    catalog: CatalogService
    dispenser: DispenserService
    buttons: ButtonService
    vision: VisionService
    voice: VoiceService
    dialog: DialogService
    store: CoreStore

    def start(self) -> None:
        self.vision.start()

    def close(self) -> None:
        self.vision.stop()
        self.store.close()


def build_app(
    loop: EventLoop,
    bus: Bus,
    hw: Hardware,
    cfg: dict[str, Any],
    tts: TextToSpeech,
    responder: Responder | None = None,
    hour_fn: Callable[[], int] | None = None,
) -> App:
    state_dir = Path(cfg.get("state_dir", "var"))
    c = cfg.get("cash", {})
    cash_cfg = CashConfig(
        pulses_to_value={int(k): int(v) for k, v in c.get("pulses_to_value", {"1": 100}).items()},
        pulse_gap_s=c.get("pulse_gap_s", 0.15),
        initial_inventory={int(k): int(v) for k, v in c.get("initial_inventory", {"100": 10}).items()},
        eject_push_s=c.get("eject_push_s", 0.35),
        eject_retract_s=c.get("eject_retract_s", 0.35),
        accepted_coins_to_tube=c.get("accepted_coins_to_tube", False),
    )
    # 配信元（catalog・cash）を先に作り、retained メッセージを core が受け取れるようにする
    catalog = CatalogService(bus, cfg.get("products", "config/products.json"), state_dir / "catalog_stock.json")
    cash = CashService(loop, bus, hw.coin, hw.ejector, cash_cfg, state_dir / "cash.json")
    slots = [p["slot"] for p in catalog.products()]
    dispenser = DispenserService(loop, bus, hw.motor, hw.drop_sensor, slots, cfg.get("dispenser", {}).get("timeout_s", 3.0))
    buttons = ButtonService(loop, bus, hw.buttons)
    store = CoreStore(state_dir / "core.sqlite3")
    core = CoreService(loop, bus, store, **({"hour_fn": hour_fn} if hour_fn else {}))
    v = cfg.get("vision", {})
    vision = VisionService(loop, bus, hw.presence, v.get("interval_s", 0.5), v.get("enter_frames", 2), v.get("leave_s", 5.0))
    voice = VoiceService(bus, tts)
    dialog = DialogService(loop, bus, responder or RuleBasedResponder(), fallback=RuleBasedResponder())
    return App(loop, bus, core, cash, catalog, dispenser, buttons, vision, voice, dialog, store)


__all__ = ["App", "Hardware", "build_app", "int_keys"]
