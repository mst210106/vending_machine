"""MQTT バス（モジュールを別プロセスで動かす場合）.

依存: ``paho-mqtt>=2``、ブローカ: Mosquitto（``sudo apt install mosquitto``）。
"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any

from ..runtime import EventLoop
from .base import Bus, Handler, Message, topic_matches
from .contracts import ContractError, validate

log = logging.getLogger(__name__)


class MqttBus(Bus):
    def __init__(self, loop: EventLoop, host: str = "localhost", port: int = 1883, client_id: str | None = None) -> None:
        import paho.mqtt.client as mqtt  # 必要なときだけ読み込む

        self._loop = loop
        self._subs: list[tuple[str, Handler]] = []
        self._client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id or f"vm-{uuid.uuid4().hex[:8]}")
        self._client.on_connect = self._on_connect
        self._client.on_message = self._on_message
        self._client.connect(host, port)
        self._client.loop_start()

    def close(self) -> None:
        self._client.loop_stop()
        self._client.disconnect()

    def publish(self, topic: str, payload: dict[str, Any] | None = None, *, retain: bool = False) -> None:
        data = validate(topic, payload)
        self._client.publish(topic, json.dumps(data, ensure_ascii=False), qos=1, retain=retain)

    def subscribe(self, pattern: str, handler: Handler) -> None:
        self._subs.append((pattern, handler))
        self._client.subscribe(pattern, qos=1)

    # paho のスレッドから呼ばれる → イベントループへ渡す
    def _on_connect(self, client, userdata, flags, reason_code, properties) -> None:  # noqa: ANN001
        for pattern, _ in self._subs:  # 再接続時に購読し直す
            client.subscribe(pattern, qos=1)

    def _on_message(self, client, userdata, mqtt_msg) -> None:  # noqa: ANN001
        try:
            data = validate(mqtt_msg.topic, json.loads(mqtt_msg.payload))
        except (ContractError, json.JSONDecodeError) as exc:
            log.warning("契約違反のメッセージを破棄しました: %s (%s)", mqtt_msg.topic, exc)
            return
        msg = Message(mqtt_msg.topic, data, retained=bool(mqtt_msg.retain))
        for pattern, handler in list(self._subs):
            if topic_matches(pattern, mqtt_msg.topic):
                self._loop.call_soon(handler, msg)
