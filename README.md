# AyonsaPhi

**Smart Internet box: automatic fiber → 4G/5G failover, live outage map for operators, local voice assistant and home automation.**

Huawei ICT Competition 2026–2027 · Innovation Competition · Northern Africa · Team AyonsaPhi (Côte d'Ivoire)

A product of **Ayonsa Phi**, an Ivorian engineering and technology startup founded in Abidjan by Kevin Aidoo, mechatronics engineer.

**🌐 Website: [ayonsaphi.vercel.app](https://ayonsaphi.vercel.app)** · 🎬 [Explainer film](docs/media/ayonsaphi-film-fr.mp4) · 🔧 [Prototype demo](docs/media/demo-voice-relay.mp4) · 🧊 [3D model](hardware/enclosure/Box-AyonsaPhi.stl)

![AyonsaPhi box, 3D render](docs/media/3d/r-34avant.jpg)

| Working prototype | Inside the 3D enclosure | Exploded view |
|---|---|---|
| ![](docs/media/prototype.jpg) | ![](docs/media/3d/r-interieur.jpg) | ![](docs/media/3d/r-eclatee.jpg) |

> 🇫🇷 Résumé : AyonsaPhi est une box Internet sur Raspberry Pi 5. Quand la fibre tombe, elle bascule toute seule sur la 4G, prévient l'utilisateur à la voix, et chaque box devient un capteur réseau : l'opérateur voit les pannes de zone en direct sur une carte. La voix reste sur la box.

---

## Why

Fiber outages are frequent and long. During an outage a home or a small business loses Internet, calls customer service, and gets no clear answer. Existing failover routers only switch the line. AyonsaPhi adds three things no box combines:

1. **A voice assistant that tells the truth** – it answers from the box's measured state only ("the fiber is down since 12 minutes, you are on 4G"), never invents a repair time, and controls the lights.
2. **Every box is a network sensor** – boxes report their link state; when several boxes of the same area fall back to 4G together, the operator dashboard opens an *area outage* on the map.
3. **Works with any fiber line and any SIM card.**

## Repository

| Folder | What it is |
|---|---|
| [`box/`](box) | Python program running on the Raspberry Pi 5: failover, modem (SIM7600G-H), telemetry, offline queue, home automation, voice assistant, local API. Runs in **simulation mode** on any laptop. |
| [`esp32/`](esp32) | Arduino firmware for the ESP32 4-relay board (MQTT). |
| [`cloud/`](cloud) | Operator backend (Flask + MongoDB): ingestion over MQTT or Huawei IoTDA HTTP forwarding, area-outage detection, REST API. Fleet simulator. |
| [`dashboard/`](dashboard) | Operator dashboard (React + TypeScript + Vite + Leaflet): map, link states, area outages, failovers. |
| [`site/`](site) | Company website (static HTML, deployed on Vercel with **Root Directory = `site`**). |
| [`hardware/enclosure/`](hardware/enclosure) | 3D model of the final enclosure: STEP (CAD) and STL (3D printing). |
| [`docs/`](docs) | Architecture, data formats, Huawei Cloud deployment, demo video. |

## Explainer film

[▶ Watch the explainer film (French, 1 min 51)](docs/media/ayonsaphi-film-fr.mp4)

## Product design

The final enclosure is modelled in 3D for production: four adjustable 4G antennas, two speakers for the voice assistant, three status lights (fiber, 4G, alert), a 160 × 160 mm footprint, and the Ayonsa Phi logo on the lid with the motto *"Votre sourire, notre héritage"* (Your smile, our heritage).

| Three-quarter back | Inside, lid removed | Exploded view |
|---|---|---|
| ![](docs/media/3d/r-34arriere.jpg) | ![](docs/media/3d/r-interieur.jpg) | ![](docs/media/3d/r-eclatee.jpg) |

All views: [`docs/media/3d/`](docs/media/3d). Model files: [`hardware/enclosure/Box-AyonsaPhi.step`](hardware/enclosure/Box-AyonsaPhi.step) and [`Box-AyonsaPhi.stl`](hardware/enclosure/Box-AyonsaPhi.stl) (millimetres).

## Architecture

```
 Fiber ONT ──eth0──┐                                   Huawei Cloud (AF-Johannesburg)
                   │   Raspberry Pi 5 (box/)          ┌──────────────────────────────────┐
 SIM7600G-H ─wwan0─┤   • failover (2 s checks)  MQTT  │ IoTDA ─► data forwarding (HTTP)   │
   4G + GPS        │   • telemetry + offline   ──────►│   ─► ECS: cloud/api (Flask)       │
                   │     queue                  TLS   │        ─► DDS (MongoDB)           │
 ESP32 relays ◄─MQTT─ • home automation               │   ─► OBS (logs, exports)          │
 Mic / speaker ◄──── • voice: Vosk/Whisper ► rules /  │ ModelArts Studio MaaS (LLM, opt.) │
                   │   LLM ► Piper                    └───────────────┬──────────────────┘
                   └── local API :8080                                ▼
                                                          dashboard/ (operator)
```

Details: [`docs/architecture.md`](docs/architecture.md).

## Quick start (laptop, no hardware)

Requirements: Python 3.10+, Node 18+. Docker is optional.

```bash
# 1. Backend
cd cloud
pip install -r requirements.txt
MONGO_URI=mongomock://local python -m api.server          # in-memory DB, port 5000
#   or with real MongoDB + Mosquitto:  docker compose up -d   (from the repo root)

# 2. Simulated fleet around Abidjan (30 boxes), then an outage in Cocody
python simulator.py --boxes 30
python simulator.py --boxes 30 --outage cocody

# 3. Dashboard
cd ../dashboard && npm install && npm run dev               # http://localhost:5173

# 4. One simulated box
cd ../box
pip install -r requirements.txt
cp config.example.yaml config.yaml
python -m ayonsaphi_box run --config config.yaml           # local API on :8080
curl -X POST localhost:8080/api/sim/fiber -d '{"up": false}'   # cut the fiber
curl localhost:8080/api/state                                   # -> active: "cellular"
curl -X POST localhost:8080/api/ask -d '{"question": "Pourquoi Internet est lent ?"}'
curl -X POST localhost:8080/api/sim/fiber -d '{"up": true}'    # fiber back -> failback
```

To send the box data to the backend over MQTT, start a broker (`docker compose up -d mosquitto`) and run the API with `--mqtt-host localhost`.

## On the Raspberry Pi 5

```bash
sudo apt install python3-venv iproute2 iputils-ping
python3 -m venv /opt/ayonsaphi/venv && /opt/ayonsaphi/venv/bin/pip install -r box/requirements.txt pyserial
sudo mkdir -p /etc/ayonsaphi && sudo cp box/config.example.yaml /etc/ayonsaphi/config.yaml   # set mode: hardware
sudo cp box/deploy/ayonsaphi-box.service /etc/systemd/system/ && sudo systemctl enable --now ayonsaphi-box
```

Voice (optional): `pip install vosk sounddevice`, a French Vosk model and Piper with a French voice; see `box/ayonsaphi_box/voice/audio.py`.

## Huawei Cloud

Set `cloud.backend: huawei_iotda` with the device ID / secret from the IoTDA console (secret via `AYONSAPHI_IOTDA_SECRET`, never committed). The box then authenticates with the IoTDA formula and reports properties on `$oc/devices/{device_id}/sys/properties/report`. A data-forwarding rule pushes the reports to `POST /api/ingest` on the ECS backend, which already understands the IoTDA format. Steps: [`docs/huawei-cloud.md`](docs/huawei-cloud.md).

The first prototype was validated with AWS IoT services; the `mqtt` backend (TLS + client certificates) is kept for that. AyonsaPhi is being migrated to Huawei Cloud.

## Tests

```bash
cd box && python -m pytest -q      # failover state machine, IoTDA auth, modem parsing, queue, assistant
cd cloud && python -m pytest -q    # ingestion, IoTDA forwarding, area outages, stats
```

Note: figures produced by `simulator.py` (e.g. switching times in the dashboard) are simulated. Figures measured on the real prototype are reported separately in the entry form.

## Data and privacy

The cloud only receives anonymous technical data: link state, latency, signal, failover events, box position (for the outage map). No audio, no browsing data, no personal data. Voice is processed on the box.

## Team

AyonsaPhi – Côte d'Ivoire. License: [MIT](LICENSE).
