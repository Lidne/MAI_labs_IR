#include "../common/runs.h"
#include "../lab03_tokenization/text.h"
#include "format.h"
#include "index.h"
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
namespace ir {
struct BuildContext {
    RunBuilder* runs;
    Buffer normalized;
    uint32_t doc_id;
    int profile;
    uint64_t tokens;
};
static bool sink(Slice token, void* context, Error* e) {
    BuildContext* c = static_cast<BuildContext*>(context);
    if (c->tokens == UINT64_MAX) {
        return fail(e, 3, "Переполнение числа токенов");
    }
    ++c->tokens;
    return normalize_token(token, c->profile, &c->normalized, e) &&
           run_add(c->runs, {c->normalized.data, c->normalized.size}, c->doc_id, e);
}
static FILE* open_output(const char* directory, const char* name, Buffer* path, Error* e) {
    size_t n = strlen(directory) + strlen(name) + 2;
    if (n >= UINT32_MAX || !reserve(path, static_cast<uint32_t>(n), e)) {
        return nullptr;
    }
    snprintf(path->data, path->capacity, "%s/%s", directory, name);
    FILE* f = fopen(path->data, "w+b");
    if (!f) {
        fail(e, 3, "Не удалось открыть выход индекса");
    }
    return f;
}
static bool copy(FILE* from, FILE* to, Error* e) {
    if (fseeko(from, 0, SEEK_SET)) {
        return fail(e, 3, "Ошибка перемотки временного файла");
    }
    unsigned char buffer[65536];
    size_t n = 0;
    while ((n = fread(buffer, 1, sizeof(buffer), from))) {
        if (fwrite(buffer, 1, n, to) != n) {
            return fail(e, 3, "Ошибка копирования файла");
        }
    }
    return !ferror(from) || fail(e, 3, "Ошибка чтения временного файла");
}
bool build_index(const char* corpus, const char* output, const unsigned char* sha, int profile,
                 uint64_t budget, Error* e) {
    Buffer directory{}, path{}, final_run{};
    CorpusReader reader{};
    Document document{};
    RunBuilder runs{};
    BuildContext context{};
    FILE* docs = nullptr;
    FILE* dict = nullptr;
    FILE* post = nullptr;
    FILE* strings = nullptr;
    RunCursor cursor{};
    uint64_t text_bytes = 0, terms = 0, postings_count = 0, term_bytes = 0, term_chars = 0;
    size_t n = strlen(output) + 40;
    bool ok = n < UINT32_MAX && reserve(&directory, static_cast<uint32_t>(n), e);
    if (ok) {
        snprintf(directory.data, directory.capacity, "%s.tmp.%ld", output,
                 static_cast<long>(getpid()));
        struct stat st{};
        if (!stat(output, &st)) {
            ok = fail(e, 2, "Выходной индекс уже существует; выберите новую папку");
        } else if (mkdir(directory.data, 0777)) {
            ok = fail(e, 3,
                      "Не удалось создать временную папку индекса (родитель должен существовать)");
        }
    }
    if (ok) {
        ok = corpus_open(&reader, corpus, e);
    }
    if (ok && !reader.count) {
        ok = fail(e, 2, "Пустой корпус не является полным индексом");
    }
    if (ok) {
        docs = open_output(directory.data, "docs.bin", &path, e);
        ok = docs && index_header(docs, 3, sha, profile, reader.count, e);
        if (ok && fseeko(docs, static_cast<off_t>(96 + reader.count * 24), SEEK_SET)) {
            ok = fail(e, 3, "Ошибка позиции таблицы документов");
        }
    }
    runs.directory = directory.data;
    runs.budget = budget;
    runs.frequencies = false;
    context.runs = &runs;
    context.profile = profile;
    for (uint64_t i = 0; ok && i < reader.count; ++i) {
        ok = corpus_next(&reader, &document, e);
        if (!ok) {
            break;
        }
        if (text_bytes > UINT64_MAX - document.text.size) {
            ok = fail(e, 3, "Переполнение размера текста");
            break;
        }
        text_bytes += document.text.size;
        context.doc_id = document.id;
        // Validate metadata through the same strict UTF-8 decoder used by text.
        Buffer* fields[] = {&document.title, &document.url, &document.source};
        for (unsigned j = 0; ok && j < 3; ++j) {
            uint32_t at = 0, cp = 0;
            while (ok && at < fields[j]->size) {
                ok = utf8_next({fields[j]->data, fields[j]->size}, &at, &cp, e);
            }
        }
        if (ok) {
            ok = tokenize({document.text.data, document.text.size}, sink, &context, e);
        }
        off_t title_offset = ftello(docs);
        if (ok && title_offset < 0) {
            ok = fail(e, 3, "Ошибка позиции строк документов");
        }
        if (ok) {
            ok = fwrite(document.title.data, 1, document.title.size, docs) == document.title.size &&
                 fwrite(document.url.data, 1, document.url.size, docs) == document.url.size;
        }
        off_t end = ftello(docs);
        if (ok) {
            ok = !fseeko(docs, static_cast<off_t>(96 + i * 24), SEEK_SET) &&
                 write_u64(docs, static_cast<uint64_t>(title_offset), e) &&
                 write_u64(docs, static_cast<uint64_t>(title_offset) + document.title.size, e) &&
                 write_u32(docs, document.title.size, e) && write_u32(docs, document.url.size, e) &&
                 !fseeko(docs, end, SEEK_SET);
        }
        if (!ok && !e->code) {
            fail(e, 3, "Ошибка записи прямого индекса");
        }
    }
    uint64_t documents = reader.count;
    corpus_close(&reader);
    release(&document);
    release(&context.normalized);
    if (docs && fclose(docs) && ok) {
        ok = fail(e, 3, "Ошибка закрытия docs.bin");
    }
    docs = nullptr;
    if (ok) {
        ok = run_finish(&runs, &final_run, e) && run_open(&cursor, final_run.data, e);
    }
    Buffer previous{};
    while (ok && cursor.present) {
        if (compare({previous.data, previous.size}, {cursor.term.data, cursor.term.size})) {
            ++terms;
            term_bytes += cursor.term.size;
            uint32_t at = 0, cp = 0;
            while (at < cursor.term.size && ok) {
                ok = utf8_next({cursor.term.data, cursor.term.size}, &at, &cp, e);
                ++term_chars;
            }
            if (ok) {
                ok = assign(&previous, {cursor.term.data, cursor.term.size}, e);
            }
        }
        if (postings_count == UINT64_MAX) {
            ok = fail(e, 3, "Переполнение числа постингов");
            break;
        }
        ++postings_count;
        if (ok) {
            ok = run_next(&cursor, e);
        }
    }
    run_close(&cursor);
    release(&previous);
    if (ok && terms > (UINT64_MAX - 96) / 24) {
        ok = fail(e, 3, "Переполнение таблицы словаря");
    }
    if (ok) {
        dict = open_output(directory.data, "dict.bin", &path, e);
        post = open_output(directory.data, "postings.bin", &path, e);
        strings = open_output(directory.data, "terms.tmp", &path, e);
        ok = dict && post && strings && index_header(dict, 1, sha, profile, terms, e) &&
             index_header(post, 2, sha, profile, postings_count, e) &&
             run_open(&cursor, final_run.data, e);
    }
    uint64_t string_offset = 96 + terms * 24, post_offset = 96;
    while (ok && cursor.present) {
        Buffer term{};
        uint32_t df = 0;
        ok = assign(&term, {cursor.term.data, cursor.term.size}, e);
        while (ok && cursor.present &&
               !compare({term.data, term.size}, {cursor.term.data, cursor.term.size})) {
            if (df == UINT32_MAX || !cursor.value || cursor.value > documents) {
                ok = fail(e, 2, "Неверный docID в run");
                break;
            }
            ++df;
            ok = write_u32(post, static_cast<uint32_t>(cursor.value), e) && run_next(&cursor, e);
        }
        if (ok) {
            ok = write_u64(dict, string_offset, e) && write_u32(dict, term.size, e) &&
                 write_u32(dict, df, e) && write_u64(dict, post_offset, e) &&
                 fwrite(term.data, 1, term.size, strings) == term.size;
            string_offset += term.size;
            post_offset += static_cast<uint64_t>(df) * 4;
        }
        release(&term);
    }
    run_close(&cursor);
    if (ok) {
        ok = copy(strings, dict, e);
    }
    if (strings && fclose(strings) && ok) {
        ok = fail(e, 3, "Ошибка закрытия строк словаря");
    }
    if (dict && fclose(dict) && ok) {
        ok = fail(e, 3, "Ошибка закрытия dict.bin");
    }
    if (post && fclose(post) && ok) {
        ok = fail(e, 3, "Ошибка закрытия postings.bin");
    }
    if (ok) {
        IndexReader verify{};
        ok = index_open(&verify, directory.data, e) && index_verify(&verify, e);
        index_close(&verify);
    }
    if (ok) {
        FILE* manifest = open_output(directory.data, "manifest.json", &path, e);
        if (!manifest) {
            ok = false;
        } else {
            char hex[65];
            for (unsigned i = 0; i < 32; ++i) {
                snprintf(hex + i * 2, 3, "%02x", sha[i]);
            }
            ok = fprintf(manifest,
                         "{\n  \"version\": 1,\n  \"snapshot_sha256\": \"%s\",\n  \"profile\": "
                         "\"%s\",\n  \"documents\": %llu,\n  \"terms\": %llu,\n  \"postings\": "
                         "%llu,\n  \"tokens\": %llu,\n  \"text_bytes\": %llu,\n  \"term_bytes\": "
                         "%llu,\n  \"term_codepoints\": %llu,\n  \"initial_runs\": %u,\n  \"temporary_bytes\": %llu\n}\n",
                         hex, profile_name(profile), static_cast<unsigned long long>(documents),
                         static_cast<unsigned long long>(terms),
                         static_cast<unsigned long long>(postings_count),
                         static_cast<unsigned long long>(context.tokens),
                         static_cast<unsigned long long>(text_bytes),
                         static_cast<unsigned long long>(term_bytes),
                         static_cast<unsigned long long>(term_chars), runs.initial_runs,
                         static_cast<unsigned long long>(runs.temporary_bytes)) > 0;
            if (fclose(manifest)) {
                ok = fail(e, 3, "Ошибка закрытия manifest");
            }
        }
    }
    if (ok) {
        if (remove(final_run.data)) {
            ok = fail(e, 3, "Ошибка удаления итогового run");
        }
        snprintf(path.data, path.capacity, "%s/terms.tmp", directory.data);
        if (ok && remove(path.data)) {
            ok = fail(e, 3, "Ошибка удаления временных строк");
        }
        if (ok && rename(directory.data, output)) {
            ok = fail(e, 3, "Не удалось опубликовать индекс");
        }
    }
    if (!ok && !e->code) {
        fail(e, 3, "Ошибка построения индекса");
    }
    run_release(&runs);
    release(&directory);
    release(&path);
    release(&final_run);
    return ok;
}
} // namespace ir
