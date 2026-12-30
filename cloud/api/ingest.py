"""Normalize incoming box data and detect area outages.

Accepted inputs:
  * our own MQTT/HTTP format: {"box_id": ..., "active_link": ..., ...}
  * Huawei IoTDA data-forwarding (HTTP push) for property reports:
      {"resource": "device.property", "event": "report",
       "notify_data": {"header": {"device_id": ...},
                       "body": {"services": [{"service_id", "properties", "event_time"}]}}}
  * IoTDA device messages ("device.message"), whose body content is our event JSON.

Outage detection: when at least `min_boxes` boxes in the same ~1 km grid cell
are off fiber at the same time, an incident is opened for that area; it is
closed when they are all back on fiber. One box alone off fiber is treated as
a customer-side problem, not an area outage.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

GRID_DEG = 0.01  # about 1.1 km at Abidjan's latitude


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def grid_cell(lat: float | None, lon: float | None) -> str | None:
    if lat is None or lon is None:
        return None
    return f"{round(lat / GRID_DEG) * GRID_DEG:.2f},{round(lon / GRID_DEG) * GRID_DEG:.2f}"


def normalize(payload: dict) -> list[tuple[str, dict]]:
    """Return a list of (kind, record) with kind in {"state", "event"}."""
    if "notify_data" in payload:
        resource = payload.get("resource", "")
        header = payload["notify_data"].get("header", {})
        body = payload["notify_data"].get("body", {})
        device_id = header.get("device_id") or header.get("node_id")
        if resource == "device.property":
            out = []
            for svc in body.get("services", []):
                props = dict(svc.get("properties", {}))
                props.setdefault("box_id", device_id)
                out.append(("state", props))
            return out
        if resource == "device.message":
            content = body.get("content")
            if isinstance(content, str):
                try:
                    content = json.loads(content)
                except json.JSONDecodeError:
                    return []
            if isinstance(content, dict):
                content.setdefault("box_id", device_id)
                kind = "event" if content.get("kind", "event") == "event" or "switch_duration_s" in content else "state"
                return [(kind, content)]
        return []
    if "type" in payload and "switch_duration_s" in payload:
        return [("event", payload)]
    if "active_link" in payload:
        return [("state", payload)]
    return []


class Ingestor:
    def __init__(self, db, min_boxes: int = 2):
        self.db = db
        self.min_boxes = min_boxes

    def handle(self, payload: dict) -> int:
        records = normalize(payload)
        for kind, rec in records:
            if not rec.get("box_id"):
                continue
            if kind == "state":
                self._state(rec)
            else:
                self._event(rec)
        return len(records)

    def _state(self, rec: dict) -> None:
        rec = {k: v for k, v in rec.items() if k != "kind"}
        rec["received_at"] = now_iso()
        rec["cell"] = grid_cell(rec.get("lat"), rec.get("lon"))
        self.db.states.insert_one(dict(rec))
        self.db.boxes.update_one({"box_id": rec["box_id"]}, {"$set": rec}, upsert=True)
        self._update_incidents(rec["cell"])

    def _event(self, rec: dict) -> None:
        rec = {k: v for k, v in rec.items() if k != "kind"}
        rec["received_at"] = now_iso()
        self.db.failovers.update_one({"box_id": rec["box_id"], "event_id": rec.get("event_id")},
                                     {"$set": rec}, upsert=True)
        update = {"active_link": rec.get("to_link"), "last_event_at": rec["received_at"]}
        if rec.get("lat") is not None:
            update.update(lat=rec["lat"], lon=rec["lon"], cell=grid_cell(rec["lat"], rec["lon"]))
        self.db.boxes.update_one({"box_id": rec["box_id"]}, {"$set": update}, upsert=True)
        box = self.db.boxes.find_one({"box_id": rec["box_id"]}) or {}
        self._update_incidents(box.get("cell"))

    def _update_incidents(self, cell: str | None) -> None:
        if not cell:
            return
        down = [b["box_id"] for b in self.db.boxes.find({"cell": cell, "active_link": {"$in": ["cellular", "offline"]}})]
        open_inc = self.db.incidents.find_one({"cell": cell, "status": "open"})
        if len(down) >= self.min_boxes:
            lat, lon = (float(x) for x in cell.split(","))
            if open_inc:
                self.db.incidents.update_one({"_id": open_inc["_id"]},
                                             {"$set": {"boxes": down, "box_count": len(down), "updated_at": now_iso()}})
            else:
                self.db.incidents.insert_one({
                    "cell": cell, "lat": lat, "lon": lon, "status": "open",
                    "boxes": down, "box_count": len(down),
                    "opened_at": now_iso(), "updated_at": now_iso(), "closed_at": None,
                    "kind": "fiber_outage",
                })
        elif open_inc and not down:
            self.db.incidents.update_one({"_id": open_inc["_id"]},
                                         {"$set": {"status": "closed", "closed_at": now_iso(), "box_count": 0}})
