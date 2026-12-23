#include "frequencies.h"
#include <stdlib.h>
#include <string.h>

int main(int argc, char** argv) {
    const char* corpus = nullptr;
    const char* output = nullptr;
    uint64_t memory = 256;
    bool valid = true;
    for (int i = 1; i < argc && valid; ++i) {
        const char* key = argv[i];
        if (++i >= argc) {
            valid = false;
            break;
        }
        if (!strcmp(key, "--corpus")) {
            corpus = argv[i];
        } else if (!strcmp(key, "--out")) {
            output = argv[i];
        } else if (!strcmp(key, "--profile")) {
            valid = !strcmp(argv[i], "base-v1");
        } else if (!strcmp(key, "--memory-mib")) {
            char* end = nullptr;
            memory = strtoull(argv[i], &end, 10);
            valid =
                argv[i][0] >= '0' && argv[i][0] <= '9' && end && !*end && memory && memory <= 4096;
        } else {
            valid = false;
        }
    }
    if (!valid || !corpus || !output) {
        fprintf(
            stderr,
            "Использование: ir_freq --corpus FILE --profile base-v1 --out FILE [--memory-mib N]\n");
        return 2;
    }
    ir::Error error{};
    if (!ir::frequencies(corpus, output, memory * 1024 * 1024, &error)) {
        fprintf(stderr, "%s\n", error.message);
        return error.code ? error.code : 3;
    }
    return 0;
}
