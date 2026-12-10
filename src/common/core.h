#ifndef IR_CORE_H
#define IR_CORE_H
#include <stdint.h>
#include <stdio.h>
namespace ir {
struct Slice { const char* data; uint32_t bytes; };
struct Buffer { char* data; uint32_t size; uint32_t capacity; };
struct Error { int code; char message[256]; };
bool fail(Error* error, int code, const char* message);
bool reserve(Buffer* buffer, uint32_t capacity, Error* error);
bool assign(Buffer* buffer, Slice value, Error* error);
void release(Buffer* buffer);
int compare(Slice left, Slice right);
struct DocIdArray { uint32_t* data; uint32_t size; uint32_t capacity; };
bool append(DocIdArray* array, uint32_t value, Error* error);
void release(DocIdArray* array);
struct Document { uint32_t id; Buffer title; Buffer url; Buffer source; Buffer text; };
struct CorpusReader { FILE* file; uint64_t count; uint64_t read_count; };
bool corpus_open(CorpusReader* reader, const char* path, Error* error);
bool corpus_next(CorpusReader* reader, Document* doc, Error* error);
void corpus_close(CorpusReader* reader);
void release(Document* doc);
bool read_u32(FILE* file, uint32_t* value, Error* error);
bool read_u64(FILE* file, uint64_t* value, Error* error);
bool write_u32(FILE* file, uint32_t value, Error* error);
bool write_u64(FILE* file, uint64_t value, Error* error);
}
#endif
