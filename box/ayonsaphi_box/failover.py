"""Fiber -> cellular failover controller.

A small state machine with hysteresis: it switches to cellular after
`fail_threshold` failed fiber checks and comes back only after
`recover_threshold` consecutive good checks, so a flapping line does not make
the box bounce between links. Every switch produces an event with its
measured duration (detection + route change).
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Callable

from .network import Network, ProbeResult

log = logging.getLogger(__name__)

FIBER = "fiber"
CELLULAR = "cellular"
OFFLINE = "offline"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class FailoverEvent:
    event_id: str
    type: str  # "failover" | "failback" | "offline" | "online"
    from_link: str
    to_link: str
    started_at: str
    switched_at: str
    switch_duration_s: float
    reason: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class LinkStatus:
    active: str = FIBER
    fiber_up: bool = True
    cellular_up: bool = True
    fiber_latency_ms: float | None = None
    cellular_latency_ms: float | None = None
    fiber_loss_pct: float = 0.0
    last_check: str | None = None
    outage_started_at: str | None = None
    failovers_total: int = 0
    events: list[dict] = field(default_factory=list)


class FailoverController:
    def __init__(
        self,
        network: Network,
        fiber_if: str,
        cell_if: str,
        probe_hosts: list[str],
        probe_timeout_s: float = 1.5,
        fail_threshold: int = 3,
        recover_threshold: int = 5,
        on_event: Callable[[FailoverEvent], None] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.net = network
        self.fiber_if = fiber_if
        self.cell_if = cell_if
        self.hosts = probe_hosts
        self.timeout = probe_timeout_s
        self.fail_threshold = fail_threshold
        self.recover_threshold = recover_threshold
        self.on_event = on_event
        self.clock = clock
        self.status = LinkStatus()
        self._fail_count = 0
        self._ok_count = 0
        self._first_fail_t: float | None = None
        self._first_fail_iso: str | None = None
        self._seq = 0
        self._lock = threading.Lock()

    # -- one check -------------------------------------------------------
    def check_once(self) -> LinkStatus:
        fiber = self.net.probe(self.fiber_if, self.hosts, self.timeout)
        cell = self.net.probe(self.cell_if, self.hosts, self.timeout)
        with self._lock:
            self._record(fiber, cell)
            self._decide(fiber, cell)
            return self.status

    def _record(self, fiber: ProbeResult, cell: ProbeResult) -> None:
        s = self.status
        s.fiber_up, s.cellular_up = fiber.ok, cell.ok
        s.fiber_latency_ms, s.cellular_latency_ms = fiber.latency_ms, cell.latency_ms
        s.fiber_loss_pct = fiber.loss_pct
        s.last_check = utc_now()

    def _decide(self, fiber: ProbeResult, cell: ProbeResult) -> None:
        s = self.status
        if fiber.ok:
            self._fail_count = 0
            self._first_fail_t = None
            self._ok_count += 1
            if s.active != FIBER and self._ok_count >= self.recover_threshold:
                self._switch(FIBER, self.fiber_if, "failback", "fiber stable again")
                s.outage_started_at = None
            return

        self._ok_count = 0
        self._fail_count += 1
        if self._first_fail_t is None:
            self._first_fail_t = self.clock()
            self._first_fail_iso = utc_now()
        if s.active == FIBER and self._fail_count >= self.fail_threshold:
            s.outage_started_at = self._first_fail_iso
            if cell.ok:
                self._switch(CELLULAR, self.cell_if, "failover", "fiber unreachable")
            else:
                self._switch(OFFLINE, self.fiber_if, "offline", "fiber and cellular unreachable")
        elif s.active == OFFLINE and cell.ok:
            self._switch(CELLULAR, self.cell_if, "online", "cellular available")
        elif s.active == CELLULAR and not cell.ok:
            self._switch(OFFLINE, self.fiber_if, "offline", "cellular lost during outage")

    def _switch(self, link: str, interface: str, ev_type: str, reason: str) -> None:
        before = self.status.active
        started_t = self._first_fail_t if ev_type in ("failover", "offline") and self._first_fail_t else self.clock()
        started_iso = self._first_fail_iso if ev_type in ("failover", "offline") and self._first_fail_iso else utc_now()
        if link != OFFLINE:
            self.net.set_active(interface)
        self.status.active = link
        self._seq += 1
        if ev_type == "failover":
            self.status.failovers_total += 1
        event = FailoverEvent(
            event_id=f"{int(time.time())}-{self._seq}",
            type=ev_type,
            from_link=before,
            to_link=link,
            started_at=started_iso,
            switched_at=utc_now(),
            switch_duration_s=round(self.clock() - started_t, 2),
            reason=reason,
        )
        self.status.events = (self.status.events + [event.to_dict()])[-50:]
        log.warning("%s: %s -> %s in %.2fs (%s)", ev_type, before, link, event.switch_duration_s, reason)
        if self.on_event:
            try:
                self.on_event(event)
            except Exception:  # never let a callback stop the failover loop
                log.exception("failover event callback failed")

    # -- loop ------------------------------------------------------------
    def run_forever(self, interval_s: float, stop: threading.Event) -> None:
        while not stop.is_set():
            try:
                self.check_once()
            except Exception:
                log.exception("failover check failed")
            stop.wait(interval_s)
