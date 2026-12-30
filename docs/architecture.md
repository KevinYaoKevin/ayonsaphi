# AyonsaPhi – architecture and data formats

## 1. The box (Raspberry Pi 5)

| Module | File | Role |
|---|---|---|
| Failover | `box/ayonsaphi_box/failover.py` | Probes 3 independent hosts through the fiber and the cellular interfaces every 2 s. After 3 failed checks it moves the default route to the cellular interface (route metrics); after 5 good checks it returns to fiber (hysteresis against flapping lines). Each switch produces an event with its measured duration. |
| Network | `network.py` | `LinuxNetwork` (ping + `ip route`) for the Pi, `SimulatedNetwork` for laptops and tests. |
| Modem | `modem.py` | SIM7600G-H over AT commands: operator, access technology, signal (CSQ → dBm), GPS position. |
| Store | `store.py` | Atomic JSON state files (`box.json`, `bascule.json`, `gps.json`, `failover_log.json`) and the offline queue (`queue.jsonl`). |
| Cloud | `cloud.py` | MQTT uplink: `local`, `mqtt` (TLS, e.g. AWS IoT), `huawei_iotda`. Messages that cannot be sent are queued and replayed after reconnection. Receives commands (`get_state`, `set_relay`, `ask`). |
| Home automation | `domotics.py` + `esp32/` | ESP32 relays over the local Mosquitto broker. |
| Voice | `voice/assistant.py`, `voice/audio.py` | Vosk/Whisper STT → local rules or LLM (OpenAI-compatible endpoint, e.g. Huawei MaaS) → Piper TTS. Truth rule: answers only from the measured state. |
| Local API | `app.py` | `GET /api/state`, `POST /api/ask`, `POST /api/relay`; in simulation `POST /api/sim/fiber` and `/api/sim/cellular`. |

### Failover timing

Detection time ≈ `fail_threshold × check_interval_s` (default 3 × 2 s). The route change itself takes milliseconds; the modem is kept registered on the network so it is ready.

## 2. Messages

### State (every 5 min, and after each event)

Topic (local / generic MQTT): `ayonsaphi/boxes/{box_id}/state`
Topic (Huawei IoTDA): `$oc/devices/{device_id}/sys/properties/report`, wrapped as
`{"services": [{"service_id": "AyonsaPhiBox", "properties": {...}, "event_time": "..."}]}`

```json
{
  "box_id": "ayonsaphi-box-001",
  "active_link": "cellular",
  "fiber_up": false,
  "cellular_up": true,
  "fiber_latency_ms": null,
  "cellular_latency_ms": 48.2,
  "outage_started_at": "2026-12-30T09:33:51+00:00",
  "failovers_total": 4,
  "operator": "…",
  "signal_dbm": -77,
  "lat": 5.3484,
  "lon": -4.0305,
  "ts": "2026-12-30T09:34:01+00:00"
}
```

### Failover event (immediately)

Topic: `ayonsaphi/boxes/{box_id}/event` (IoTDA: `$oc/devices/{device_id}/sys/messages/up`)

```json
{
  "box_id": "ayonsaphi-box-001",
  "event_id": "1798364037-1",
  "type": "failover",
  "from_link": "fiber",
  "to_link": "cellular",
  "started_at": "2026-12-30T09:33:51+00:00",
  "switched_at": "2026-12-30T09:33:57+00:00",
  "switch_duration_s": 6.0,
  "reason": "fiber unreachable",
  "lat": 5.3484,
  "lon": -4.0305
}
```

Types: `failover` (fiber → cellular), `failback` (cellular → fiber), `offline`, `online`.

### Home automation (local only)

`ayonsaphi/home/relay/{n}/set` → `ON` / `OFF`; `ayonsaphi/home/relay/{n}/state` (retained).

## 3. Backend (`cloud/`)

MongoDB collections: `boxes` (last state per box), `states` (history), `failovers`, `incidents`.

Area outage: boxes are grouped in ~1.1 km grid cells. When at least `OUTAGE_MIN_BOXES` (default 2) boxes of a cell are off fiber at the same time, an incident is opened; it closes when they are all back on fiber. A single box off fiber is treated as a customer-side problem.

## 4. Evaluation sets

* Failover log (`failover_log.json`) – each switch with its measured duration.
* 20 typical user questions for the voice assistant (`docs/questions-fr.md`), checked against the box state.
