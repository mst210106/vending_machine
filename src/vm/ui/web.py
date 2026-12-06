"""Web 画面: タブレット用の商品表示（/）と管理画面（/admin）.

- 標準ライブラリだけで動く（追加インストール不要）。
- タブレットはブラウザで ``http://<PiのIP>:8080/`` を開く。状態は Server-Sent Events で即時反映。
- 管理画面は Basic 認証（ユーザー名 admin、パスワードは環境変数 ``VM_ADMIN_PASSWORD``・12文字以上）。
  未設定・弱い値なら無効。HTTP（暗号化なし）なので、信頼できる家庭内 LAN だけで使い、
  公衆・共用 Wi-Fi やインターネットには出さないこと。
- 管理操作はバスへの命令メッセージとして送るだけで、他モジュールのデータを直接書き換えない。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlsplit

from ..bus import Bus, ContractError, Message, topics as T, validate
from ..common.products import IMAGE_RE, ProductError, validate_product
from ..runtime import EventLoop

log = logging.getLogger(__name__)

MAX_BODY = 6 * 1024 * 1024
IMAGE_TYPES = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
CONTENT_TYPES = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp", "svg": "image/svg+xml"}
CSP = "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; connect-src 'self'"

DevControl = Callable[[str, dict[str, Any]], None]

WEAK_PASSWORDS = {"change-me", "password", "admin", "12345678", "123456789012"}
MIN_PASSWORD_LEN = 12


def usable_password(pw: str | None) -> str | None:
    """弱いパスワードでは管理画面を有効にしない。"""
    if not pw:
        return None
    if len(pw) < MIN_PASSWORD_LEN or pw.lower() in WEAK_PASSWORDS:
        log.warning("VM_ADMIN_PASSWORD が弱いため管理画面を無効にしました（%d文字以上の推測されにくい値にしてください）", MIN_PASSWORD_LEN)
        return None
    return pw


def _static(name: str) -> bytes:
    return resources.files("vm.ui").joinpath("static", name).read_bytes()


def _image_ext(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


class WebService:
    def __init__(
        self,
        loop: EventLoop,
        bus: Bus,
        host: str = "0.0.0.0",
        port: int = 8080,
        images_dir: str | Path = "config/images",
        admin_password: str | None = None,
        coin_note: str = "100円玉だけ使えます",
        dev_control: DevControl | None = None,
    ) -> None:
        self._loop, self._bus = loop, bus
        self.host, self.port = host, port
        self.images_dir = Path(images_dir)
        self.admin_password = usable_password(admin_password)
        self.dev_control = dev_control
        self._cond = threading.Condition(threading.RLock())
        self._version = 0
        self._closing = False
        self._snap: dict[str, Any] = {
            "products": [], "price_unit": 100, "coin_note": coin_note,
            "state": {"state": "idle", "balance": 0, "selected": None, "unavailable": [], "change_available": True},
            "cash": {}, "stats": {}, "subtitle": "", "subtitle_seq": 0,
        }
        self._httpd: ThreadingHTTPServer | None = None
        bus.subscribe(T.PRODUCTS, self._on_products)
        bus.subscribe(T.CORE_STATE, lambda m: self._update(state=dict(m.payload)))
        bus.subscribe(T.CASH_STATUS, lambda m: self._update(cash=dict(m.payload["inventory"])))
        bus.subscribe(T.CORE_STATS, lambda m: self._update(stats=dict(m.payload)))
        bus.subscribe(T.SAY, self._on_say)

    # ---- バスからの更新（ループのスレッド） ------------------------------
    def _update(self, **kw: Any) -> None:
        with self._cond:
            self._snap.update(kw)
            self._version += 1
            self._cond.notify_all()

    def _on_products(self, msg: Message) -> None:
        self._update(products=list(msg.payload["products"]), price_unit=msg.payload.get("price_unit", 100))

    def _on_say(self, msg: Message) -> None:
        with self._cond:
            self._update(subtitle=msg.payload["text"], subtitle_seq=self._snap["subtitle_seq"] + 1)

    # ---- スナップショット（HTTP のスレッド） ------------------------------
    def public_snapshot(self) -> dict[str, Any]:
        with self._cond:
            s = self._snap
            st = s["state"]
            return {
                "products": [
                    {k: p.get(k) for k in ("slot", "name", "price", "available", "image", "description")}
                    for p in s["products"]
                ],
                "state": {k: st.get(k) for k in ("state", "balance", "selected", "unavailable", "change_available")},
                "coin_note": s["coin_note"], "subtitle": s["subtitle"], "subtitle_seq": s["subtitle_seq"],
                "dev": self.dev_control is not None,
            }

    def admin_snapshot(self) -> dict[str, Any]:
        with self._cond:
            s = self._snap
            return {
                "products": s["products"], "price_unit": s["price_unit"], "state": s["state"],
                "cash": s["cash"], "stats": s["stats"],
            }

    def wait_change(self, last: int, timeout: float) -> tuple[int, bool]:
        with self._cond:
            self._cond.wait_for(lambda: self._version != last or self._closing, timeout=timeout)
            return self._version, self._closing

    # ---- 命令の送信 ----------------------------------------------------
    def send(self, topic: str, payload: dict[str, Any]) -> None:
        validate(topic, payload)  # 契約違反はここで 400 にする
        self._loop.call_soon(self._bus.publish, topic, payload)

    def product_slots(self) -> set[int]:
        with self._cond:
            return {p["slot"] for p in self._snap["products"]}

    # ---- サーバ ---------------------------------------------------------
    def start(self) -> None:
        self._httpd = ThreadingHTTPServer((self.host, self.port), _make_handler(self))
        self._httpd.daemon_threads = True
        self.port = self._httpd.server_address[1]
        threading.Thread(target=self._httpd.serve_forever, name="web", daemon=True).start()
        log.info("Web画面: http://%s:%d/ （管理画面 /admin%s）", self.host, self.port, "" if self.admin_password else " は無効")

    def stop(self) -> None:
        with self._cond:
            self._closing = True
            self._cond.notify_all()
        if self._httpd:
            self._httpd.shutdown()
            self._httpd.server_close()


def _make_handler(svc: WebService) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "vm-web"
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args: Any) -> None:
            log.debug("web: " + fmt, *args)

        # ---- 応答 ----
        def _send(self, code: int, body: bytes, ctype: str, extra: dict[str, str] | None = None) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, code: int, obj: Any) -> None:
            self._send(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8", {"Cache-Control": "no-store"})

        def _html(self, name: str) -> None:
            self._send(200, _static(name), "text/html; charset=utf-8", {"Content-Security-Policy": CSP, "Cache-Control": "no-store"})

        def _error(self, code: int, message: str) -> None:
            self._json(code, {"ok": False, "error": message})

        # ---- 認証 ----
        def _admin_ok(self) -> bool:
            if not svc.admin_password:
                self._error(403, "管理画面は無効です（VM_ADMIN_PASSWORD が未設定、または弱すぎます）")
                return False
            header = self.headers.get("Authorization", "")
            if header.startswith("Basic "):
                try:
                    user, _, pw = base64.b64decode(header[6:]).decode("utf-8").partition(":")
                except Exception:
                    user, pw = "", ""
                if hmac.compare_digest(user.encode(), b"admin") & hmac.compare_digest(pw.encode(), svc.admin_password.encode()):
                    return True
            self._send(401, "認証が必要です".encode(), "text/plain; charset=utf-8", {"WWW-Authenticate": 'Basic realm="vm-admin", charset="UTF-8"'})
            return False

        def _csrf_ok(self) -> bool:
            # 管理・開発用の POST は独自ヘッダ必須（他サイトからのフォーム送信を防ぐ）
            if self.headers.get("X-VM-Admin") != "1":
                self._error(403, "不正な要求です")
                return False
            return True

        def _body(self) -> bytes | None:
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if length < 0:
                self._error(400, "Content-Length が不正です")
                return None
            if length > MAX_BODY:
                self._error(413, "データが大きすぎます")
                return None
            return self.rfile.read(length)

        def _json_body(self) -> dict[str, Any] | None:
            raw = self._body()
            if raw is None:
                return None
            try:
                data = json.loads(raw or b"{}")
            except json.JSONDecodeError:
                self._error(400, "JSON が不正です")
                return None
            if not isinstance(data, dict):
                self._error(400, "JSON が不正です")
                return None
            return data

        # ---- GET ----
        def do_GET(self) -> None:  # noqa: N802
            path = urlsplit(self.path).path
            if path == "/":
                self._html("kiosk.html")
            elif path == "/manifest.webmanifest":
                self._send(200, _static("manifest.webmanifest"), "application/manifest+json")
            elif path == "/admin":
                if self._admin_ok():
                    self._html("admin.html")
            elif path == "/dev":
                if svc.dev_control is None:
                    self._error(404, "見つかりません")
                else:
                    self._html("dev.html")
            elif path == "/api/state":
                self._json(200, svc.public_snapshot())
            elif path == "/api/events":
                self._events()
            elif path == "/api/admin/state":
                if self._admin_ok():
                    self._json(200, svc.admin_snapshot())
            elif path.startswith("/images/"):
                self._image(path[len("/images/"):])
            else:
                self._error(404, "見つかりません")

        def _image(self, name: str) -> None:
            if not IMAGE_RE.match(name):
                self._error(404, "見つかりません")
                return
            f = svc.images_dir / name
            if not f.is_file():
                self._error(404, "見つかりません")
                return
            ext = name.rsplit(".", 1)[1].lower()
            self._send(200, f.read_bytes(), CONTENT_TYPES[ext], {"Cache-Control": "max-age=3600", "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"})

        def _events(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            last = -1
            try:
                while True:
                    version, closing = svc.wait_change(last, timeout=15.0)
                    if closing:
                        return
                    if version != last:
                        last = version
                        data = json.dumps(svc.public_snapshot(), ensure_ascii=False)
                        self.wfile.write(f"data: {data}\n\n".encode())
                    else:
                        self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                return

        # ---- POST ----
        def do_POST(self) -> None:  # noqa: N802
            url = urlsplit(self.path)
            path = url.path
            if path.startswith("/api/admin/"):
                if not (self._admin_ok() and self._csrf_ok()):
                    return
                self._admin_post(path[len("/api/admin/"):], parse_qs(url.query))
            elif path.startswith("/api/dev/"):
                if svc.dev_control is None:
                    self._error(404, "見つかりません")
                    return
                if not self._csrf_ok():
                    return
                data = self._json_body()
                if data is None:
                    return
                action = path[len("/api/dev/"):]
                svc._loop.call_soon(svc.dev_control, action, data)
                self._json(200, {"ok": True})
            else:
                self._error(404, "見つかりません")

        def _admin_post(self, action: str, query: dict[str, list[str]]) -> None:
            if action == "image":
                self._upload_image(query)
                return
            data = self._json_body()
            if data is None:
                return
            try:
                if action == "product":
                    product = validate_product(data, svc.admin_snapshot()["price_unit"])
                    if product["slot"] not in svc.product_slots():
                        raise ProductError("存在しないスロットです")
                    if product["image"] and not (svc.images_dir / product["image"]).is_file():
                        raise ProductError("画像が見つかりません")
                    svc.send(T.CATALOG_UPSERT, {"product": product})
                elif action == "stock":
                    slot, stock = data.get("slot"), data.get("stock")
                    if slot not in svc.product_slots() or not isinstance(stock, int) or not 0 <= stock <= 999:
                        raise ProductError("在庫の値が不正です")
                    svc.send(T.CATALOG_SET_STOCK, {"slot": slot, "stock": stock})
                elif action == "cash":
                    inv = data.get("inventory", {})
                    if not isinstance(inv, dict) or not all(
                        str(k).isdigit() and isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 500 for k, v in inv.items()
                    ):
                        raise ProductError("釣銭の枚数が不正です")
                    svc.send(T.CASH_SET_INVENTORY, {"inventory": {str(k): v for k, v in inv.items()}})
                elif action == "reset":
                    svc.send(T.CORE_RESET, {"clear_balance": bool(data.get("clear_balance", False))})
                else:
                    self._error(404, "見つかりません")
                    return
            except (ProductError, ContractError) as exc:
                self._error(400, str(exc))
                return
            self._json(200, {"ok": True})

        def _upload_image(self, query: dict[str, list[str]]) -> None:
            try:
                slot = int(query.get("slot", ["0"])[0])
            except ValueError:
                slot = 0
            if slot not in svc.product_slots():
                self._error(400, "スロットが不正です")
                return
            if self.headers.get("Content-Type", "").split(";")[0].strip() not in IMAGE_TYPES:
                self._error(415, "PNG・JPEG・WebP の画像を選んでください")
                return
            data = self._body()
            if data is None:
                return
            ext = _image_ext(data)
            if ext is None:
                self._error(415, "画像の形式を認識できません")
                return
            name = f"slot{slot}-{hashlib.sha256(data).hexdigest()[:12]}.{ext}"
            svc.images_dir.mkdir(parents=True, exist_ok=True)
            (svc.images_dir / name).write_bytes(data)
            self._json(200, {"ok": True, "image": name})

    return Handler
