"""AyonsaPhi operator backend (Flask + MongoDB).

Runs on an ECS server (Huawei Cloud) or on a laptop for tests.

Data in:
  POST /api/ingest            our JSON, or Huawei IoTDA HTTP data forwarding
  MQTT ayonsaphi/boxes/+/+     (optional subscriber, `--mqtt-host`)

Data out (used by the dashboard):
  GET /api/boxes              all boxes with their last known state
  GET /api/boxes/<id>         one box + its last failovers
  GET /api/failovers          last failover events
  GET /api/incidents          open (default) or all area outages (?status=all)
  GET /api/stats              summary numbers
  GET /api/health

Environment:
  MONGO_URI (default mongodb://localhost:27017), MONGO_DB (default ayonsaphi),
  INGEST_TOKEN (optional shared secret, header X-Ingest-Token),
  OUTAGE_MIN_BOXES (default 2).
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import statistics

from flask import Flask, abort, jsonify, request

from .ingest import Ingestor

log = logging.getLogger("ayonsaphi.api")


def _clean(doc: dict | None) -> dict | None:
    if doc is None:
        return None
    doc = dict(doc)
    doc.pop("_id", None)
    return doc


def get_db(uri: str | None = None, name: str | None = None):
    uri = uri or os.environ.get("MONGO_URI", "mongodb://localhost:27017")
    name = name or os.environ.get("MONGO_DB", "ayonsaphi")
    if uri.startswith("mongomock://"):
        import mongomock

        return mongomock.MongoClient()[name]
    from pymongo import MongoClient

    return MongoClient(uri, serverSelectionTimeoutMS=5000)[name]


def create_app(db=None) -> Flask:
    app = Flask(__name__)
    db = db if db is not None else get_db()
    ingestor = Ingestor(db, int(os.environ.get("OUTAGE_MIN_BOXES", "2")))
    token = os.environ.get("INGEST_TOKEN")
    app.config["DB"], app.config["INGESTOR"] = db, ingestor

    @app.after_request
    def cors(resp):
        resp.headers["Access-Control-Allow-Origin"] = "*"
        resp.headers["Access-Control-Allow-Headers"] = "Content-Type, X-Ingest-Token"
        return resp

    @app.get("/api/health")
    def health():
        return jsonify(ok=True)

    @app.post("/api/ingest")
    def ingest():
        if token and request.headers.get("X-Ingest-Token") != token:
            abort(401)
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            abort(400)
        return jsonify(accepted=ingestor.handle(payload))

    @app.get("/api/boxes")
    def boxes():
        return jsonify([_clean(b) for b in db.boxes.find().sort("box_id", 1)])

    @app.get("/api/boxes/<box_id>")
    def box(box_id):
        b = _clean(db.boxes.find_one({"box_id": box_id}))
        if not b:
            abort(404)
        b["failovers"] = [_clean(e) for e in db.failovers.find({"box_id": box_id}).sort("received_at", -1).limit(20)]
        return jsonify(b)

    @app.get("/api/failovers")
    def failovers():
        limit = min(int(request.args.get("limit", 50)), 500)
        return jsonify([_clean(e) for e in db.failovers.find().sort("received_at", -1).limit(limit)])

    @app.get("/api/incidents")
    def incidents():
        q = {} if request.args.get("status") == "all" else {"status": "open"}
        return jsonify([_clean(i) for i in db.incidents.find(q).sort("opened_at", -1).limit(200)])

    @app.get("/api/stats")
    def stats():
        all_boxes = list(db.boxes.find())
        by_link = {"fiber": 0, "cellular": 0, "offline": 0}
        for b in all_boxes:
            by_link[b.get("active_link", "fiber")] = by_link.get(b.get("active_link", "fiber"), 0) + 1
        durations = [e["switch_duration_s"] for e in db.failovers.find({"type": "failover"})
                     if isinstance(e.get("switch_duration_s"), (int, float))]
        return jsonify(
            boxes_total=len(all_boxes),
            by_link=by_link,
            failovers_total=len(durations),
            failover_median_s=round(statistics.median(durations), 2) if durations else None,
            open_incidents=db.incidents.count_documents({"status": "open"}),
        )

    return app


def start_mqtt_subscriber(ingestor: Ingestor, host: str, port: int, prefix: str = "ayonsaphi") -> None:
    import paho.mqtt.client as mqtt

    def on_message(client, userdata, msg):
        try:
            data = json.loads(msg.payload)
        except json.JSONDecodeError:
            return
        if isinstance(data, dict):
            ingestor.handle(data)

    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="ayonsaphi-api")
    c.on_connect = lambda cl, *_: (cl.subscribe(f"{prefix}/boxes/+/state", 1), cl.subscribe(f"{prefix}/boxes/+/event", 1))
    c.on_message = on_message
    c.connect_async(host, port)
    c.loop_start()
    log.info("MQTT subscriber on %s:%d", host, port)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=5000)
    p.add_argument("--mqtt-host")
    p.add_argument("--mqtt-port", type=int, default=1883)
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO)
    app = create_app()
    if args.mqtt_host:
        start_mqtt_subscriber(app.config["INGESTOR"], args.mqtt_host, args.mqtt_port)
    app.run(host=args.host, port=args.port)


if __name__ == "__main__":
    main()
