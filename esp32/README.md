# ESP32 relay board

1. Arduino IDE → install the ESP32 board package and the **PubSubClient** library.
2. Open `ayonsaphi_relay/ayonsaphi_relay.ino`, set `WIFI_SSID`, `WIFI_PASSWORD`, `MQTT_HOST` (the Raspberry Pi address) and the relay GPIO pins.
3. Board "ESP32 Dev Module" → Upload.

Test from the Pi:

```bash
mosquitto_pub -t ayonsaphi/home/relay/1/set -m ON
mosquitto_sub -t 'ayonsaphi/home/relay/+/state' -v
```

Safety: relays switch mains voltage. Use a relay module with isolation, a proper enclosure, and have the 230 V wiring done or checked by a qualified person.
