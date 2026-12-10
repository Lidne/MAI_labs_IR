#ifndef IR_FORMAT_H
#define IR_FORMAT_H
#include "index.h"
namespace ir {
uint32_t get32(const unsigned char* p);
uint64_t get64(const unsigned char* p);
bool index_header(FILE* f, unsigned kind, const unsigned char* snapshot, int profile,
                  uint64_t count, Error* e);
bool index_dump(IndexReader* reader, FILE* out, Error* error);
} // namespace ir
#endif
