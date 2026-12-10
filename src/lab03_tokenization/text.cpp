#include "text.h"
#include "../../build/profiles_generated.h"
#include <string.h>

namespace ir {
bool utf8_next(Slice text, uint32_t* position, uint32_t* codepoint, Error* error) {
    if (*position >= text.bytes) {
        return fail(error, 2, "Неожиданный конец UTF-8");
    }
    uint32_t cursor = *position;
    unsigned char lead = static_cast<unsigned char>(text.data[cursor++]);
    uint32_t value = lead;
    uint32_t extra = 0;
    uint32_t minimum = 0;
    if (lead < 0x80) {
        extra = 0;
    } else if (lead >= 0xC2 && lead <= 0xDF) {
        extra = 1;
        minimum = 0x80;
        value = lead & 0x1F;
    } else if (lead >= 0xE0 && lead <= 0xEF) {
        extra = 2;
        minimum = 0x800;
        value = lead & 0x0F;
    } else if (lead >= 0xF0 && lead <= 0xF4) {
        extra = 3;
        minimum = 0x10000;
        value = lead & 7;
    } else {
        return fail(error, 2, "Некорректный начальный байт UTF-8");
    }
    if (text.bytes - cursor < extra) {
        return fail(error, 2, "Усечённая последовательность UTF-8");
    }
    for (uint32_t index = 0; index < extra; ++index) {
        unsigned char next = static_cast<unsigned char>(text.data[cursor++]);
        if ((next & 0xC0) != 0x80) {
            return fail(error, 2, "Некорректное продолжение UTF-8");
        }
        value = (value << 6) | (next & 0x3F);
    }
    if (value < minimum || value > 0x10FFFF || (value >= 0xD800 && value <= 0xDFFF)) {
        return fail(error, 2, "Недопустимая кодовая точка UTF-8");
    }
    *position = cursor;
    *codepoint = value;
    return true;
}

static bool is_token_character(uint32_t value) {
    return (value >= 'A' && value <= 'Z') || (value >= 'a' && value <= 'z') ||
           (value >= '0' && value <= '9') || (value >= 0x410 && value <= 0x44F) ||
           value == 0x401 || value == 0x451;
}

bool tokenize(Slice text, TokenSink sink, void* context, Error* error) {
    Buffer token = {};
    uint32_t cursor = 0;
    bool success = true;
    while (cursor < text.bytes) {
        uint32_t start = cursor;
        uint32_t value = 0;
        if (!utf8_next(text, &cursor, &value, error)) {
            success = false;
            break;
        }
        if (is_token_character(value)) {
            uint32_t bytes = cursor - start;
            if (bytes > UINT32_MAX - token.size || !reserve(&token, token.size + bytes, error)) {
                if (bytes > UINT32_MAX - token.size) {
                    fail(error, 3, "Переполнение длины токена");
                }
                success = false;
                break;
            }
            memcpy(token.data + token.size, text.data + start, bytes);
            token.size += bytes;
        } else if (value == 0x301 && token.size != 0) {
            continue;
        } else if (token.size != 0) {
            if (!sink({token.data, token.size}, context, error)) {
                success = false;
                break;
            }
            token.size = 0;
        }
    }
    if (success && token.size != 0) {
        success = sink({token.data, token.size}, context, error);
    }
    release(&token);
    return success;
}

bool normalize_token(Slice token, int profile, Buffer* out, Error* error) {
    if (profile < 0 || profile >= PROFILE_COUNT) {
        return fail(error, 2, "Неизвестный профиль нормализации");
    }
    Buffer normalized = {};
    if (!reserve(&normalized, token.bytes, error)) {
        return false;
    }
    uint32_t cursor = 0;
    while (cursor < token.bytes) {
        uint32_t value = 0;
        if (!utf8_next(token, &cursor, &value, error)) {
            release(&normalized);
            return false;
        }
        if (!is_token_character(value)) {
            release(&normalized);
            return fail(error, 2, "Нормализатор ожидает один токен");
        }
        if (value >= 'A' && value <= 'Z') {
            value += 32;
        } else if (value >= 0x410 && value <= 0x42F) {
            value += 32;
        } else if (value == 0x401 || value == 0x451) {
            value = 0x435;
        }
        if (value < 0x80) {
            normalized.data[normalized.size++] = static_cast<char>(value);
        } else {
            normalized.data[normalized.size++] = static_cast<char>(0xC0 | (value >> 6));
            normalized.data[normalized.size++] = static_cast<char>(0x80 | (value & 0x3F));
        }
    }
    bool success = false;
    if (profile == STEM_RU) {
        success = stem_ru({normalized.data, normalized.size}, out, error);
    } else if (profile == STEM_EN) {
        success = stem_en({normalized.data, normalized.size}, out, error);
    } else {
        success = assign(out, {normalized.data, normalized.size}, error);
    }
    release(&normalized);
    return success;
}

const unsigned char* profile_digest(int profile) {
    return profile >= 0 && profile < PROFILE_COUNT ? PROFILE_DIGESTS[profile] : nullptr;
}
const char* profile_name(int profile) {
    static const char* const names[] = {"base-v1", "stem-ru-v1", "stem-en-v1"};
    return profile >= 0 && profile < PROFILE_COUNT ? names[profile] : nullptr;
}
int parse_profile(const char* name) {
    for (int profile = 0; profile < PROFILE_COUNT; ++profile) {
        if (strcmp(name, profile_name(profile)) == 0) {
            return profile;
        }
    }
    return -1;
}
}
