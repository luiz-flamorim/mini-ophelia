#pragma once

#include <Arduino.h>

// Start WiFi (station mode, no power save) and wait up to WIFI_CONNECT_TIMEOUT_MS.
void wifiBegin();
// True when connected. Never blocks: while disconnected it retries in the
// background every few seconds and logs connect/disconnect once each.
bool wifiReady();
