#include "text.h"
#include <string.h>
#include <inttypes.h>
#include <time.h>

struct Statistics {
    uint64_t tokens;
    uint64_t bytes;
    uint64_t characters;
    uint32_t document;
    bool dump;
};
static bool count_token(ir::Slice token, void* context, ir::Error* error) {
    Statistics* stats = static_cast<Statistics*>(context);
    uint32_t cursor = 0;
    uint64_t characters = 0;
    while (cursor < token.bytes) {
        uint32_t value = 0;
        if (!ir::utf8_next(token, &cursor, &value, error)) {
            return false;
        }
        ++characters;
    }
    if (stats->tokens == UINT64_MAX || stats->bytes > UINT64_MAX - token.bytes || stats->characters > UINT64_MAX - characters) {
        return ir::fail(error, 3, "Переполнение статистики токенов");
    }
    ++stats->tokens;
    stats->bytes += token.bytes;
    stats->characters += characters;
    if (stats->dump && (printf("%u\t", stats->document) < 0 || fwrite(token.data, 1, token.bytes, stdout) != token.bytes || fputc('\n', stdout) == EOF)) {
        return ir::fail(error, 3, "Ошибка записи дампа токенов");
    }
    return true;
}
static double now() {
    timespec time = {};
    clock_gettime(CLOCK_MONOTONIC, &time);
    return static_cast<double>(time.tv_sec) + static_cast<double>(time.tv_nsec) / 1e9;
}
int main(int argc, char** argv) {
    const char* corpus = nullptr;
    const char* stats_path = nullptr;
    bool dump = false;
    for (int index = 1; index < argc; ++index) {
        if (strcmp(argv[index], "--corpus") == 0 && index + 1 < argc && !corpus) {
            corpus = argv[++index];
        } else if (strcmp(argv[index], "--stats") == 0 && index + 1 < argc && !stats_path) {
            stats_path = argv[++index];
        } else if (strcmp(argv[index], "--dump") == 0 && !dump) {
            dump = true;
        } else {
            fprintf(stderr, "Неизвестный или повторный аргумент\n");
            return 2;
        }
    }
    if (!corpus || !stats_path) {
        fprintf(stderr, "Использование: ir_tokenize --corpus FILE --stats FILE [--dump]\n");
        return 2;
    }
    ir::Error error = {};
    ir::CorpusReader reader = {};
    ir::Document document = {};
    Statistics stats = {};
    stats.dump = dump;
    uint64_t text_bytes = 0;
    double start = now();
    bool success = ir::corpus_open(&reader, corpus, &error);
    uint64_t document_count = reader.count;
    for (uint64_t index = 0; success && index < document_count; ++index) {
        success = ir::corpus_next(&reader, &document, &error);
        if (success) {
            stats.document = document.id;
            if (text_bytes > UINT64_MAX - document.text.size) {
                success = ir::fail(&error, 3, "Переполнение размера корпуса");
            } else {
                text_bytes += document.text.size;
                success = ir::tokenize({document.text.data, document.text.size}, count_token, &stats, &error);
            }
        }
    }
    double seconds = now() - start;
    ir::release(&document);
    ir::corpus_close(&reader);
    if (!success) {
        fprintf(stderr, "doc_id=%u: %s\n", stats.document, error.message);
        return error.code ? error.code : 3;
    }
    FILE* out = fopen(stats_path, "wb");
    if (!out) {
        fprintf(stderr, "Не удалось открыть файл статистики\n");
        return 3;
    }
    bool written = fprintf(out, "metric\tvalue\ndocuments\t%" PRIu64 "\ntokens\t%" PRIu64 "\ntext_bytes\t%" PRIu64 "\ntoken_bytes\t%" PRIu64 "\ntoken_characters\t%" PRIu64 "\nseconds\t%.9f\n", document_count, stats.tokens, text_bytes, stats.bytes, stats.characters, seconds) >= 0;
    if (stats.tokens) {
        written = written && fprintf(out, "mean_token_bytes\t%.9f\nmean_token_characters\t%.9f\n", static_cast<double>(stats.bytes) / stats.tokens, static_cast<double>(stats.characters) / stats.tokens) >= 0;
    } else {
        written = written && fprintf(out, "mean_token_bytes\tN/A\nmean_token_characters\tN/A\n") >= 0;
    }
    if (text_bytes && seconds > 0) {
        written = written && fprintf(out, "seconds_per_kib\t%.12f\nkib_per_second\t%.9f\n", seconds * 1024 / text_bytes, text_bytes / (1024 * seconds)) >= 0;
    } else {
        written = written && fprintf(out, "seconds_per_kib\tN/A\nkib_per_second\tN/A\n") >= 0;
    }
    if (fclose(out) != 0 || fflush(stdout) != 0) {
        written = false;
    }
    if (!written) {
        fprintf(stderr, "Ошибка записи результатов\n");
        return 3;
    }
    return 0;
}
