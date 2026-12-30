"""Link probing and route switching.

`LinuxNetwork` drives a real Raspberry Pi (ping through a given interface,
default-route metrics with `ip route`). `SimulatedNetwork` lets the whole box
run on a laptop: the fiber can be "cut" and "restored" from the CLI or tests.
"""

from __future__ import annotations

import random
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass


@dataclass
class ProbeResult:
    ok: bool
    latency_ms: float | None
    loss_pct: float


class Network:
    """Interface used by the failover controller."""

    def probe(self, interface: str, hosts: list[str], timeout_s: float) -> ProbeResult:
        raise NotImplementedError

    def set_active(self, interface: str) -> None:
        raise NotImplementedError

    def active(self) -> str:
        raise NotImplementedError


class LinuxNetwork(Network):
    def __init__(self, fiber_if: str, cell_if: str, fiber_metric: int = 100, cell_metric: int = 600):
        self.fiber_if = fiber_if
        self.cell_if = cell_if
        self.fiber_metric = fiber_metric
        self.cell_metric = cell_metric
        self._active = fiber_if
        if not shutil.which("ping") or not shutil.which("ip"):
            raise RuntimeError("`ping` and `ip` (iproute2) are required in hardware mode")

    def probe(self, interface: str, hosts: list[str], timeout_s: float) -> ProbeResult:
        ok, latencies = 0, []
        for host in hosts:
            start = time.monotonic()
            res = subprocess.run(
                ["ping", "-n", "-q", "-c", "1", "-W", str(max(1, int(round(timeout_s)))), "-I", interface, host],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            if res.returncode == 0:
                ok += 1
                latencies.append((time.monotonic() - start) * 1000)
        loss = 100.0 * (len(hosts) - ok) / max(1, len(hosts))
        # The link is up if at least one independent host answers.
        return ProbeResult(ok > 0, min(latencies) if latencies else None, loss)

    def _gateway(self, interface: str) -> str | None:
        out = subprocess.run(
            ["ip", "-4", "route", "show", "default", "dev", interface],
            capture_output=True, text=True, check=False,
        ).stdout.split()
        return out[out.index("via") + 1] if "via" in out else None

    def _set_metric(self, interface: str, metric: int) -> None:
        gw = self._gateway(interface)
        cmd = ["ip", "route", "replace", "default"]
        if gw:
            cmd += ["via", gw]
        cmd += ["dev", interface, "metric", str(metric)]
        subprocess.run(cmd, check=False)

    def set_active(self, interface: str) -> None:
        # The active link gets the lowest metric, so the kernel prefers it.
        if interface == self.cell_if:
            self._set_metric(self.cell_if, self.fiber_metric - 10)
            self._set_metric(self.fiber_if, self.cell_metric)
        else:
            self._set_metric(self.fiber_if, self.fiber_metric)
            self._set_metric(self.cell_if, self.cell_metric)
        self._active = interface

    def active(self) -> str:
        return self._active


class SimulatedNetwork(Network):
    """Fake links. `cut_fiber()` / `restore_fiber()` simulate an outage."""

    def __init__(self, fiber_if: str = "eth0", cell_if: str = "wwan0", seed: int | None = None):
        self.fiber_if = fiber_if
        self.cell_if = cell_if
        self._up = {fiber_if: True, cell_if: True}
        self._active = fiber_if
        self._lock = threading.Lock()
        self._rng = random.Random(seed)

    def cut_fiber(self) -> None:
        with self._lock:
            self._up[self.fiber_if] = False

    def restore_fiber(self) -> None:
        with self._lock:
            self._up[self.fiber_if] = True

    def set_link(self, interface: str, up: bool) -> None:
        with self._lock:
            self._up[interface] = up

    def probe(self, interface: str, hosts: list[str], timeout_s: float) -> ProbeResult:
        with self._lock:
            up = self._up.get(interface, False)
        if not up:
            return ProbeResult(False, None, 100.0)
        base = 8.0 if interface == self.fiber_if else 45.0
        return ProbeResult(True, round(base + self._rng.random() * base * 0.5, 1), 0.0)

    def set_active(self, interface: str) -> None:
        self._active = interface

    def active(self) -> str:
        return self._active
