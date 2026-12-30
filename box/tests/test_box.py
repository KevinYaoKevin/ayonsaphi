import hashlib
import hmac
from datetime import datetime, timezone

from ayonsaphi_box.cloud import iotda_credentials, iotda_properties_payload
from ayonsaphi_box.domotics import Domotics
from ayonsaphi_box.failover import CELLULAR, FIBER, OFFLINE, FailoverController
from ayonsaphi_box.modem import csq_to_dbm, parse_cgpsinfo, quality_label
from ayonsaphi_box.network import SimulatedNetwork
from ayonsaphi_box.store import OfflineQueue
from ayonsaphi_box.voice.assistant import Assistant


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def make_controller(events=None):
    net = SimulatedNetwork(seed=1)
    clock = FakeClock()
    ctl = FailoverController(net, "eth0", "wwan0", ["1.1.1.1"], fail_threshold=3, recover_threshold=5,
                             on_event=(events.append if events is not None else None), clock=clock)
    return net, ctl, clock


def run_checks(ctl, clock, n, step=2.0):
    for _ in range(n):
        ctl.check_once()
        clock.t += step


def test_stays_on_fiber_when_healthy():
    net, ctl, clock = make_controller()
    run_checks(ctl, clock, 10)
    assert ctl.status.active == FIBER
    assert ctl.status.failovers_total == 0


def test_failover_after_threshold_and_measures_duration():
    events = []
    net, ctl, clock = make_controller(events)
    run_checks(ctl, clock, 2)
    net.cut_fiber()
    run_checks(ctl, clock, 2)
    assert ctl.status.active == FIBER  # not yet: hysteresis
    run_checks(ctl, clock, 1)
    assert ctl.status.active == CELLULAR
    assert net.active() == "wwan0"
    assert events[-1].type == "failover"
    assert events[-1].switch_duration_s == 4.0  # 3 checks, 2 s apart
    assert ctl.status.outage_started_at is not None


def test_failback_requires_stable_fiber():
    events = []
    net, ctl, clock = make_controller(events)
    net.cut_fiber()
    run_checks(ctl, clock, 3)
    net.restore_fiber()
    run_checks(ctl, clock, 4)
    assert ctl.status.active == CELLULAR
    run_checks(ctl, clock, 1)
    assert ctl.status.active == FIBER
    assert net.active() == "eth0"
    assert [e.type for e in events] == ["failover", "failback"]
    assert ctl.status.outage_started_at is None


def test_flapping_line_does_not_bounce():
    net, ctl, clock = make_controller()
    for _ in range(10):  # down 2 checks, up 1 check: never 3 failures in a row
        net.cut_fiber()
        run_checks(ctl, clock, 2)
        net.restore_fiber()
        run_checks(ctl, clock, 1)
    assert ctl.status.active == FIBER


def test_offline_when_both_links_down_then_online():
    events = []
    net, ctl, clock = make_controller(events)
    net.cut_fiber()
    net.set_link("wwan0", False)
    run_checks(ctl, clock, 3)
    assert ctl.status.active == OFFLINE
    net.set_link("wwan0", True)
    run_checks(ctl, clock, 1)
    assert ctl.status.active == CELLULAR
    assert [e.type for e in events] == ["offline", "online"]


def test_iotda_credentials_follow_huawei_formula():
    now = datetime(2025, 4, 14, 1, 30, tzinfo=timezone.utc)
    client_id, user, pwd = iotda_credentials("dev123", "12345678", now)
    assert client_id == "dev123_0_0_2025041401"
    assert user == "dev123"
    assert pwd == hmac.new(b"2025041401", b"12345678", hashlib.sha256).hexdigest()


def test_iotda_payload_shape():
    p = iotda_properties_payload("AyonsaPhiBox", {"active_link": "fiber"})
    assert p["services"][0]["service_id"] == "AyonsaPhiBox"
    assert p["services"][0]["properties"]["active_link"] == "fiber"


def test_modem_parsing():
    assert csq_to_dbm(31) == -51 and csq_to_dbm(0) == -113 and csq_to_dbm(99) is None
    assert quality_label(-60) == "excellent" and quality_label(None) == "none"
    lat, lon = parse_cgpsinfo("+CGPSINFO: 0520.9040,N,00401.8300,W,301226,101500.0,20.1,0.0,")
    assert abs(lat - 5.3484) < 1e-3 and abs(lon + 4.0305) < 1e-3


def test_offline_queue_roundtrip(tmp_path):
    q = OfflineQueue(tmp_path / "q.jsonl", max_items=3)
    for i in range(5):
        q.push("t", {"i": i})
    assert len(q) == 3
    items = q.drain()
    assert [x["payload"]["i"] for x in items] == [2, 3, 4]
    assert len(q) == 0


def test_assistant_truth_rule_and_domotics():
    home = Domotics({"relays": {"salon": 1}}, simulate=True)
    state = {"link": {"active": "cellular", "outage_started_at": None, "events": []}, "modem": {}}
    a = Assistant(lambda: state, home)
    assert "4G" in a.answer("Pourquoi internet est lent ?")["answer"]
    assert "fausse date" in a.answer("Quand est-ce que la fibre revient ?")["answer"]
    assert a.answer("Allume le salon")["answer"].startswith("C'est fait")
    assert home.snapshot()["salon"] is True
    state["link"]["active"] = "fiber"
    assert "fibre" in a.answer("Est-ce que ma connexion marche ?")["answer"]
