#include "wifi_link.h"

#include <WiFi.h>

#include "config.h"

namespace {

constexpr uint32_t RETRY_MS = 5000;
bool wasConnected = false;
uint32_t lastRetryMs = 0;

}  // namespace

void wifiBegin() {
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);       // no modem sleep: much lower, steadier latency
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  // TX power must be set after the WiFi driver has started (after begin()).
  WiFi.setTxPower(WIFI_TX_POWER);

  Serial.print("WiFi connecting");
  const uint32_t start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < WIFI_CONNECT_TIMEOUT_MS) {
    delay(250);
    Serial.print(".");
  }
  Serial.println();
  wifiReady();  // logs the result
}

bool wifiReady() {
  const bool connected = WiFi.status() == WL_CONNECTED;
  if (connected != wasConnected) {
    if (connected) {
      Serial.print("WiFi connected: ");
      Serial.print(WiFi.localIP());
      Serial.print("  RSSI ");
      Serial.print(WiFi.RSSI());
      Serial.println(" dBm");
    } else {
      Serial.println("WiFi disconnected — retrying in the background");
    }
    wasConnected = connected;
  }
  if (!connected && millis() - lastRetryMs > RETRY_MS) {
    lastRetryMs = millis();
    WiFi.reconnect();
  }
  return connected;
}
