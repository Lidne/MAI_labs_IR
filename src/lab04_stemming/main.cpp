#include "../lab03_tokenization/text.h"
#include <stdlib.h>
#include <string.h>

struct OneToken {
    ir::Buffer token;
    uint32_t count;
};
static bool save_token(ir::Slice token, void* context, ir::Error* error) {
    OneToken* one = static_cast<OneToken*>(context);
    ++one->count;
    if (one->count > 1) {
        return ir::fail(error, 2, "Ожидается одно слово на строку");
    }
    return ir::assign(&one->token, token, error);
}

int main(int argc, char** argv) {
    if (argc != 3 || strcmp(argv[1], "--profile") != 0 || ir::parse_profile(argv[2]) < 0) {
        fprintf(stderr, "Использование: ir_stem --profile base-v1|stem-ru-v1|stem-en-v1\n");
        return 2;
    }
    int profile = ir::parse_profile(argv[2]);
    char* line = nullptr;
    size_t capacity = 0;
    ssize_t bytes = 0;
    ir::Error error = {};
    int result = 0;
    while ((bytes = getline(&line, &capacity, stdin)) >= 0) {
        if (bytes > 0 && line[bytes - 1] == '\n') {
            --bytes;
        }
        if (bytes > 0 && line[bytes - 1] == '\r') {
            --bytes;
        }
        OneToken one = {};
        ir::Buffer normalized = {};
        bool success = static_cast<uint64_t>(bytes) <= UINT32_MAX &&
                       ir::tokenize({line, static_cast<uint32_t>(bytes)}, save_token, &one, &error);
        if (success && (one.count != 1 || one.token.size != static_cast<uint32_t>(bytes))) {
            success = ir::fail(&error, 2, "Ожидается одно слово без разделителей");
        }
        if (success) {
            success = ir::normalize_token({one.token.data, one.token.size}, profile, &normalized, &error);
        }
        if (success && (fwrite(normalized.data, 1, normalized.size, stdout) != normalized.size || fputc('\n', stdout) == EOF)) {
            success = ir::fail(&error, 3, "Ошибка записи stdout");
        }
        ir::release(&one.token);
        ir::release(&normalized);
        if (!success) {
            fprintf(stderr, "%s\n", error.message[0] ? error.message : "Слишком длинная строка");
            result = error.code ? error.code : 2;
            break;
        }
    }
    if (ferror(stdin)) {
        result = 3;
    }
    free(line);
    if (fflush(stdout) != 0) {
        result = 3;
    }
    return result;
}
