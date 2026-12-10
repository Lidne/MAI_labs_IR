#ifndef IR_TEXT_H
#define IR_TEXT_H
#include "../common/core.h"
namespace ir {
enum Profile { BASE = 0, STEM_RU = 1, STEM_EN = 2, PROFILE_COUNT = 3 };
using TokenSink = bool (*)(Slice token, void* context, Error* error);
bool tokenize(Slice text, TokenSink sink, void* context, Error* error);
bool normalize_token(Slice token, int profile, Buffer* out, Error* error);
bool stem_ru(Slice lower_token, Buffer* out, Error* error);
bool stem_en(Slice lower_token, Buffer* out, Error* error);
bool utf8_next(Slice text, uint32_t* position, uint32_t* codepoint, Error* error);
const unsigned char* profile_digest(int profile);
const char* profile_name(int profile);
int parse_profile(const char* name);
}
#endif
