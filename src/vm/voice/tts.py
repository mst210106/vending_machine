"""音声合成（TTS）."""

from __future__ import annotations

import logging
import queue
import subprocess
import tempfile
import threading
from abc import ABC, abstractmethod
from pathlib import Path

log = logging.getLogger(__name__)


class TextToSpeech(ABC):
    @abstractmethod
    def speak(self, text: str) -> None:
        """発話を依頼する（すぐ戻る）。"""

    def is_speaking(self) -> bool:
        return False


class RecordingTTS(TextToSpeech):
    """シミュレータ・テスト用: 発話内容を記録して表示する。"""

    def __init__(self, echo: bool = False) -> None:
        self.spoken: list[str] = []
        self._echo = echo

    def speak(self, text: str) -> None:
        self.spoken.append(text)
        if self._echo:
            print(f"  🔊 {text}")


class OpenJTalkTTS(TextToSpeech):
    """Open JTalk（ローカル・無料）で合成し aplay で再生する。発話は順番待ち。

    インストール: ``sudo apt install open-jtalk open-jtalk-mecab-naist-jdic hts-voice-nitech-jp-atr503-m001``
    """

    def __init__(
        self,
        dic: str = "/var/lib/mecab/dic/open-jtalk/naist-jdic",
        voice: str = "/usr/share/hts-voice/nitech-jp-atr503-m001/nitech_jp_atr503_m001.htsvoice",
        speed: float = 1.0,
    ) -> None:
        self._dic, self._voice, self._speed = dic, voice, speed
        self._q: queue.SimpleQueue[str] = queue.SimpleQueue()
        self._speaking = threading.Event()
        threading.Thread(target=self._worker, name="tts", daemon=True).start()

    def speak(self, text: str) -> None:
        self._q.put(text)

    def is_speaking(self) -> bool:
        return self._speaking.is_set()

    def _worker(self) -> None:
        while True:
            text = self._q.get()
            self._speaking.set()
            try:
                with tempfile.TemporaryDirectory() as d:
                    wav = Path(d) / "out.wav"
                    subprocess.run(
                        ["open_jtalk", "-x", self._dic, "-m", self._voice, "-r", str(self._speed), "-ow", str(wav)],
                        input=text.encode("utf-8"), check=True, timeout=20,
                    )
                    subprocess.run(["aplay", "-q", str(wav)], check=True, timeout=60)
            except Exception:
                log.exception("音声合成に失敗しました")
            finally:
                if self._q.empty():
                    self._speaking.clear()
