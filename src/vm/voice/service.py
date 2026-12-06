"""音声モジュール: 発話指令を TTS へ、音声認識の結果を ``vm/voice/heard`` へ.

マイク入力（``mic.MicListener``）の認識結果は ``heard()`` に渡される。
聞き取るのは接客中（core が idle 以外）だけ。音声データ・認識内容は保存しない。
"""

from __future__ import annotations

import logging

from ..bus import Bus, Message, topics as T
from .tts import TextToSpeech

log = logging.getLogger(__name__)


class VoiceService:
    def __init__(self, bus: Bus, tts: TextToSpeech) -> None:
        self._bus, self._tts = bus, tts
        self.listening = False
        bus.subscribe(T.SAY, self._on_say)
        bus.subscribe(T.CORE_STATE, self._on_state)

    def _on_state(self, msg: Message) -> None:
        self.listening = msg.payload["state"] != "idle"

    def is_speaking(self) -> bool:
        return self._tts.is_speaking()

    def _on_say(self, msg: Message) -> None:
        self._tts.speak(msg.payload["text"])

    def heard(self, text: str) -> None:
        """音声認識の結果（またはシミュレータの入力）を受け取る。"""
        text = text.strip()
        if not text:
            return
        if self._tts.is_speaking():
            return  # 自分の声を拾ったものとみなして捨てる（エコー対策）
        self._bus.publish(T.HEARD, {"text": text})
