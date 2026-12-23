#pragma once
#include "../common/core.h"

namespace ir {
bool frequencies(const char* corpus, const char* output, uint64_t budget, Error* error);
}
