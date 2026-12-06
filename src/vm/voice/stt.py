"""音声認識（STT）.

``SpeechRecognizer`` を差し替えて事業者を切り替える。音声データは認識に使うだけで保存しない。
"""

from __future__ import annotations

import base64
import io
import json
import logging
import os
import urllib.request
import uuid
import wave
from abc import ABC, abstractmethod

log = logging.getLogger(__name__)


class SpeechRecognizer(ABC):
    @abstractmethod
    def transcribe(self, wav: bytes) -> str:
        """WAV（16kHz・モノラル）を文字にする。失敗時は例外。"""


class WhisperApiRecognizer(SpeechRecognizer):
    """``/v1/audio/transcriptions`` 形式の音声認識 API（Whisper 互換）.

    クラウドの音声認識サービスのほか、ローカルの whisper.cpp サーバも同じ形式で使える。
    API キーは環境変数（既定 ``STT_API_KEY``）から読む。
    """

    def __init__(self, base_url: str, model: str, api_key_env: str = "STT_API_KEY", language: str = "ja", timeout: float = 15.0) -> None:
        self._url = base_url.rstrip("/") + "/audio/transcriptions"
        self._model, self._language, self._timeout = model, language, timeout
        self._api_key = os.environ.get(api_key_env, "")

    def transcribe(self, wav: bytes) -> str:
        boundary = uuid.uuid4().hex
        fields = {"model": self._model, "language": self._language, "response_format": "json"}
        body = bytearray()
        for k, v in fields.items():
            body += f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
        body += (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"speech.wav\"\r\n"
            "Content-Type: audio/wav\r\n\r\n"
        ).encode() + wav + f"\r\n--{boundary}--\r\n".encode()
        req = urllib.request.Request(self._url, data=bytes(body), method="POST")
        req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
        if self._api_key:
            req.add_header("Authorization", f"Bearer {self._api_key}")
        with urllib.request.urlopen(req, timeout=self._timeout) as res:
            data = json.loads(res.read().decode("utf-8"))
        return str(data.get("text", "")).strip()


class GoogleSpeechRecognizer(SpeechRecognizer):
    """Google Cloud Speech-to-Text v1 の同期認識（``speech:recognize``）.

    WAV からヘッダを外した 16bit PCM を ``LINEAR16`` として送る。1回の発話は数秒なので同期認識で足りる
    （同期認識の上限は約1分）。API キーは環境変数（既定 ``GOOGLE_STT_API_KEY``）から読み、
    URL に載せずヘッダ ``X-Goog-Api-Key`` で送る（プロキシやログに残さないため）。
    """

    DEFAULT_ENDPOINT = "https://speech.googleapis.com/v1/speech:recognize"

    def __init__(
        self,
        api_key_env: str = "GOOGLE_STT_API_KEY",
        language_code: str = "ja-JP",
        model: str = "",
        endpoint: str = DEFAULT_ENDPOINT,
        phrases: list[str] | None = None,
        timeout: float = 15.0,
    ) -> None:
        self._url, self._timeout = endpoint, timeout
        self._api_key = os.environ.get(api_key_env, "")
        cfg: dict = {"encoding": "LINEAR16", "languageCode": language_code, "audioChannelCount": 1}
        if model:
            cfg["model"] = model
        if phrases:  # 商品名などを認識しやすくするヒント
            cfg["speechContexts"] = [{"phrases": list(phrases)}]
        self._config = cfg

    def build_request(self, wav: bytes) -> dict:
        with wave.open(io.BytesIO(wav), "rb") as w:
            if w.getsampwidth() != 2 or w.getnchannels() != 1:
                raise ValueError("16bit モノラルの WAV が必要です")
            rate, pcm = w.getframerate(), w.readframes(w.getnframes())
        config = dict(self._config, sampleRateHertz=rate)
        return {"config": config, "audio": {"content": base64.b64encode(pcm).decode("ascii")}}

    def transcribe(self, wav: bytes) -> str:
        body = json.dumps(self.build_request(wav)).encode("utf-8")
        req = urllib.request.Request(self._url, data=body, method="POST")
        req.add_header("Content-Type", "application/json; charset=utf-8")
        if self._api_key:
            req.add_header("X-Goog-Api-Key", self._api_key)
        with urllib.request.urlopen(req, timeout=self._timeout) as res:
            data = json.loads(res.read().decode("utf-8"))
        parts = []
        for r in data.get("results", []):
            alts = r.get("alternatives") or []
            if alts:
                parts.append(str(alts[0].get("transcript", "")))
        return "".join(parts).strip()
