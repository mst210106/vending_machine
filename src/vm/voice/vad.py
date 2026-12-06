"""発話区間の切り出し（エネルギー方式の簡易 VAD・依存ライブラリなし）.

16bit モノラル PCM のフレーム（既定 30ms）を順に入れると、1発話分の PCM を返す。
周囲の騒音レベル（ノイズフロア）を学習し、それより十分大きい音が続いたら「話し始め」、
一定時間静かになったら「話し終わり」とみなす。

騒音レベルの学習:
- 接客していない間は ``observe()`` で周囲の音だけを聞いて学習する（換気扇などの定常音に慣れる）。
- 「発話」が最大長まで途切れない場合は定常的な騒音とみなして捨て、しきい値を引き上げる。
"""

from __future__ import annotations

import io
import math
import wave
from array import array
from collections import deque


def rms(frame: bytes) -> float:
    samples = array("h")
    samples.frombytes(frame[: len(frame) - len(frame) % 2])
    if not samples:
        return 0.0
    return math.sqrt(sum(s * s for s in samples) / len(samples))


def to_wav(pcm: bytes, sample_rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm)
    return buf.getvalue()


class UtteranceSegmenter:
    def __init__(
        self,
        frame_ms: int = 30,
        start_ratio: float = 3.0,  # ノイズフロアの何倍で「声」とみなすか
        min_rms: float = 300.0,  # これ未満は常に無音（静かな部屋での誤反応防止）
        start_frames: int = 3,  # 何フレーム続いたら話し始めとみなすか
        end_silence_ms: int = 700,
        min_speech_ms: int = 300,
        max_ms: int = 10_000,
        preroll_ms: int = 300,  # 話し始めの直前も含める（語頭の欠け防止）
        noise_alpha: float = 0.05,
    ) -> None:
        self.frame_ms = frame_ms
        self.start_ratio, self.min_rms, self.start_frames = start_ratio, min_rms, start_frames
        self.end_frames = max(1, end_silence_ms // frame_ms)
        self.min_frames = max(1, min_speech_ms // frame_ms)
        self.max_frames = max(1, max_ms // frame_ms)
        self.noise_alpha = noise_alpha
        self.noise_floor = min_rms / start_ratio
        self._pre: deque[bytes] = deque(maxlen=max(1, preroll_ms // frame_ms))
        self.reset()

    def reset(self) -> None:
        """途中の発話を捨てて待機に戻す（自分の声を拾わないよう TTS 中に呼ぶ）。"""
        self._in_speech = False
        self._loud_run = 0
        self._silence_run = 0
        self._voiced = 0
        self._buf: list[bytes] = []
        self._level_sum = 0.0
        self._pre.clear()

    @property
    def in_speech(self) -> bool:
        return self._in_speech

    def _threshold(self) -> float:
        return max(self.min_rms, self.noise_floor * self.start_ratio)

    def observe(self, frame: bytes) -> None:
        """発話検出はせず、周囲の騒音レベルだけを学習する（接客していない間に使う）。"""
        if self._in_speech:
            self.reset()
        self.noise_floor += self.noise_alpha * (rms(frame) - self.noise_floor)
        self.noise_floor = max(self.noise_floor, 1.0)

    def push(self, frame: bytes) -> bytes | None:
        level = rms(frame)
        loud = level >= self._threshold()
        if not self._in_speech:
            if loud:
                self._loud_run += 1
                self._pre.append(frame)
                if self._loud_run >= self.start_frames:
                    self._in_speech = True
                    self._buf = list(self._pre)
                    self._voiced = self._loud_run
                    self._silence_run = 0
                return None
            self._loud_run = 0
            self._pre.append(frame)
            self.noise_floor += self.noise_alpha * (level - self.noise_floor)
            return None

        self._buf.append(frame)
        self._level_sum += level
        if loud:
            self._voiced += 1
            self._silence_run = 0
        else:
            self._silence_run += 1
        if len(self._buf) >= self.max_frames:
            # 途切れない「発話」は定常的な騒音とみなして捨て、その音量に慣れる
            avg = self._level_sum / len(self._buf)
            self.reset()
            self.noise_floor = max(self.noise_floor, avg * 1.2 / self.start_ratio)  # しきい値 = 騒音の1.2倍
            return None
        if self._silence_run >= self.end_frames:
            pcm = b"".join(self._buf)
            voiced = self._voiced
            self.reset()
            if voiced >= self.min_frames:
                return pcm
        return None
