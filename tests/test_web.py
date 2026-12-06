"""タブレット表示・管理画面の HTTP テスト."""

import base64
import json
import shutil
import urllib.error
import urllib.request

import pytest

from vm.sim import ROOT, Simulator
from vm.ui.web import WebService

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
PW = "test-password-long"
AUTH = "Basic " + base64.b64encode(f"admin:{PW}".encode()).decode()


@pytest.fixture
def env(tmp_path):
    sim = Simulator(state_dir=tmp_path / "state")
    images = tmp_path / "images"
    shutil.copytree(ROOT / "config" / "images", images)
    web = WebService(sim.loop, sim.bus, host="127.0.0.1", port=0, images_dir=images, admin_password=PW)
    web.start()
    sim.step(1)
    yield sim, web, f"http://127.0.0.1:{web.port}"
    web.stop()
    sim.close()


def req(url, data=None, headers=None, method=None):
    r = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(r, timeout=5) as res:
            return res.status, res.headers, res.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


def admin_post(base, path, obj=None, raw=None, ctype="application/json", csrf=True):
    headers = {"Authorization": AUTH, "Content-Type": ctype}
    if csrf:
        headers["X-VM-Admin"] = "1"
    body = raw if raw is not None else json.dumps(obj).encode()
    return req(base + "/api/admin/" + path, body, headers, "POST")


def test_kiosk_page_and_public_state(env):
    sim, web, base = env
    code, headers, body = req(base + "/")
    assert code == 200 and "AI自動販売機" in body.decode()
    assert "Content-Security-Policy" in headers
    code, _, body = req(base + "/api/state")
    s = json.loads(body)
    assert [p["slot"] for p in s["products"]] == [1, 2, 3]
    assert "stock" not in s["products"][0]  # 公開側には在庫数を出さない
    assert s["state"]["state"] == "idle"


def test_state_follows_machine(env):
    sim, web, base = env
    sim.come()
    sim.coin(1)
    s = json.loads(req(base + "/api/state")[2])
    assert s["state"]["balance"] == 100
    assert s["subtitle"]  # 直近の発話が字幕に出る


def test_images_served_and_traversal_blocked(env):
    _, _, base = env
    assert req(base + "/images/gumball.svg")[0] == 200
    assert req(base + "/images/..%2Fproducts.json")[0] == 404
    assert req(base + "/images/missing.png")[0] == 404


def test_admin_requires_auth(env):
    _, _, base = env
    assert req(base + "/admin")[0] == 401
    bad = "Basic " + base64.b64encode(b"admin:wrong").decode()
    assert req(base + "/admin", headers={"Authorization": bad})[0] == 401
    assert req(base + "/admin", headers={"Authorization": AUTH})[0] == 200
    assert admin_post(base, "stock", {"slot": 1, "stock": 3}, csrf=False)[0] == 403


def test_admin_disabled_without_password(tmp_path):
    sim = Simulator(state_dir=tmp_path)
    web = WebService(sim.loop, sim.bus, host="127.0.0.1", port=0, images_dir=tmp_path, admin_password=None)
    web.start()
    try:
        assert req(f"http://127.0.0.1:{web.port}/admin")[0] == 403
    finally:
        web.stop()
        sim.close()


@pytest.mark.parametrize("pw", ["change-me", "short", ""])
def test_weak_admin_password_disables_admin(tmp_path, pw):
    from vm.ui.web import usable_password

    assert usable_password(pw) is None
    assert usable_password("a-long-enough-pass") == "a-long-enough-pass"


def test_bad_content_length(env):
    _, _, base = env
    import http.client

    host, port = base[len("http://"):].split(":")
    c = http.client.HTTPConnection(host, int(port), timeout=5)
    c.putrequest("POST", "/api/admin/stock")
    c.putheader("Authorization", AUTH)
    c.putheader("X-VM-Admin", "1")
    c.putheader("Content-Length", "-5")
    c.endheaders()
    assert c.getresponse().status == 400


def test_admin_update_product_persists(env):
    sim, _, base = env
    code, _, _ = admin_post(base, "product", {
        "slot": 1, "id": "gumball-red", "name": "いちごガム", "price": 200, "stock": 5,
        "description": "あまい", "keywords": "いちご、ガム", "image": "gumball.svg",
    })
    assert code == 200
    sim.step(1)
    p = sim.app.catalog.products()[0]
    assert (p["name"], p["price"], p["stock"], p["keywords"]) == ("いちごガム", 200, 5, ["いちご", "ガム"])
    saved = json.loads((sim.cfg and open(sim.cfg["products"], encoding="utf-8").read()))
    assert saved["products"][0]["name"] == "いちごガム"
    assert sim.app.core.products[1]["price"] == 200  # core にも反映


@pytest.mark.parametrize("bad", [
    {"slot": 1, "name": "x", "price": 150},       # 100円単位でない
    {"slot": 9, "name": "x", "price": 100},       # 存在しないスロット
    {"slot": 1, "name": "", "price": 100},        # 名前なし
    {"slot": 1, "name": "x", "price": 100, "image": "../../etc/passwd"},
    {"slot": 1, "name": "x", "price": 100, "image": "nothere.png"},
])
def test_admin_rejects_invalid_product(env, bad):
    _, _, base = env
    assert admin_post(base, "product", bad)[0] == 400


def test_admin_image_upload(env):
    _, web, base = env
    code, _, body = admin_post(base, "image?slot=2", raw=PNG, ctype="image/png")
    assert code == 200
    name = json.loads(body)["image"]
    assert name.startswith("slot2-") and (web.images_dir / name).is_file()
    assert admin_post(base, "image?slot=2", raw=b"<svg></svg>", ctype="image/svg+xml")[0] == 415
    assert admin_post(base, "image?slot=2", raw=b"not an image", ctype="image/png")[0] == 415


def test_admin_stock_cash_reset(env):
    sim, _, base = env
    assert admin_post(base, "stock", {"slot": 2, "stock": 0})[0] == 200
    assert admin_post(base, "cash", {"inventory": {"100": 25}})[0] == 200
    assert admin_post(base, "cash", {"inventory": {"100": -1}})[0] == 400
    assert admin_post(base, "reset", {"clear_balance": False})[0] == 200
    sim.step(1)
    assert sim.app.catalog.stock[2] == 0
    assert sim.app.cash.inventory[100] == 25
    s = json.loads(req(base + "/api/admin/state", headers={"Authorization": AUTH})[2])
    assert s["cash"] == {"100": 25}
    assert "sales_count" in s["stats"]


def test_sse_sends_snapshot(env):
    _, _, base = env
    with urllib.request.urlopen(base + "/api/events", timeout=5) as res:
        assert res.headers["Content-Type"].startswith("text/event-stream")
        line = res.readline().decode()
        assert line.startswith("data: ")
        assert json.loads(line[6:])["products"]


def test_dev_endpoints_absent_without_mock(env):
    _, _, base = env
    assert req(base + "/dev")[0] == 404
    assert req(base + "/api/dev/coin", b"{}", {"X-VM-Admin": "1"}, "POST")[0] == 404
