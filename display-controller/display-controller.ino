#include "api_client.h"
#include "config.h"
#include "display_renderer.h"
#include "frame.h"
#include "stats.h"
#include "udp_client.h"
#include "wifi_link.h"

// Latest frame; colour/level persist between HTTP frames that lack headers.
Frame frame = {{0}, DEFAULT_COLOR, DEFAULT_LEVEL, BOARD_LIVE, 0, false};

void setup() {
  Serial.begin(115200);
  delay(1000);  // give USB CDC time to connect

  Serial.println("Mini Dig Ophelia display-controller");
  Serial.printf("Module ID: %u | grid %u x %u | payload %u bytes\n",
                MODULE_ID, MODULE_ROWS, MODULE_COLS, BYTES_PER_MODULE);
  Serial.printf("Transport: %s\n", USE_UDP ? "UDP push" : "HTTP poll");

  displayBegin();  // boot test, then the LED task (fades out when frames stop)
  wifiBegin();
  if (USE_UDP) {
    udpBegin();
  }
}

void loop() {
  if (USE_UDP) {
    // Push: check for waiting packets ~1000×/s; never blocks.
    if (udpPoll(&frame)) {
      displaySubmitFrame(frame.bits, frame.color, frame.level, frame.mode);
      statsFrame(frame);
    }
    delay(1);
  } else {
    // Fallback: ask the processor for the latest frame.
    if (apiFetchModuleFrame(&frame)) {
      displaySubmitFrame(frame.bits, frame.color, frame.level, frame.mode);
      statsFrame(frame);
    }
    delay(POLL_INTERVAL_MS);
  }
  statsTick();
}
