#include "api_client.h"

#include <HTTPClient.h>
#include <WiFi.h>

#include "config.h"
#include "wifi_link.h"

namespace {

constexpr const char* COLOR_HEADER = "X-Display-Color";
constexpr const char* BRIGHTNESS_HEADER = "X-Display-Brightness";
constexpr const char* MODE_HEADER = "X-Display-Mode";  // live | id | off

HTTPClient http;

// "FFAA00" → 0xFFAA00. Returns false if not exactly 6 hex digits.
bool parseHexColor(const String& text, uint32_t* out) {
  if (text.length() != 6) {
    return false;
  }
  uint32_t value = 0;
  for (size_t i = 0; i < 6; i++) {
    const char c = text[i];
    uint8_t nibble;
    if (c >= '0' && c <= '9') {
      nibble = c - '0';
    } else if (c >= 'a' && c <= 'f') {
      nibble = c - 'a' + 10;
    } else if (c >= 'A' && c <= 'F') {
      nibble = c - 'A' + 10;
    } else {
      return false;
    }
    value = (value << 4) | nibble;
  }
  *out = value;
  return true;
}

}  // namespace

bool apiFetchModuleFrame(Frame* out) {
  if (!wifiReady()) {
    return false;
  }

  char url[128];
  snprintf(url, sizeof(url), "http://%s:%u/api/module/%u", PROCESSOR_HOST, PROCESSOR_PORT, MODULE_ID);

  // The processor speaks HTTP/1.0 (Python http.server default) and closes the
  // socket after every response — open a fresh connection every poll.
  http.setReuse(false);
  http.setConnectTimeout(HTTP_TIMEOUT_MS);  // fail fast when the server is down
  http.setTimeout(HTTP_TIMEOUT_MS);
  http.begin(url);
  const char* headerKeys[] = {COLOR_HEADER, BRIGHTNESS_HEADER, MODE_HEADER};
  http.collectHeaders(headerKeys, 3);

  const int httpCode = http.GET();
  if (httpCode != HTTP_CODE_OK) {
    Serial.printf("HTTP error %d for %s\n", httpCode, url);
    http.end();
    return false;
  }

  if (http.getSize() != static_cast<int>(BYTES_PER_MODULE)) {
    Serial.printf("Unexpected payload size: %d (expected %u)\n", http.getSize(), BYTES_PER_MODULE);
    http.end();
    return false;
  }

  uint32_t color;
  if (parseHexColor(http.header(COLOR_HEADER), &color)) {
    out->color = color;
  }
  const String level = http.header(BRIGHTNESS_HEADER);
  if (level.length() > 0) {
    out->level = static_cast<uint8_t>(constrain(level.toInt(), 0, 255));
  }

  const String mode = http.header(MODE_HEADER);
  out->mode = mode == "id" ? BOARD_SHOW_ID : mode == "off" ? BOARD_OFF : BOARD_LIVE;

  WiFiClient* stream = http.getStreamPtr();
  size_t received = 0;
  while (received < BYTES_PER_MODULE && http.connected()) {
    const int chunk = stream->readBytes(out->bits + received, BYTES_PER_MODULE - received);
    if (chunk <= 0) {
      break;
    }
    received += static_cast<size_t>(chunk);
  }
  http.end();

  if (received != BYTES_PER_MODULE) {
    Serial.printf("Incomplete payload: %u\n", received);
    return false;
  }
  out->hasSeq = false;
  return true;
}
