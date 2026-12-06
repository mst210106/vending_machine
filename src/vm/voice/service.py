"""音声モジュール: 発話指令を TTS へ、音声認識の結果を ``vm/voice/heard`` へ.

音声認識（クラウド STT）は次のステップで ``SpeechRecognizer`` として実装し、
認識結果を ``heard()`` に渡す。音声データは保存しない。
"""

from __future__ import annotations

import logging

from ..bus import Bus, Message, topics as T
from .tts import TextToSpeech

log = logging.getLogger(__name__)


class VoiceService:
    def __init__(self, bus: Bus, tts: TextToSpeech) -> None:
        self._bus, self._tts = bus, tts
        bus.subscribe(T.SAY, self._on_say)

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
