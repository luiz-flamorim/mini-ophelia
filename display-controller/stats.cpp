#include "stats.h"

#include <WiFi.h>

#include "config.h"

namespace {

uint32_t windowStartMs = 0;
uint32_t newFrames = 0;
uint32_t resends = 0;
uint32_t dropped = 0;
uint32_t maxGapMs = 0;
uint32_t lastNewMs = 0;
bool haveSeq = false;
uint16_t lastSeq = 0;

}  // namespace

void statsFrame(const Frame& frame) {
  const uint32_t now = millis();

  if (frame.hasSeq && haveSeq) {
    const uint16_t step = static_cast<uint16_t>(frame.seq - lastSeq);  // wraps cleanly
    if (step == 0) {
      resends++;
      return;
    }
    if (step < 1000) {
      dropped += step - 1;  // frames we never saw
    }
  }
  if (frame.hasSeq) {
    haveSeq = true;
    lastSeq = frame.seq;
  }

  if (lastNewMs != 0 && now - lastNewMs > maxGapMs) {
    maxGapMs = now - lastNewMs;
  }
  lastNewMs = now;
  newFrames++;
}

void statsTick() {
  const uint32_t now = millis();
  if (windowStartMs == 0) {
    windowStartMs = now;
    return;
  }
  const uint32_t elapsed = now - windowStartMs;
  if (elapsed < STATS_INTERVAL_MS) return;

  Serial.printf(
      "[stats] %s %.1f fps | max gap %lu ms | dropped %lu | resends %lu | RSSI %d dBm\n",
      USE_UDP ? "udp" : "http",
      newFrames * 1000.0f / elapsed,
      static_cast<unsigned long>(maxGapMs),
      static_cast<unsigned long>(dropped),
      static_cast<unsigned long>(resends),
      WiFi.RSSI());

  windowStartMs = now;
  newFrames = resends = dropped = maxGapMs = 0;
}
