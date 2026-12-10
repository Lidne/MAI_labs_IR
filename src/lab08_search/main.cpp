#include "search.h"
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static bool number(const char* text, uint64_t* out) {
    if (!*text || *text == '-') {
        return false;
    }
    for (const char* p = text; *p; ++p) {
        if (*p < '0' || *p > '9') {
            return false;
        }
    }
    errno = 0;
    char* end = nullptr;
    *out = strtoull(text, &end, 10);
    return !errno && !*end;
}

static void escaped(ir::Slice text) {
    for (uint32_t i = 0; i < text.bytes; ++i) {
        switch (text.data[i]) {
            case '\\': fputs("\\\\", stdout); break;
            case '\t': fputs("\\t", stdout); break;
            case '\n': fputs("\\n", stdout); break;
            case '\r': fputs("\\r", stdout); break;
            default: fputc(static_cast<unsigned char>(text.data[i]), stdout);
        }
    }
}

static double now() {
    timespec stamp = {};
    clock_gettime(CLOCK_MONOTONIC, &stamp);
    return stamp.tv_sec + stamp.tv_nsec / 1e9;
}

int main(int argc, char** argv) {
    const char* directory = nullptr;
    uint64_t offset = 0;
    uint64_t limit = UINT64_MAX;
    for (int i = 1; i < argc; ++i) {
        if (!strcmp(argv[i], "--index") && i + 1 < argc) {
            directory = argv[++i];
        } else if (!strcmp(argv[i], "--offset") && i + 1 < argc && number(argv[i + 1], &offset)) {
            ++i;
        } else if (!strcmp(argv[i], "--limit") && i + 1 < argc && number(argv[i + 1], &limit)) {
            ++i;
        } else {
            fputs("Ошибка аргументов ir_search\n", stderr);
            return 2;
        }
    }
    if (!directory) {
        fputs("Нужен --index DIR\n", stderr);
        return 2;
    }
    ir::IndexReader index = {};
    ir::Error error = {};
    double start = now();
    if (!ir::index_open(&index, directory, &error)) {
        fprintf(stderr, "%s\n", error.message);
        return error.code ? error.code : 2;
    }
    fprintf(stderr, "load_seconds=%.9f\n", now() - start);
    char line[8194];
    uint64_t query_number = 0;
    int status = 0;
    while (true) {
        uint32_t size = 0;
        bool overflow = false;
        int character;
        while ((character = fgetc(stdin)) != EOF && character != '\n') {
            if (size < sizeof(line)) {
                line[size++] = static_cast<char>(character);
            } else {
                overflow = true;
            }
        }
        if (character == EOF && size == 0 && !overflow) {
            break;
        }
        if (size && line[size - 1] == '\r') {
            --size;
        }
        printf("BEGIN\t%llu\n", static_cast<unsigned long long>(++query_number));
        ir::DocIdArray result = {};
        error = {};
        start = now();
        bool ok = !overflow && ir::search(&index, {line, size}, &result, &error);
        fprintf(stderr, "query=%llu compute_seconds=%.9f\n", static_cast<unsigned long long>(query_number), now() - start);
        if (!ok) {
            if (overflow) {
                ir::fail(&error, 2, "Превышен лимит 8192 байта");
            }
            printf("ERROR\t%d\t", error.code);
            escaped({error.message, static_cast<uint32_t>(strlen(error.message))});
            putchar('\n');
        } else {
            printf("OK\t%u\n", result.size);
            ir::Buffer title = {};
            ir::Buffer url = {};
            for (uint64_t i = offset; i < result.size && i - offset < limit; ++i) {
                if (!ir::index_document(&index, result.data[i], &title, &url, &error)) {
                    fprintf(stderr, "%s\n", error.message);
                    status = error.code ? error.code : 2;
                    break;
                }
                printf("DOC\t%u\t", result.data[i]);
                escaped({title.data, title.size});
                putchar('\t');
                escaped({url.data, url.size});
                putchar('\n');
            }
            ir::release(&title);
            ir::release(&url);
        }
        ir::release(&result);
        puts("END");
        if (status) {
            break;
        }
    }
    if (ferror(stdin) || fflush(stdout) != 0 || ferror(stdout)) {
        status = 3;
    }
    ir::index_close(&index);
    return status;
}
