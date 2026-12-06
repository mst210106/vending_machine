"""MQTT バスの結合テスト（mosquitto と paho-mqtt があるときだけ実行）."""

import shutil
import socket
import subprocess
import time

import pytest

pytest.importorskip("paho.mqtt")
if not shutil.which("mosquitto"):
    pytest.skip("mosquitto がありません", allow_module_level=True)

from vm.bus import topics as T  # noqa: E402
from vm.bus.mqtt import MqttBus  # noqa: E402
from vm.runtime import EventLoop  # noqa: E402


@pytest.fixture
def broker():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen(["mosquitto", "-p", str(port)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.1).close()
            break
        except OSError:
            time.sleep(0.1)
    yield port
    proc.terminate()
    proc.wait()


def wait_for(loop, cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        loop.run_ready()
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_publish_subscribe_between_processes_style_buses(broker):
    loop_a, loop_b = EventLoop(virtual=True), EventLoop(virtual=True)
    a = MqttBus(loop_a, "127.0.0.1", broker)
    b = MqttBus(loop_b, "127.0.0.1", broker)
    got = []
    b.subscribe("vm/cash/#", got.append)
    time.sleep(0.3)
    a.publish(T.COIN_INSERTED, {"amount": 100})
    assert wait_for(loop_b, lambda: got)
    assert got[0].topic == T.COIN_INSERTED and got[0].payload == {"amount": 100, "v": 1}

    a.publish(T.CASH_STATUS, {"inventory": {"100": 3}, "change_available": True}, retain=True)
    time.sleep(0.3)
    late = []
    c = MqttBus(loop_b, "127.0.0.1", broker)
    c.subscribe(T.CASH_STATUS, late.append)
    assert wait_for(loop_b, lambda: late)
    assert late[0].retained and late[0].payload["inventory"] == {"100": 3}
    for bus in (a, b, c):
        bus.close()
