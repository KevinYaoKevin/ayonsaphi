/*
  AyonsaPhi - ESP32 relay board (4 channels)

  Connects to the box Wi-Fi and to the Mosquitto broker running on the
  Raspberry Pi. Listens on   ayonsaphi/home/relay/<n>/set   ("ON"/"OFF")
  and publishes the real state (retained) on   ayonsaphi/home/relay/<n>/state.

  Libraries (Arduino IDE > Library Manager): PubSubClient (Nick O'Leary).
  Board: "ESP32 Dev Module".
*/

#include <WiFi.h>
#include <PubSubClient.h>

// ---- settings: edit before flashing --------------------------------------
const char* WIFI_SSID     = "AyonsaPhi";
const char* WIFI_PASSWORD = "change-me";
const char* MQTT_HOST     = "192.168.50.1";   // Raspberry Pi address on the box LAN
const uint16_t MQTT_PORT  = 1883;
const char* TOPIC_PREFIX  = "ayonsaphi/home";
const char* DEVICE_ID     = "esp32-relay-01";

// Relay channels 1..4 -> GPIO pins. Most relay modules are active LOW.
const int RELAY_PINS[4]   = {26, 27, 25, 33};
const bool ACTIVE_LOW     = true;
// ---------------------------------------------------------------------------

WiFiClient wifi;
PubSubClient mqtt(wifi);
bool relayState[4] = {false, false, false, false};

void writeRelay(int idx, bool on) {
  relayState[idx] = on;
  digitalWrite(RELAY_PINS[idx], (on ^ ACTIVE_LOW) ? HIGH : LOW);
}

void publishState(int idx) {
  char topic[64];
  snprintf(topic, sizeof(topic), "%s/relay/%d/state", TOPIC_PREFIX, idx + 1);
  mqtt.publish(topic, relayState[idx] ? "ON" : "OFF", true);
}

void onMessage(char* topic, byte* payload, unsigned int length) {
  // Expected topic: <prefix>/relay/<n>/set
  String t(topic);
  int start = t.indexOf("/relay/") + 7;
  int end = t.indexOf("/set");
  if (start < 7 || end < 0) return;
  int n = t.substring(start, end).toInt();
  if (n < 1 || n > 4) return;

  String msg;
  for (unsigned int i = 0; i < length; i++) msg += (char)payload[i];
  msg.trim();
  msg.toUpperCase();
  if (msg == "ON" || msg == "OFF") {
    writeRelay(n - 1, msg == "ON");
    publishState(n - 1);
  }
}

void connectWifi() {
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  unsigned long t0 = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t0 < 20000) delay(250);
}

void connectMqtt() {
  char willTopic[64];
  snprintf(willTopic, sizeof(willTopic), "%s/devices/%s/online", TOPIC_PREFIX, DEVICE_ID);
  while (!mqtt.connected()) {
    if (mqtt.connect(DEVICE_ID, willTopic, 1, true, "false")) {
      mqtt.publish(willTopic, "true", true);
      char sub[64];
      snprintf(sub, sizeof(sub), "%s/relay/+/set", TOPIC_PREFIX);
      mqtt.subscribe(sub, 1);
      for (int i = 0; i < 4; i++) publishState(i);
    } else {
      delay(2000);
    }
  }
}

void setup() {
  for (int i = 0; i < 4; i++) {
    pinMode(RELAY_PINS[i], OUTPUT);
    writeRelay(i, false);  // safe state at boot
  }
  connectWifi();
  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  mqtt.setCallback(onMessage);
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) connectWifi();
  if (!mqtt.connected()) connectMqtt();
  mqtt.loop();
}
