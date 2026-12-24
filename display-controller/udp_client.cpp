#include "udp_client.h"

#include <WiFi.h>
#include <WiFiUdp.h>

#include "config.h"
#include "wifi_link.h"

namespace {

// Keep in sync with camera-processor/udp_push.py
constexpr uint8_t PROTOCOL_VERSION = 2;
constexpr size_t HEADER_BYTES = 13;
constexpr size_t FRAME_BYTES = HEADER_BYTES + BYTES_PER_MODULE;

WiFiUDP udp;
bool listening = false;
uint32_t lastHelloMs = 0;
IPAddress processorIp;

void sendHello() {
  const uint8_t hello[6] = {'D', 'O', 'H', 'L', PROTOCOL_VERSION, MODULE_ID};
  udp.beginPacket(processorIp, PROCESSOR_UDP_PORT);
  udp.write(hello, sizeof(hello));
  udp.endPacket();
  lastHelloMs = millis();
}

}  // namespace

void udpBegin() {
  processorIp.fromString(PROCESSOR_HOST);
}

bool udpPoll(Frame* out) {
  if (!wifiReady()) {
    if (listening) {
      udp.stop();
      listening = false;
    }
    return false;
  }

  if (!listening) {
    // (Re)open after boot or a WiFi drop, and say hello straight away.
    udp.begin(BOARD_UDP_PORT);
    listening = true;
    sendHello();
    Serial.print("UDP: hello → ");
    Serial.print(PROCESSOR_HOST);
    Serial.print(":");
    Serial.println(PROCESSOR_UDP_PORT);
  } else if (millis() - lastHelloMs >= HELLO_INTERVAL_MS) {
    sendHello();
  }

  bool got = false;
  uint8_t buf[FRAME_BYTES + 8];
  while (udp.parsePacket() > 0) {
    const int n = udp.read(buf, sizeof(buf));
    if (n != static_cast<int>(FRAME_BYTES)) continue;
    if (buf[0] != 'D' || buf[1] != 'O' || buf[2] != 'F' || buf[3] != 'R') continue;
    if (buf[4] != PROTOCOL_VERSION || buf[5] != MODULE_ID) continue;

    out->seq = (static_cast<uint16_t>(buf[6]) << 8) | buf[7];
    out->hasSeq = true;
    out->color = (static_cast<uint32_t>(buf[8]) << 16) | (static_cast<uint32_t>(buf[9]) << 8) | buf[10];
    out->level = buf[11];
    out->mode = buf[12];
    memcpy(out->bits, buf + HEADER_BYTES, BYTES_PER_MODULE);
    got = true;  // keep looping: only the newest waiting packet matters
  }
  return got;
}
