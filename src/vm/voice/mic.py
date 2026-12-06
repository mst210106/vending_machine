"""マイク入力 → 発話区間の切り出し → 音声認識 → VoiceService.heard().

録音には ALSA の ``arecord``（Raspberry Pi OS 標準）を使い、追加ライブラリを不要にしている。
接客中（core が idle 以外）だけ聞き取り、TTS 再生中とその直後は自分の声を拾わないよう捨てる。
接客していない間の音は認識に送らず、周囲の騒音レベルの学習にだけ使う（保存・送信しない）。
"""

from __future__ import annotations

import logging
import queue
import subprocess
import threading
import time
from typing import Callable

from ..runtime import EventLoop
from .stt import SpeechRecognizer
from .vad import UtteranceSegmenter, to_wav

log = logging.getLogger(__name__)


class MicListener:
    def __init__(
        self,
        loop: EventLoop,
        recognizer: SpeechRecognizer,
        on_text: Callable[[str], None],
        is_listening: Callable[[], bool],
        is_speaking: Callable[[], bool],
        device: str = "default",
        sample_rate: int = 16000,
        frame_ms: int = 30,
        echo_tail_s: float = 0.5,
        segmenter: UtteranceSegmenter | None = None,
    ) -> None:
        self._loop, self._recognizer, self._on_text = loop, recognizer, on_text
        self._is_listening, self._is_speaking = is_listening, is_speaking
        self._device, self._rate, self._frame_ms = device, sample_rate, frame_ms
        self._frame_bytes = sample_rate * frame_ms // 1000 * 2
        self._echo_tail = echo_tail_s
        self._seg = segmenter or UtteranceSegmenter(frame_ms=frame_ms)
        self._jobs: queue.Queue[bytes] = queue.Queue(maxsize=2)
        self._stop = threading.Event()
        self._proc: subprocess.Popen | None = None

    def start(self) -> None:
        threading.Thread(target=self._capture, name="mic", daemon=True).start()
        threading.Thread(target=self._recognize, name="stt", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
        if self._proc:
            self._proc.terminate()

    def _capture(self) -> None:
        cmd = ["arecord", "-q", "-D", self._device, "-f", "S16_LE", "-r", str(self._rate), "-c", "1", "-t", "raw"]
        while not self._stop.is_set():
            try:
                self._proc = subprocess.Popen(cmd, stdout=subprocess.PIPE)
            except FileNotFoundError:
                log.error("arecord が見つかりません（sudo apt install alsa-utils）。音声入力を停止します")
                return
            last_speaking = 0.0
            assert self._proc.stdout is not None
            while not self._stop.is_set():
                frame = self._proc.stdout.read(self._frame_bytes)
                if len(frame) < self._frame_bytes:
                    break  # 録音デバイスが切れた → 作り直す
                now = time.monotonic()
                if self._is_speaking():
                    last_speaking = now
                if now - last_speaking < self._echo_tail:
                    if self._seg.in_speech:
                        self._seg.reset()  # 自分の声は聞かない
                    continue
                if not self._is_listening():
                    self._seg.observe(frame)  # 接客していない間は周囲の騒音レベルだけ学習する
                    continue
                pcm = self._seg.push(frame)
                if pcm is not None:
                    try:
                        self._jobs.put_nowait(pcm)
                    except queue.Full:
                        log.warning("音声認識が追いつかないため発話を1件捨てました")
            self._proc.terminate()
            if not self._stop.is_set():
                log.warning("録音が途切れました。1秒後に再開します")
                time.sleep(1.0)

    def _recognize(self) -> None:
        while not self._stop.is_set():
            pcm = self._jobs.get()
            t0 = time.monotonic()
            try:
                text = self._recognizer.transcribe(to_wav(pcm, self._rate))
            except Exception:
                log.exception("音声認識に失敗しました")
                continue
            log.info("音声認識 %.2f 秒", time.monotonic() - t0)  # 認識内容はログに残さない
            if text:
                self._loop.call_soon(self._on_text, text)
