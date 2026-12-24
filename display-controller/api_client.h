#pragma once

#include "frame.h"

// HTTP polling — fallback transport (USE_UDP = false in config.h).
// GET /api/module/{MODULE_ID}: body = packed bits, headers carry colour + brightness.
// Keeps the previous colour/level in *out if a header is missing.
bool apiFetchModuleFrame(Frame* out);
