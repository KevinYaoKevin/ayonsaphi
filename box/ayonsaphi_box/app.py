"""AyonsaPhi box main program.

Runs four things in parallel:
  1. the failover loop (every 2 s by default),
  2. the telemetry loop (state every 5 min + every failover event immediately),
  3. the cloud uplink (MQTT, with offline queue),
  4. a small local HTTP API on port 8080 (state, voice questions, relays,
     and in simulation mode: cut / restore the fiber for demos).

Usage:
    python -m ayonsaphi_box run --config config.yaml
    python -m ayonsaphi_box ask "Pourquoi Internet est lent ?"
"""

from __future__ import annotations

import argparse
import json
import logging
import signal
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import __version__
from .cloud import CloudClient
from .config import load_config
from .domotics import Domotics
from .failover import FailoverController, FailoverEvent, utc_now
from .modem import SerialModem, SimulatedModem
from .network import LinuxNetwork, SimulatedNetwork
from .store import OfflineQueue, read_json, write_json
from .voice.assistant import Assistant

log = logging.getLogger("ayonsaphi")


class Box:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.box_id = cfg["box_id"]
        self.data = Path(cfg["data_dir"])
        self.simulate = cfg["mode"] == "simulation"
        fo = cfg["failover"]

        if self.simulate:
            self.net = SimulatedNetwork(fo["fiber_interface"], fo["cellular_interface"])
            self.modem = SimulatedModem()
        else:
            self.net = LinuxNetwork(fo["fiber_interface"], fo["cellular_interface"],
                                    fo["fiber_metric"], fo["cellular_metric"])
            m = cfg["modem"]
            self.modem = SerialModem(m["serial_port"], m["baudrate"], m["gps_enabled"])

        self.failover = FailoverController(
            self.net, fo["fiber_interface"], fo["cellular_interface"], fo["probe_hosts"],
            fo["probe_timeout_s"], fo["fail_threshold"], fo["recover_threshold"], on_event=self._on_failover,
        )
        self.queue = OfflineQueue(self.data / "queue.jsonl", cfg["telemetry"]["offline_queue_max"])
        self.cloud = CloudClient(cfg["cloud"], self.box_id, self.queue, on_command=self.handle_command)
        self.home = Domotics(cfg["domotics"], simulate=self.simulate)
        a = cfg["assistant"]
        self.assistant = Assistant(self.state, self.home, a["llm_base_url"], a["llm_api_key"],
                                   a["llm_model"], a["llm_timeout_s"])
        self.stop = threading.Event()
        self.last_modem: dict = {}

    # -- state -----------------------------------------------------------
    def state(self) -> dict:
        s = self.failover.status
        link = {
            "active": s.active,
            "fiber_up": s.fiber_up,
            "cellular_up": s.cellular_up,
            "fiber_latency_ms": s.fiber_latency_ms,
            "cellular_latency_ms": s.cellular_latency_ms,
            "fiber_loss_pct": s.fiber_loss_pct,
            "outage_started_at": s.outage_started_at,
            "failovers_total": s.failovers_total,
            "events": s.events[-10:],
        }
        return {
            "box_id": self.box_id,
            "version": __version__,
            "updated_at": utc_now(),
            "link": link,
            "modem": self.last_modem,
            "home": self.home.snapshot(),
            "queued_messages": len(self.queue),
        }

    def telemetry_properties(self) -> dict:
        """Flat, anonymous properties sent to the cloud (no personal data)."""
        st = self.state()
        link, modem = st["link"], st["modem"]
        return {
            "box_id": self.box_id,
            "active_link": link["active"],
            "fiber_up": link["fiber_up"],
            "cellular_up": link["cellular_up"],
            "fiber_latency_ms": link["fiber_latency_ms"],
            "cellular_latency_ms": link["cellular_latency_ms"],
            "outage_started_at": link["outage_started_at"],
            "failovers_total": link["failovers_total"],
            "operator": modem.get("operator"),
            "signal_dbm": modem.get("rssi_dbm"),
            "lat": modem.get("lat"),
            "lon": modem.get("lon"),
            "ts": st["updated_at"],
        }

    def write_state_files(self) -> None:
        st = self.state()
        write_json(self.data / "box.json", st)
        write_json(self.data / "bascule.json", st["link"])
        if st["modem"].get("gps_fix"):
            write_json(self.data / "gps.json", {"lat": st["modem"]["lat"], "lon": st["modem"]["lon"], "ts": st["updated_at"]})

    # -- events ----------------------------------------------------------
    def _on_failover(self, event: FailoverEvent) -> None:
        log_path = self.data / "failover_log.json"
        history = read_json(log_path, [])
        history.append(event.to_dict())
        write_json(log_path, history[-1000:])
        self.write_state_files()
        self.cloud.publish("event", {"box_id": self.box_id, **event.to_dict(), **self._position()})
        self.cloud.publish("state", self.telemetry_properties())

    def _position(self) -> dict:
        return {"lat": self.last_modem.get("lat"), "lon": self.last_modem.get("lon")}

    def handle_command(self, command: dict) -> dict:
        name = command.get("command_name") or command.get("command")
        paras = command.get("paras") or command.get("params") or {}
        if name == "get_state":
            return self.state()
        if name == "set_relay":
            ok = self.home.set(paras.get("relay"), bool(paras.get("on")))
            return {"ok": ok, "home": self.home.snapshot()}
        if name == "ask":
            return self.assistant.answer(paras.get("question", ""))
        return {"ok": False, "error": f"unknown command {name}"}

    # -- loops -----------------------------------------------------------
    def _telemetry_loop(self) -> None:
        interval = self.cfg["telemetry"]["state_interval_s"]
        while not self.stop.is_set():
            try:
                self.last_modem = self.modem.read().to_dict()
                self.write_state_files()
                self.cloud.publish("state", self.telemetry_properties())
            except Exception:
                log.exception("telemetry failed")
            self.stop.wait(interval)

    def run(self, http_port: int = 8080) -> None:
        self.cloud.start()
        threads = [
            threading.Thread(target=self.failover.run_forever,
                             args=(self.cfg["failover"]["check_interval_s"], self.stop), daemon=True),
            threading.Thread(target=self._telemetry_loop, daemon=True),
        ]
        for t in threads:
            t.start()
        server = ThreadingHTTPServer(("0.0.0.0", http_port), make_handler(self))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        log.info("AyonsaPhi box %s running (%s mode), local API on :%d", self.box_id, self.cfg["mode"], http_port)
        self.stop.wait()
        server.shutdown()
        self.cloud.stop()


