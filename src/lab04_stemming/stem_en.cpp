#include "../lab03_tokenization/text.h"
#include "../../build/profiles_generated.h"
#include <string.h>

namespace ir {
static bool ordinary_vowel(char letter) {
    return letter == 'a' || letter == 'e' || letter == 'i' || letter == 'o' || letter == 'u';
}

// Y alternates consonant/vowel after the preceding letter; the first Y is a consonant.
static bool consonant_at(const Buffer& word, uint32_t position) {
    bool invert = false;
    while (position > 0 && word.data[position] == 'y') {
        invert = !invert;
        --position;
    }
    bool consonant = !ordinary_vowel(word.data[position]);
    return invert ? !consonant : consonant;
}

// Count VC boundaries in the prefix: [C](VC)^m[V]. No recursion on long Y sequences.
static uint32_t measure(const Buffer& word, uint32_t length) {
    uint32_t count = 0;
    bool previous_consonant = true;
    for (uint32_t index = 0; index < length; ++index) {
        char letter = word.data[index];
        bool consonant =
            letter == 'y' ? (index == 0 || !previous_consonant) : !ordinary_vowel(letter);
        if (index != 0 && consonant && !previous_consonant) {
            ++count;
        }
        previous_consonant = consonant;
    }
    return count;
}

static bool contains_vowel(const Buffer& word, uint32_t length) {
    bool previous_consonant = true;
    for (uint32_t index = 0; index < length; ++index) {
        char letter = word.data[index];
        bool consonant =
            letter == 'y' ? (index == 0 || !previous_consonant) : !ordinary_vowel(letter);
        if (!consonant) {
            return true;
        }
        previous_consonant = consonant;
    }
    return false;
}

static bool ends_with(const Buffer& word, const char* suffix, uint32_t* prefix) {
    uint32_t bytes = static_cast<uint32_t>(strlen(suffix));
    if (bytes > word.size || memcmp(word.data + word.size - bytes, suffix, bytes)) {
        return false;
    }
    *prefix = word.size - bytes;
    return true;
}

static bool double_consonant(const Buffer& word) {
    return word.size >= 2 && word.data[word.size - 1] == word.data[word.size - 2] &&
           consonant_at(word, word.size - 1);
}

static bool short_cvc(const Buffer& word, uint32_t length) {
    if (length < 3) {
        return false;
    }
    char final = word.data[length - 1];
    return final != 'w' && final != 'x' && final != 'y' && consonant_at(word, length - 3) &&
           !consonant_at(word, length - 2) && consonant_at(word, length - 1);
}

static void replace_suffix(Buffer* word, uint32_t prefix, const char* replacement) {
    uint32_t bytes = static_cast<uint32_t>(strlen(replacement));
    // Every rule is non-expanding relative to the original input. assign reserved input+1.
    memcpy(word->data + prefix, replacement, bytes);
    word->size = prefix + bytes;
}

static void apply_table(Buffer* word, const EnglishSuffixRule* rules, uint32_t count,
                        uint32_t minimum_measure, bool ion_condition) {
    for (uint32_t index = 0; index < count; ++index) {
        uint32_t prefix = 0;
        if (ends_with(*word, rules[index].suffix, &prefix)) {
            bool allowed = measure(*word, prefix) >= minimum_measure;
            if (ion_condition && !strcmp(rules[index].suffix, "ion")) {
                allowed = allowed && prefix != 0 &&
                          (word->data[prefix - 1] == 's' || word->data[prefix - 1] == 't');
            }
            if (allowed) {
                replace_suffix(word, prefix, rules[index].replacement);
            }
            // Longest textual suffix wins even when its condition fails.
            return;
        }
    }
}

bool stem_en(Slice token, Buffer* out, Error* error) {
    if (!assign(out, token, error)) {
        return false;
    }
    for (uint32_t index = 0; index < token.bytes; ++index) {
        if (token.data[index] < 'a' || token.data[index] > 'z') {
            return true;
        }
    }
    if (out->size <= 2) {
        return true;
    }
    apply_table(out, EN_STEP1A, sizeof(EN_STEP1A) / sizeof(EN_STEP1A[0]), 0, false);

    uint32_t prefix = 0;
    bool removed = false;
    if (ends_with(*out, "eed", &prefix)) {
        if (measure(*out, prefix) > 0) {
            replace_suffix(out, prefix, "ee");
        }
    } else if ((ends_with(*out, "ed", &prefix) || ends_with(*out, "ing", &prefix)) &&
               contains_vowel(*out, prefix)) {
        out->size = prefix;
        removed = true;
    }
    if (removed) {
        if (ends_with(*out, "at", &prefix) || ends_with(*out, "bl", &prefix) ||
            ends_with(*out, "iz", &prefix)) {
            out->data[out->size++] = 'e';
        } else if (double_consonant(*out)) {
            char final = out->data[out->size - 1];
            if (final != 'l' && final != 's' && final != 'z') {
                --out->size;
            }
        } else if (measure(*out, out->size) == 1 && short_cvc(*out, out->size)) {
            out->data[out->size++] = 'e';
        }
    }
    if (ends_with(*out, "y", &prefix) && contains_vowel(*out, prefix)) {
        replace_suffix(out, prefix, "i");
    }
    apply_table(out, EN_STEP2, sizeof(EN_STEP2) / sizeof(EN_STEP2[0]), 1, false);
    apply_table(out, EN_STEP3, sizeof(EN_STEP3) / sizeof(EN_STEP3[0]), 1, false);
    apply_table(out, EN_STEP4, sizeof(EN_STEP4) / sizeof(EN_STEP4[0]), 2, true);
    if (ends_with(*out, "e", &prefix)) {
        uint32_t value = measure(*out, prefix);
        if (value > 1 || (value == 1 && !short_cvc(*out, prefix))) {
            out->size = prefix;
        }
    }
    if (out->size != 0 && out->data[out->size - 1] == 'l' && double_consonant(*out) &&
        measure(*out, out->size) > 1) {
        --out->size;
    }
    out->data[out->size] = 0;
    return true;
}
} // namespace ir
