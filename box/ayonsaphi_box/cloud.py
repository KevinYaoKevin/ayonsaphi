"""Cloud uplink over MQTT.

Backends (selected with `cloud.backend` in the config):

* ``local``        - plain MQTT to a Mosquitto broker (tests, demo, LAN).
* ``mqtt``         - any TLS MQTT broker with client certificates (e.g. AWS IoT Core,
                     used for the first prototype).
* ``huawei_iotda`` - Huawei Cloud IoT Device Access (IoTDA). Connection follows the
                     IoTDA device API: ClientId = {device_id}_0_0_{YYYYMMDDHH},
                     Username = device_id, Password = HMAC-SHA256(key=timestamp, msg=secret);
                     properties go to ``$oc/devices/{device_id}/sys/properties/report``.
* ``none``         - keep everything local.

The box never blocks on the network: when publishing fails the message goes
to the offline queue and is replayed after reconnection.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import ssl
import threading
from datetime import datetime, timezone
from typing import Callable

from .store import OfflineQueue

log = logging.getLogger(__name__)


def iotda_credentials(device_id: str, secret: str, now: datetime | None = None) -> tuple[str, str, str]:
    """Return (client_id, username, password) for Huawei IoTDA secret authentication."""
    now = now or datetime.now(timezone.utc)
    ts = now.strftime("%Y%m%d%H")
    password = hmac.new(ts.encode(), secret.encode(), hashlib.sha256).hexdigest()
    return f"{device_id}_0_0_{ts}", device_id, password


def iotda_properties_payload(service_id: str, properties: dict) -> dict:
    return {
        "services": [
            {
                "service_id": service_id,
                "properties": properties,
                "event_time": datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"),
            }
        ]
    }


class CloudClient:
    def __init__(self, cfg: dict, box_id: str, queue: OfflineQueue, on_command: Callable[[dict], dict] | None = None):
        self.cfg = cfg
        self.box_id = box_id
        self.backend = cfg.get("backend", "local")
        self.queue = queue
        self.on_command = on_command
        self.connected = threading.Event()
        self.client = None
        if self.backend == "huawei_iotda":
            self.device_id = cfg["device_id"] or box_id
        else:
            self.device_id = box_id

    # -- topics ----------------------------------------------------------
    def topic(self, kind: str) -> str:
        if self.backend == "huawei_iotda":
            if kind == "state":
                return f"$oc/devices/{self.device_id}/sys/properties/report"
            return f"$oc/devices/{self.device_id}/sys/messages/up"
        return f"{self.cfg.get('topic_prefix', 'ayonsaphi')}/boxes/{self.box_id}/{kind}"

    def command_topic(self) -> str:
        if self.backend == "huawei_iotda":
            return f"$oc/devices/{self.device_id}/sys/commands/#"
        return f"{self.cfg.get('topic_prefix', 'ayonsaphi')}/boxes/{self.box_id}/commands"

    # -- connection ------------------------------------------------------
    def start(self) -> None:
        if self.backend == "none":
            return
        import paho.mqtt.client as mqtt

        if self.backend == "huawei_iotda":
            client_id, username, password = iotda_credentials(self.device_id, self.cfg["device_secret"])
        else:
            client_id, username, password = self.box_id, self.cfg.get("username"), self.cfg.get("password")

        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id, clean_session=True)
        if username:
            c.username_pw_set(username, password)
        if self.cfg.get("tls") or self.backend in ("mqtt", "huawei_iotda") and int(self.cfg.get("port", 0)) == 8883:
            c.tls_set(
                ca_certs=self.cfg.get("ca_cert"),
                certfile=self.cfg.get("client_cert"),
                keyfile=self.cfg.get("client_key"),
                tls_version=ssl.PROTOCOL_TLS_CLIENT,
            )
        c.will_set(self.topic("status"), json.dumps({"box_id": self.box_id, "online": False}), qos=1, retain=True)
        c.on_connect = self._on_connect
        c.on_disconnect = self._on_disconnect
        c.on_message = self._on_message
        c.reconnect_delay_set(min_delay=2, max_delay=60)
        c.connect_async(self.cfg["host"], int(self.cfg["port"]), keepalive=60)
        c.loop_start()
        self.client = c

    def stop(self) -> None:
        if self.client:
            self.client.loop_stop()
            self.client.disconnect()

    def _on_connect(self, client, userdata, flags, reason_code, properties=None):
        if getattr(reason_code, "is_failure", False):
            log.error("cloud connection refused: %s", reason_code)
            return
        log.info("connected to cloud (%s)", self.backend)
        self.connected.set()
        client.subscribe(self.command_topic(), qos=1)
        if self.backend != "huawei_iotda":
            client.publish(self.topic("status"), json.dumps({"box_id": self.box_id, "online": True}), qos=1, retain=True)
        self._flush_queue()

    def _on_disconnect(self, client, userdata, flags, reason_code, properties=None):
        self.connected.clear()
        log.warning("cloud disconnected: %s", reason_code)

    def _on_message(self, client, userdata, msg):
        try:
            command = json.loads(msg.payload or b"{}")
        except json.JSONDecodeError:
            log.warning("ignored non-JSON command on %s", msg.topic)
            return
        result = self.on_command(command) if self.on_command else {"result": "unsupported"}
        if self.backend == "huawei_iotda" and "request_id=" in msg.topic:
            request_id = msg.topic.split("request_id=")[-1]
            client.publish(
                f"$oc/devices/{self.device_id}/sys/commands/response/request_id={request_id}",
                json.dumps({"result_code": 0, "paras": result}),
                qos=1,
            )
        elif result is not None:
            client.publish(self.topic("command_result"), json.dumps(result), qos=1)

    # -- publishing ------------------------------------------------------
    def publish(self, kind: str, data: dict) -> bool:
        if self.backend == "none":
            return False
        if self.backend == "huawei_iotda":
            payload = iotda_properties_payload(self.cfg.get("service_id", "AyonsaPhiBox"), data) if kind == "state" \
                else {"kind": kind, **data}
        else:
            payload = data
        topic = self.topic(kind)
        if self.client is None or not self.connected.is_set():
            self.queue.push(topic, payload)
            return False
        info = self.client.publish(topic, json.dumps(payload, ensure_ascii=False), qos=1)
        if info.rc != 0:
            self.queue.push(topic, payload)
            return False
        return True

    def _flush_queue(self) -> None:
        items = self.queue.drain()
        if not items:
            return
        log.info("replaying %d queued messages", len(items))
        failed = []
        for item in items:
            info = self.client.publish(item["topic"], json.dumps(item["payload"], ensure_ascii=False), qos=1)
            if info.rc != 0:
                failed.append(item)
        if failed:
            self.queue.requeue(failed)
