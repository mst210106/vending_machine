"""音声認識（STT）.

``SpeechRecognizer`` を差し替えて事業者を切り替える。音声データは認識に使うだけで保存しない。
"""

from __future__ import annotations

import json
import logging
import os
import urllib.request
import uuid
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
