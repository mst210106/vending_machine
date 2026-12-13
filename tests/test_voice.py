"""音声入力: 発話区間の切り出しと音声認識 API の呼び出し."""

import json
import math
import threading
from array import array
from http.server import BaseHTTPRequestHandler, HTTPServer

import base64

from vm.main import catalog_phrases, make_recognizer
from vm.voice.stt import GoogleSpeechRecognizer, WhisperApiRecognizer
from vm.voice.vad import UtteranceSegmenter, rms, to_wav

RATE = 16000
FRAME = RATE * 30 // 1000  # 30ms


def frames(amplitude, ms, freq=440):
    out = []
    for f in range(ms // 30):
        a = array("h", (int(amplitude * math.sin(2 * math.pi * freq * (f * FRAME + i) / RATE)) for i in range(FRAME)))
        out.append(a.tobytes())
    return out


def run(seg, chunks):
    return [u for u in (seg.push(c) for c in chunks) if u is not None]


def test_rms():
    assert rms(b"") == 0
    assert 2000 < rms(frames(3000, 30)[0]) < 2200


def test_detects_one_utterance():
    seg = UtteranceSegmenter()
    utts = run(seg, frames(50, 1000) + frames(3000, 600) + frames(50, 1000))
    assert len(utts) == 1
    assert len(utts[0]) >= 600 * RATE * 2 // 1000  # 発話の長さ以上（語頭の余白込み）


def test_ignores_short_click_and_quiet_noise():
    seg = UtteranceSegmenter()
    assert run(seg, frames(50, 500) + frames(3000, 90) + frames(50, 1500)) == []
    assert run(seg, frames(200, 3000)) == []


def test_adapts_to_noisy_room_while_idle():
    seg = UtteranceSegmenter()
    for f in frames(800, 3000):  # 接客していない間に周囲の騒音を学習
        seg.observe(f)
    assert run(seg, frames(1000, 600) + frames(800, 1000)) == []  # 少し大きいだけでは反応しない
    assert len(run(seg, frames(6000, 600) + frames(800, 1000))) == 1


def test_sustained_noise_is_discarded_and_learned():
    seg = UtteranceSegmenter(max_ms=3000)
    assert run(seg, frames(800, 4000)) == []  # 途切れない音は発話として送らない
    assert run(seg, frames(800, 3000)) == []  # 以後は騒音として扱う
    assert len(run(seg, frames(6000, 600) + frames(800, 1000))) == 1


def test_reset_discards_partial():
    seg = UtteranceSegmenter()
    run(seg, frames(50, 300) + frames(3000, 300))
    assert seg.in_speech
    seg.reset()
    assert run(seg, frames(50, 1000)) == []


def test_wav_header():
    wav = to_wav(b"\x00\x00" * 160)
    assert wav[:4] == b"RIFF" and wav[8:12] == b"WAVE"


def test_whisper_api_request(monkeypatch):
    seen = {}

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            seen["path"] = self.path
            seen["auth"] = self.headers.get("Authorization")
            seen["body"] = self.rfile.read(int(self.headers["Content-Length"]))
            body = json.dumps({"text": " こんにちは "}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.handle_request, daemon=True).start()
    monkeypatch.setenv("TEST_STT_KEY", "k123")
    rec = WhisperApiRecognizer(f"http://127.0.0.1:{srv.server_address[1]}/v1", "whisper-1", api_key_env="TEST_STT_KEY")
    text = rec.transcribe(to_wav(b"\x00\x00" * 1600))
    srv.server_close()
    assert text == "こんにちは"
    assert seen["path"] == "/v1/audio/transcriptions"
    assert seen["auth"] == "Bearer k123"
    assert b'name="model"\r\n\r\nwhisper-1' in seen["body"]
    assert b'name="language"\r\n\r\nja' in seen["body"]
    assert b"RIFF" in seen["body"]


def test_google_stt_request(monkeypatch):
    seen = {}

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            seen["path"] = self.path
            seen["key"] = self.headers.get("X-Goog-Api-Key")
            seen["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            body = json.dumps({"results": [
                {"alternatives": [{"transcript": "ガムを", "confidence": 0.9}, {"transcript": "神を"}]},
                {"alternatives": [{"transcript": "ください"}]},
            ]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.handle_request, daemon=True).start()
    monkeypatch.setenv("TEST_G_KEY", "g456")
    pcm = b"\x01\x00" * 1600
    rec = GoogleSpeechRecognizer(
        api_key_env="TEST_G_KEY", endpoint=f"http://127.0.0.1:{srv.server_address[1]}/v1/speech:recognize",
        phrases=["ガムボール"],
    )
    text = rec.transcribe(to_wav(pcm))
    srv.server_close()
    assert text == "ガムをください"
    assert seen["path"] == "/v1/speech:recognize"  # キーは URL に載せない
    assert seen["key"] == "g456"
    cfg = seen["body"]["config"]
    assert cfg["encoding"] == "LINEAR16" and cfg["sampleRateHertz"] == 16000 and cfg["languageCode"] == "ja-JP"
    assert "model" not in cfg
    assert cfg["speechContexts"] == [{"phrases": ["ガムボール"]}]
    assert base64.b64decode(seen["body"]["audio"]["content"]) == pcm  # WAV ヘッダは外して送る


def test_google_stt_build_request():
    rec = GoogleSpeechRecognizer(api_key_env="NO_SUCH_KEY")
    req = rec.build_request(to_wav(b"\x00\x00" * 160))
    assert req["config"]["sampleRateHertz"] == 16000


def test_make_recognizer_selects_engine(monkeypatch):
    monkeypatch.delenv("GOOGLE_STT_API_KEY", raising=False)
    assert make_recognizer({"engine": "google"}) is None  # キーなしなら音声入力は無効
    monkeypatch.setenv("GOOGLE_STT_API_KEY", "x")
    rec = make_recognizer({"engine": "google", "phrases": ["おすすめ"]}, ["ガムボール"])
    assert isinstance(rec, GoogleSpeechRecognizer)
    assert rec._config["speechContexts"] == [{"phrases": ["おすすめ", "ガムボール"]}]
    assert make_recognizer({"engine": "none"}) is None


def test_catalog_phrases():
    prods = [{"name": "ガムボール", "keywords": ["ガム", "赤"]}, {"name": "ビー玉", "keywords": ["ガム"]}]
    assert catalog_phrases(prods) == ["ガムボール", "ガム", "赤", "ビー玉"]


def test_dev_unjam_clears_jam_and_resets_core():
    from types import SimpleNamespace

    from vm.bus import topics as T
    from vm.main import mock_dev_control

    sent = []
    mock = SimpleNamespace(dispenser=SimpleNamespace(jammed=set()))
    app = SimpleNamespace(bus=SimpleNamespace(publish=lambda t, p: sent.append((t, p))))
    control = mock_dev_control(mock, app)
    control("jam", {"button": "1"})
    assert mock.dispenser.jammed == {1}
    control("unjam", {})
    assert mock.dispenser.jammed == set()
    assert sent == [(T.CORE_RESET, {"clear_balance": False})]
