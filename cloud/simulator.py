"""Simulate a fleet of AyonsaPhi boxes around Abidjan to test the backend
and the dashboard without hardware.

    python simulator.py --api http://localhost:5000 --boxes 30
    python simulator.py --api http://localhost:5000 --boxes 30 --outage cocody

Each box sends its state; with --outage, the boxes of one district switch to
4G at the same time, which makes the backend open an area incident.
"""

from __future__ import annotations

import argparse
import json
import random
import time
import urllib.request
from datetime import datetime, timezone

DISTRICTS = {
    "plateau": (5.3253, -4.0198),
    "cocody": (5.3600, -3.9900),
    "yopougon": (5.3364, -4.0890),
    "adjame": (5.3667, -4.0333),
    "marcory": (5.3010, -3.9860),
    "abobo": (5.4190, -4.0200),
}
OPERATORS = ["Operateur A", "Operateur B", "Operateur C"]


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def post(api: str, payload: dict) -> None:
    req = urllib.request.Request(f"{api}/api/ingest", data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=5).read()


def make_fleet(n: int, seed: int = 7) -> list[dict]:
    rng = random.Random(seed)
    names = list(DISTRICTS)
    fleet = []
    for i in range(n):
        d = names[i % len(names)]
        lat, lon = DISTRICTS[d]
        fleet.append({
            "box_id": f"ayonsaphi-{d}-{i:03d}",
            "district": d,
            "lat": round(lat + rng.uniform(-0.004, 0.004), 5),
            "lon": round(lon + rng.uniform(-0.004, 0.004), 5),
            "operator": rng.choice(OPERATORS),
        })
    return fleet


def state(box: dict, link: str, rng: random.Random) -> dict:
    return {
        "box_id": box["box_id"], "active_link": link,
        "fiber_up": link == "fiber", "cellular_up": link != "offline",
        "fiber_latency_ms": round(rng.uniform(6, 15), 1) if link == "fiber" else None,
        "cellular_latency_ms": round(rng.uniform(35, 70), 1),
        "signal_dbm": -60 - rng.randint(0, 35), "operator": box["operator"],
        "lat": box["lat"], "lon": box["lon"], "ts": now(),
        "outage_started_at": None if link == "fiber" else now(),
    }


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--api", default="http://localhost:5000")
    p.add_argument("--boxes", type=int, default=30)
    p.add_argument("--outage", choices=list(DISTRICTS))
    p.add_argument("--restore", action="store_true", help="bring every box back to fiber")
    args = p.parse_args()
    rng = random.Random()
    fleet = make_fleet(args.boxes)
    for box in fleet:
        link = "cellular" if args.outage and box["district"] == args.outage else "fiber"
        post(args.api, state(box, link, rng))
        if link == "cellular":
            post(args.api, {
                "box_id": box["box_id"], "event_id": f"{int(time.time())}-{box['box_id']}",
                "type": "failover", "from_link": "fiber", "to_link": "cellular",
                "started_at": now(), "switched_at": now(),
                "switch_duration_s": round(rng.uniform(5.5, 8.5), 2), "reason": "fiber unreachable",
                "lat": box["lat"], "lon": box["lon"],
            })
    print(f"sent {len(fleet)} boxes" + (f", outage in {args.outage}" if args.outage else ""))


if __name__ == "__main__":
    main()
