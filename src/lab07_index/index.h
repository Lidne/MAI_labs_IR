#ifndef IR_INDEX_H
#define IR_INDEX_H
#include "../common/core.h"
namespace ir {
bool build_index(const char* corpus, const char* output, const unsigned char* sha, int profile,
                 uint64_t budget, Error* error);
struct IndexReader { void* state; uint32_t document_count; int profile; };
bool index_open(IndexReader* reader, const char* directory, Error* error);
void index_close(IndexReader* reader);
bool index_lookup(IndexReader* reader, Slice term, DocIdArray* out, Error* error);
bool index_document(IndexReader* reader, uint32_t id, Buffer* title, Buffer* url, Error* error);
bool index_verify(IndexReader* reader, Error* error);
}
#endif
