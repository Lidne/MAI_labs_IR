#include "../lab03_tokenization/text.h"
#include "index.h"
#include <stdlib.h>
#include <string.h>
namespace ir {
bool build_index(const char*, const char*, const unsigned char*, int, uint64_t, Error*);
}
int main(int argc, char** argv) {
    const char* corpus = nullptr;
    const char* output = nullptr;
    const char* sha = nullptr;
    int profile = -1;
    uint64_t budget = 256;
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
        } else if (!strcmp(key, "--snapshot-sha")) {
            sha = argv[i];
        } else if (!strcmp(key, "--profile")) {
            profile = ir::parse_profile(argv[i]);
        } else if (!strcmp(key, "--memory-mib")) {
            char* end = nullptr;
            budget = strtoull(argv[i], &end, 10);
            valid =
                argv[i][0] >= '0' && argv[i][0] <= '9' && end && !*end && budget && budget <= 4096;
        } else {
            valid = false;
        }
    }
    unsigned char digest[32]{};
    if (!sha || strlen(sha) != 64) {
        valid = false;
    }
    for (unsigned i = 0; valid && i < 32; ++i) {
        unsigned value = 0;
        for (unsigned j = 0; j < 2; ++j) {
            char c = sha[2 * i + j];
            unsigned v = c >= '0' && c <= '9'   ? c - '0'
                         : c >= 'a' && c <= 'f' ? c - 'a' + 10
                         : c >= 'A' && c <= 'F' ? c - 'A' + 10
                                                : 99;
            if (v > 15) {
                valid = false;
            }
            value = value * 16 + v;
        }
        digest[i] = static_cast<unsigned char>(value);
    }
    if (!valid || !corpus || !output || profile < 0) {
        fprintf(stderr, "Использование: ir_index --corpus FILE --snapshot-sha HEX --profile NAME "
                        "--memory-mib N --out DIR\n");
        return 2;
    }
    ir::Error error{};
    if (!ir::build_index(corpus, output, digest, profile, budget * 1024 * 1024, &error)) {
        fprintf(stderr, "%s\n", error.message);
        return error.code ? error.code : 3;
    }
    return 0;
}
