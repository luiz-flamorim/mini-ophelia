#pragma once

#include "frame.h"

// UDP push (default transport). The board says HELLO to the processor every
// HELLO_INTERVAL_MS; the processor sends each frame back the moment it's ready.
// Protocol: see camera-processor/udp_push.py and the README.
void udpBegin();
// Non-blocking. Drains every waiting packet and returns true with the newest
// frame for this module, or false if nothing arrived.
bool udpPoll(Frame* out);
