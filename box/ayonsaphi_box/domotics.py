"""Home automation: ESP32 relay boards driven over the local MQTT broker.

Topics (prefix configurable, default ``ayonsaphi/home``):
  {prefix}/relay/{n}/set    payload "ON" | "OFF"   (box -> ESP32)
  {prefix}/relay/{n}/state  payload "ON" | "OFF"   (ESP32 -> box, retained)

In simulation mode the relays are kept in memory.
"""

from __future__ import annotations

import logging
import threading

log = logging.getLogger(__name__)


class Domotics:
    def __init__(self, cfg: dict, simulate: bool = True):
        self.prefix = cfg.get("topic_prefix", "ayonsaphi/home")
        self.relays: dict[str, int] = dict(cfg.get("relays", {}))
        self.state: dict[int, bool] = {n: False for n in self.relays.values()}
        self.simulate = simulate
        self.lock = threading.Lock()
        self.client = None
        if not simulate:
            import paho.mqtt.client as mqtt

            c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="ayonsaphi-domotics")
            c.on_connect = lambda cl, *_: cl.subscribe(f"{self.prefix}/relay/+/state")
            c.on_message = self._on_state
            c.connect_async(cfg.get("broker_host", "localhost"), int(cfg.get("broker_port", 1883)))
            c.loop_start()
            self.client = c

    def _on_state(self, client, userdata, msg):
        try:
            n = int(msg.topic.split("/")[-2])
        except ValueError:
            return
        with self.lock:
            self.state[n] = msg.payload.decode().strip().upper() == "ON"

    def resolve(self, name_or_number: str | int) -> int | None:
        if isinstance(name_or_number, int) or str(name_or_number).isdigit():
            n = int(name_or_number)
            return n if n in self.state else None
        return self.relays.get(str(name_or_number).lower())

    def set(self, name_or_number: str | int, on: bool) -> bool:
        n = self.resolve(name_or_number)
        if n is None:
            return False
        if self.client:
            self.client.publish(f"{self.prefix}/relay/{n}/set", "ON" if on else "OFF", qos=1)
        with self.lock:
            self.state[n] = on  # optimistic; corrected by the ESP32 state message
        log.info("relay %s -> %s", n, "ON" if on else "OFF")
        return True

    def snapshot(self) -> dict[str, bool]:
        with self.lock:
            return {name: self.state.get(n, False) for name, n in self.relays.items()}
