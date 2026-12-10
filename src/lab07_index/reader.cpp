#include "../lab03_tokenization/text.h"
#include "format.h"
#include "index.h"
#include <stdlib.h>
#include <string.h>
namespace ir {
uint32_t get32(const unsigned char* p) {
    uint32_t v = 0;
    for (unsigned i = 0; i < 4; ++i) {
        v |= static_cast<uint32_t>(p[i]) << (8 * i);
    }
    return v;
}
uint64_t get64(const unsigned char* p) {
    uint64_t v = 0;
    for (unsigned i = 0; i < 8; ++i) {
        v |= static_cast<uint64_t>(p[i]) << (8 * i);
    }
    return v;
}
static const char* magics[] = {"", "IRDICT01", "IRPOST01", "IRDOCS01"};
bool index_header(FILE* f, unsigned kind, const unsigned char* snapshot, int profile,
                  uint64_t count, Error* e) {
    return fwrite(magics[kind], 1, 8, f) == 8 && write_u32(f, 1, e) && write_u32(f, 96, e) &&
           write_u32(f, kind, e) && write_u32(f, 0, e) && fwrite(snapshot, 1, 32, f) == 32 &&
           fwrite(profile_digest(profile), 1, 32, f) == 32 && write_u64(f, count, e);
}
struct Loaded {
    unsigned char* data;
    uint64_t size;
    uint32_t header;
    uint64_t count;
};
struct State {
    Loaded dict;
    Loaded docs;
    FILE* postings;
    uint64_t post_size;
    uint64_t post_count;
    uint32_t post_header;
};
static bool load(const char* directory, const char* name, Loaded* result, Error* e) {
    size_t n = strlen(directory) + strlen(name) + 2;
    char* path = static_cast<char*>(malloc(n));
    if (!path) {
        return fail(e, 3, "Недостаточно памяти пути");
    }
    snprintf(path, n, "%s/%s", directory, name);
    FILE* f = fopen(path, "rb");
    free(path);
    if (!f) {
        return fail(e, 3, "Не удалось открыть файл индекса");
    }
    bool ok = !fseeko(f, 0, SEEK_END);
    off_t size = ok ? ftello(f) : -1;
    if (size < 96 || static_cast<uint64_t>(size) > SIZE_MAX || fseeko(f, 0, SEEK_SET)) {
        fclose(f);
        return fail(e, 2, "Недопустимый размер индекса");
    }
    result->size = static_cast<uint64_t>(size);
    result->data = static_cast<unsigned char*>(malloc(static_cast<size_t>(size)));
    if (!result->data) {
        fclose(f);
        return fail(e, 3, "Недостаточно памяти индекса");
    }
    ok = fread(result->data, 1, static_cast<size_t>(size), f) == static_cast<size_t>(size);
    if (fclose(f)) {
        ok = false;
    }
    return ok || fail(e, 3, "Ошибка чтения индекса");
}
static bool header(Loaded* f, unsigned kind, Error* e) {
    const unsigned char* p = f->data;
    if (memcmp(p, magics[kind], 8) || get32(p + 8) != 1 || get32(p + 16) != kind || get32(p + 20)) {
        return fail(e, 2, "Неверный заголовок индекса");
    }
    f->header = get32(p + 12);
    f->count = get64(p + 88);
    return (f->header >= 96 && f->header <= f->size) || fail(e, 2, "Неверная длина заголовка");
}
static bool range(uint64_t offset, uint64_t bytes, uint64_t size, uint64_t minimum, Error* e) {
    return (offset >= minimum && offset <= size && bytes <= size - offset) ||
           fail(e, 2, "Смещение за границей индекса");
}
static bool valid_utf8(const unsigned char* p, uint32_t bytes, Error* e) {
    if (memchr(p, 0, bytes)) {
        return fail(e, 2, "NUL в строке индекса");
    }
    uint32_t at = 0, cp = 0;
    while (at < bytes) {
        if (!utf8_next({reinterpret_cast<const char*>(p), bytes}, &at, &cp, e)) {
            return false;
        }
    }
    return true;
}
void index_close(IndexReader* r) {
    State* s = static_cast<State*>(r->state);
    if (s) {
        free(s->dict.data);
        free(s->docs.data);
        if (s->postings) {
            fclose(s->postings);
        }
        free(s);
    }
    *r = {};
}
bool index_open(IndexReader* r, const char* directory, Error* e) {
    *r = {};
    State* s = static_cast<State*>(calloc(1, sizeof(State)));
    if (!s) {
        return fail(e, 3, "Недостаточно памяти reader");
    }
    r->state = s;
    Loaded post{};
    bool ok = load(directory, "dict.bin", &s->dict, e) && load(directory, "docs.bin", &s->docs, e);
    // Only the postings header is retained; lists stay on disk.
    size_t n = strlen(directory) + 15;
    char* path = static_cast<char*>(malloc(n));
    if (!path) {
        ok = fail(e, 3, "Недостаточно памяти пути");
    }
    if (ok) {
        snprintf(path, n, "%s/postings.bin", directory);
        s->postings = fopen(path, "rb");
        if (!s->postings || fseeko(s->postings, 0, SEEK_END)) {
            ok = fail(e, 3, "Не удалось открыть постинги");
        }
    }
    free(path);
    unsigned char bytes[96];
    if (ok) {
        off_t size = ftello(s->postings);
        if (size < 96 || fseeko(s->postings, 0, SEEK_SET) ||
            fread(bytes, 1, 96, s->postings) != 96) {
            ok = fail(e, 2, "Усечённые постинги");
        } else {
            post.data = bytes;
            post.size = static_cast<uint64_t>(size);
            s->post_size = post.size;
        }
    }
    if (ok) {
        ok = header(&s->dict, 1, e) && header(&post, 2, e) && header(&s->docs, 3, e);
    }
    if (ok && (memcmp(s->dict.data + 24, bytes + 24, 64) ||
               memcmp(s->dict.data + 24, s->docs.data + 24, 64))) {
        ok = fail(e, 2, "Смешаны снимки или профили");
    }
    if (ok) {
        r->profile = -1;
        for (int p = 0; p < PROFILE_COUNT; ++p) {
            if (!memcmp(s->dict.data + 56, profile_digest(p), 32)) {
                r->profile = p;
            }
        }
        if (r->profile < 0 || s->docs.count > UINT32_MAX ||
            s->dict.count > (s->dict.size - s->dict.header) / 24 ||
            s->docs.count > (s->docs.size - s->docs.header) / 24 ||
            post.count > (post.size - post.header) / 4 ||
            post.size - post.header != post.count * 4) {
            ok = fail(e, 2, "Недопустимые счётчики или профиль");
        }
    }
    if (ok) {
        r->document_count = static_cast<uint32_t>(s->docs.count);
        s->post_header = post.header;
        s->post_count = post.count;
    }
    uint64_t previous_post = post.header;
    for (uint64_t i = 0; ok && i < s->dict.count; ++i) {
        const unsigned char* record = s->dict.data + s->dict.header + i * 24;
        uint64_t offset = get64(record), postings = get64(record + 16);
        uint32_t length = get32(record + 8), df = get32(record + 12);
        ok = length && df && df <= r->document_count && postings == previous_post &&
             range(offset, length, s->dict.size, s->dict.header + s->dict.count * 24, e) &&
             range(postings, static_cast<uint64_t>(df) * 4, s->post_size, s->post_header, e);
        if (ok) {
            ok = valid_utf8(s->dict.data + offset, length, e);
        }
        if (ok && i) {
            const unsigned char* prior = record - 24;
            ok = compare({reinterpret_cast<char*>(s->dict.data + get64(prior)), get32(prior + 8)},
                         {reinterpret_cast<char*>(s->dict.data + offset), length}) < 0;
        }
        previous_post += static_cast<uint64_t>(df) * 4;
    }
    if (ok && previous_post != s->post_size) {
        ok = false;
    }
    for (uint64_t i = 0; ok && i < s->docs.count; ++i) {
        const unsigned char* d = s->docs.data + s->docs.header + i * 24;
        ok = range(get64(d), get32(d + 16), s->docs.size, s->docs.header + s->docs.count * 24, e) &&
             range(get64(d + 8), get32(d + 20), s->docs.size, s->docs.header + s->docs.count * 24,
                   e);
        if (ok) {
            ok = valid_utf8(s->docs.data + get64(d), get32(d + 16), e) &&
                 valid_utf8(s->docs.data + get64(d + 8), get32(d + 20), e);
        }
    }
    if (!ok) {
        index_close(r);
        if (!e->code) {
            fail(e, 2, "Нарушена целостность индекса");
        }
    }
    return ok;
}
static bool postings(IndexReader* r, const unsigned char* record, DocIdArray* out, Error* e) {
    State* s = static_cast<State*>(r->state);
    out->size = 0;
    uint32_t n = get32(record + 12), previous = 0;
    if (fseeko(s->postings, static_cast<off_t>(get64(record + 16)), SEEK_SET)) {
        return fail(e, 3, "Ошибка позиции постингов");
    }
    for (uint32_t i = 0; i < n; ++i) {
        uint32_t id = 0;
        if (!read_u32(s->postings, &id, e)) {
            return false;
        }
        if (id <= previous || id > r->document_count) {
            return fail(e, 2, "Неверный ID постинга");
        }
        if (!append(out, id, e)) {
            return false;
        }
        previous = id;
    }
    return true;
}
bool index_lookup(IndexReader* r, Slice term, DocIdArray* out, Error* e) {
    out->size = 0;
    State* s = static_cast<State*>(r->state);
    if (!s) {
        return fail(e, 2, "Индекс не открыт");
    }
    uint64_t lo = 0, hi = s->dict.count;
    while (lo < hi) {
        uint64_t mid = lo + (hi - lo) / 2;
        const unsigned char* d = s->dict.data + s->dict.header + mid * 24;
        int cmp = compare({reinterpret_cast<char*>(s->dict.data + get64(d)), get32(d + 8)}, term);
        if (!cmp) {
            return postings(r, d, out, e);
        }
        if (cmp < 0) {
            lo = mid + 1;
        } else {
            hi = mid;
        }
    }
    return true;
}
bool index_document(IndexReader* r, uint32_t id, Buffer* title, Buffer* url, Error* e) {
    State* s = static_cast<State*>(r->state);
    if (!s || !id || id > r->document_count) {
        return fail(e, 2, "Неверный ID документа");
    }
    const unsigned char* d = s->docs.data + s->docs.header + static_cast<uint64_t>(id - 1) * 24;
    return assign(title, {reinterpret_cast<char*>(s->docs.data + get64(d)), get32(d + 16)}, e) &&
           assign(url, {reinterpret_cast<char*>(s->docs.data + get64(d + 8)), get32(d + 20)}, e);
}
bool index_verify(IndexReader* r, Error* e) {
    State* s = static_cast<State*>(r->state);
    DocIdArray list{};
    bool ok = true;
    for (uint64_t i = 0; ok && i < s->dict.count; ++i) {
        ok = postings(r, s->dict.data + s->dict.header + i * 24, &list, e);
    }
    release(&list);
    return ok;
}
bool index_dump(IndexReader* r, FILE* out, Error* e) {
    State* s = static_cast<State*>(r->state);
    DocIdArray list{};
    bool ok = true;
    fprintf(out, "documents\t%u\nterms\t%llu\npostings\t%llu\nprofile\t%s\n", r->document_count,
            static_cast<unsigned long long>(s->dict.count),
            static_cast<unsigned long long>(s->post_count), profile_name(r->profile));
    for (uint64_t i = 0; ok && i < s->dict.count; ++i) {
        const unsigned char* d = s->dict.data + s->dict.header + i * 24;
        ok = postings(r, d, &list, e);
        if (!ok) {
            break;
        }
        uint32_t bytes = get32(d + 8);
        if (fputs("TERM\t", out) == EOF ||
            fwrite(s->dict.data + get64(d), 1, bytes, out) != bytes) {
            ok = fail(e, 3, "Ошибка вывода терма inspect");
            break;
        }
        for (uint32_t j = 0; j < list.size; ++j) {
            fprintf(out, "\t%u", list.data[j]);
        }
        fputc('\n', out);
    }
    release(&list);
    return ok && (!ferror(out) || fail(e, 3, "Ошибка вывода inspect"));
}
} // namespace ir
