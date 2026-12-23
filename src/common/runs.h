#ifndef IR_RUNS_H
#define IR_RUNS_H
#include "core.h"
namespace ir {
struct RunRecord {
    uint32_t offset;
    uint32_t bytes;
    uint64_t value;
};
struct RunBuilder {
    Buffer arena;
    RunRecord* records;
    uint32_t size;
    uint32_t capacity;
    uint64_t budget;
    bool frequencies;
    const char* directory;
    DocIdArray runs;
    uint32_t next_id;
    uint32_t initial_runs;
    uint64_t temporary_bytes;
};
struct RunCursor {
    FILE* file;
    Buffer term;
    uint64_t value;
    bool present;
};
bool run_add(RunBuilder* builder, Slice term, uint64_t value, Error* error);
bool run_finish(RunBuilder* builder, Buffer* path, Error* error);
void run_release(RunBuilder* builder);
bool run_open(RunCursor* cursor, const char* path, Error* error);
bool run_next(RunCursor* cursor, Error* error);
void run_close(RunCursor* cursor);
} // namespace ir
#endif
