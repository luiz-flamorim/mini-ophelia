#pragma once

#include "frame.h"

// Link quality on the serial monitor every STATS_INTERVAL_MS, e.g.
//   [stats] udp 23.4 fps | max gap 61 ms | dropped 0 | resends 3 | RSSI -54 dBm
// fps / gap count NEW frames only (UDP resends of the same frame are listed apart).
void statsFrame(const Frame& frame);
void statsTick();
