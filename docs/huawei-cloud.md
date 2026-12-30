# Deploying on Huawei Cloud

Region: AF-Johannesburg (IoTDA, ECS, DDS, OBS). ModelArts Studio MaaS is used for the optional LLM where available for the account.

## 1. IoTDA

1. IoTDA console → create an instance (Standard / free edition) → **Products** → create product `AyonsaPhiBox` (protocol MQTT, data format JSON).
2. Product model: service `AyonsaPhiBox` with properties `active_link` (string), `fiber_up`, `cellular_up` (bool), `fiber_latency_ms`, `cellular_latency_ms`, `signal_dbm`, `lat`, `lon` (decimal), `failovers_total` (int), `outage_started_at`, `operator`, `ts` (string). Commands: `get_state`, `set_relay` (`relay`, `on`), `ask` (`question`).
3. **Devices** → register one device per box (authentication: secret). Keep the `device_id` and the secret.
4. Box config:

```yaml
cloud:
  backend: huawei_iotda
  host: <device access endpoint shown in the IoTDA console>
  port: 8883
  tls: true
  ca_cert: certs/huaweicloud-iot-root-ca.pem   # CA certificate downloaded from the IoTDA console
  device_id: <device_id>
  service_id: AyonsaPhiBox
```

and `export AYONSAPHI_IOTDA_SECRET=<secret>` (or `/etc/ayonsaphi/secrets.env`).

## 2. Backend on ECS

```bash
git clone <repo> && cd ayonsaphi
docker compose up -d mongo api       # or use DDS and set MONGO_URI
```

Set `INGEST_TOKEN` to a long random value.

## 3. Data forwarding

IoTDA → **Rules → Data Forwarding** → create a rule for *Device property reported* (and *Device message reported* for failover events) → target **HTTP/HTTPS push** → `https://<ECS address>/api/ingest`, with header `X-Ingest-Token`. The backend understands the IoTDA push format directly.

Optional: a second forwarding target to OBS to keep raw history.

## 4. Dashboard

```bash
cd dashboard
VITE_API_URL=https://<ECS address> npm run build
```

Serve `dashboard/dist` (OBS static website or nginx on the ECS). This URL is the demo link for the jury.

## 5. LLM (optional)

In ModelArts Studio MaaS, create an API key for a chat model, then:

```yaml
assistant:
  llm_base_url: <OpenAI-compatible base URL from MaaS>
  llm_model: <model name>
```

and `export AYONSAPHI_LLM_API_KEY=<key>`. Without it, the assistant answers with its local rules (works offline).
