#include "../lab03_tokenization/text.h"
#include "../../build/profiles_generated.h"
#include <string.h>

namespace ir {
static bool is_vowel(uint32_t value) {
    return value == 0x430 || value == 0x435 || value == 0x438 || value == 0x43E ||
           value == 0x443 || value == 0x44B || value == 0x44D || value == 0x44E || value == 0x44F;
}

bool stem_ru(Slice token, Buffer* out, Error* error) {
    uint32_t cursor = 0;
    uint32_t characters = 0;
    uint32_t rv = token.bytes;
    bool russian = true;
    bool vowel_found = false;
    while (cursor < token.bytes) {
        uint32_t value = 0;
        if (!utf8_next(token, &cursor, &value, error)) {
            return false;
        }
        ++characters;
        if (value < 0x430 || value > 0x44F) {
            russian = false;
        }
        if (!vowel_found && is_vowel(value)) {
            rv = cursor;
            vowel_found = true;
        }
    }
    uint32_t retained = token.bytes;
    if (russian && characters >= 4 && vowel_found) {
        // All supported lowercase Russian letters and suffix letters use two UTF-8 bytes.
        for (uint32_t index = 0; index < sizeof(STEM_SUFFIXES) / sizeof(STEM_SUFFIXES[0]); ++index) {
            uint32_t bytes = static_cast<uint32_t>(strlen(STEM_SUFFIXES[index]));
            if (bytes <= token.bytes && token.bytes - bytes >= rv &&
                characters - bytes / 2 >= 3 &&
                memcmp(token.data + token.bytes - bytes, STEM_SUFFIXES[index], bytes) == 0) {
                retained -= bytes;
                break;
            }
        }
    }
    return assign(out, {token.data, retained}, error);
}
}