def make_handler(box: Box):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, data: dict) -> None:
            body = json.dumps(data, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            try:
                return json.loads(self.rfile.read(n) or b"{}")
            except json.JSONDecodeError:
                return {}

        def do_GET(self):
            if self.path == "/api/state":
                return self._send(200, box.state())
            if self.path == "/api/health":
                return self._send(200, {"ok": True, "version": __version__})
            self._send(404, {"error": "not found"})

        def do_POST(self):
            body = self._body()
            if self.path == "/api/ask":
                return self._send(200, box.assistant.answer(body.get("question", "")))
            if self.path == "/api/relay":
                return self._send(200, box.handle_command({"command": "set_relay", "params": body}))
            if box.simulate and self.path == "/api/sim/fiber":
                (box.net.restore_fiber if body.get("up", True) else box.net.cut_fiber)()
                return self._send(200, {"fiber_up": body.get("up", True)})
            if box.simulate and self.path == "/api/sim/cellular":
                box.net.set_link(box.net.cell_if, bool(body.get("up", True)))
                return self._send(200, {"cellular_up": body.get("up", True)})
            self._send(404, {"error": "not found"})

        def log_message(self, fmt, *args):
            log.debug("http: " + fmt, *args)

    return Handler


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="ayonsaphi_box")
    p.add_argument("command", choices=["run", "ask", "state"])
    p.add_argument("text", nargs="?", default="")
    p.add_argument("--config", default="config.yaml")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = load_config(args.config)
    box = Box(cfg)
    if args.command == "run":
        signal.signal(signal.SIGTERM, lambda *_: box.stop.set())
        try:
            box.run(args.port)
        except KeyboardInterrupt:
            box.stop.set()
    elif args.command == "ask":
        box.failover.check_once()
        print(box.assistant.answer(args.text or "Comment va ma connexion ?")["answer"])
    else:
        box.failover.check_once()
        print(json.dumps(box.state(), ensure_ascii=False, indent=2))
