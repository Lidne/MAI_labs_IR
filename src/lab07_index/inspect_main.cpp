#include "format.h"
#include "index.h"
#include <string.h>
int main(int argc, char** argv) {
    const char* directory = nullptr;
    bool verify = false, dump = false;
    for (int i = 1; i < argc; ++i) {
        if (!strcmp(argv[i], "--index") && i + 1 < argc) {
            directory = argv[++i];
        } else if (!strcmp(argv[i], "--verify")) {
            verify = true;
        } else if (!strcmp(argv[i], "--dump")) {
            dump = true;
        } else {
            fprintf(stderr, "Неверные аргументы inspect\n");
            return 2;
        }
    }
    if (!directory) {
        fprintf(stderr, "Использование: ir_inspect --index DIR [--verify] [--dump]\n");
        return 2;
    }
    ir::Error error{};
    ir::IndexReader reader{};
    bool ok = ir::index_open(&reader, directory, &error);
    if (ok && verify) {
        ok = ir::index_verify(&reader, &error);
    }
    if (ok && dump) {
        ok = ir::index_dump(&reader, stdout, &error);
    }
    if (ok && !dump) {
        printf("OK\tdocuments\t%u\n", reader.document_count);
    }
    ir::index_close(&reader);
    if (!ok) {
        fprintf(stderr, "%s\n", error.message);
        return error.code ? error.code : 2;
    }
    return ferror(stdout) ? 3 : 0;
}
