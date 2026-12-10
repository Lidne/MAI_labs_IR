#include "../common/core.h"
#include "../common/runs.h"
#include "../common/sort.h"
#include "../lab03_tokenization/text.h"
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
namespace ir {
struct FrequencyContext {
    RunBuilder runs;
    Buffer normalized;
    uint64_t total;
};
static bool frequency_sink(Slice term, void* context, Error* e) {
    FrequencyContext* c = static_cast<FrequencyContext*>(context);
    if (c->total == UINT64_MAX) {
        return fail(e, 3, "Переполнение числа вхождений");
    }
    ++c->total;
    return normalize_token(term, BASE, &c->normalized, e) &&
           run_add(&c->runs, {c->normalized.data, c->normalized.size}, 1, e);
}
static bool frequencies(const char* corpus, const char* output, uint64_t budget, Error* e) {
    Buffer directory{}, final{};
    CorpusReader reader{};
    Document document{};
    FrequencyContext context{};
    RunCursor cursor{};
    size_t n = strlen(output) + 40;
    bool ok = n < UINT32_MAX && reserve(&directory, static_cast<uint32_t>(n), e);
    if (ok) {
        snprintf(directory.data, directory.capacity, "%s.tmp.%ld", output,
                 static_cast<long>(getpid()));
        if (mkdir(directory.data, 0777)) {
            ok = fail(e, 3, "Не удалось создать папку временных частот");
        }
    }
    context.runs.directory = directory.data;
    context.runs.budget = budget;
    context.runs.frequencies = true;
    if (ok) {
        ok = corpus_open(&reader, corpus, e);
    }
    for (uint64_t i = 0; ok && i < reader.count; ++i) {
        ok = corpus_next(&reader, &document, e) &&
             tokenize({document.text.data, document.text.size}, frequency_sink, &context, e);
    }
    corpus_close(&reader);
    release(&document);
    release(&context.normalized);
    if (ok && !context.total) {
        ok = fail(e, 2, "Нет токенов для распределения Ципфа");
    }
    if (ok) {
        ok = run_finish(&context.runs, &final, e) && run_open(&cursor, final.data, e);
    }
    RunRecord* records = nullptr;
    uint32_t count = 0, capacity = 0;
    Buffer arena{};
    while (ok && cursor.present) {
        if (count == UINT32_MAX || arena.size > UINT32_MAX - cursor.term.size) {
            ok = fail(e, 3, "Итоговый словарь превышает u32");
            break;
        }
        if (count == capacity) {
            uint32_t cap = capacity ? capacity * 2 : 64;
            if (cap < capacity || static_cast<uint64_t>(cap) * sizeof(RunRecord) > SIZE_MAX) {
                ok = fail(e, 3, "Переполнение словаря частот");
                break;
            }
            void* p = realloc(records, static_cast<size_t>(cap) * sizeof(RunRecord));
            if (!p) {
                ok = fail(e, 3, "Недостаточно памяти итогового словаря частот");
                break;
            }
            records = static_cast<RunRecord*>(p);
            capacity = cap;
        }
        if (!reserve(&arena, arena.size + cursor.term.size, e)) {
            ok = false;
            break;
        }
        records[count++] = {arena.size, cursor.term.size, cursor.value};
        memcpy(arena.data + arena.size, cursor.term.data, cursor.term.size);
        arena.size += cursor.term.size;
        ok = run_next(&cursor, e);
    }
    run_close(&cursor);
    if (ok) {
        auto comparator = [&arena](const RunRecord& a, const RunRecord& b) {
            if (a.value != b.value) {
                return a.value > b.value ? -1 : 1;
            }
            return compare({arena.data + a.offset, a.bytes}, {arena.data + b.offset, b.bytes});
        };
        ok = merge_sort(records, count, comparator, e);
    }
    FILE* out = nullptr;
    if (ok) {
        out = fopen(output, "wb");
        if (!out) {
            ok = fail(e, 3, "Не удалось открыть TSV частот");
        }
    }
    if (ok) {
        double harmonic = 0;
        for (uint64_t i = 1; i <= count; ++i) {
            harmonic += 1.0 / static_cast<double>(i);
        }
        double constant = static_cast<double>(context.total) / harmonic;
        ok = fprintf(out, "rank\tterm\tcf\trelative_frequency\tzipf_expected\n") > 0;
        for (uint32_t i = 0; ok && i < count; ++i) {
            const RunRecord& r = records[i];
            ok = fprintf(out, "%u\t", i + 1) > 0 &&
                 fwrite(arena.data + r.offset, 1, r.bytes, out) == r.bytes &&
                 fprintf(out, "\t%llu\t%.17g\t%.17g\n", static_cast<unsigned long long>(r.value),
                         static_cast<double>(r.value) / static_cast<double>(context.total),
                         constant / static_cast<double>(i + 1)) > 0;
        }
        fprintf(stderr, "tokens=%llu terms=%u runs=%u C=%.17g\n",
                static_cast<unsigned long long>(context.total), count, context.runs.initial_runs,
                constant);
    }
    if (out && fclose(out) && ok) {
        ok = fail(e, 3, "Ошибка закрытия частот");
    }
    if (ok && (remove(final.data) || rmdir(directory.data))) {
        ok = fail(e, 3, "Не удалось очистить временные частоты");
    }
    free(records);
    release(&arena);
    run_release(&context.runs);
    release(&directory);
    release(&final);
    if (!ok && !e->code) {
        fail(e, 3, "Ошибка вычисления частот");
    }
    return ok;
}
} // namespace ir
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
