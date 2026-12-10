#include "core.h"
#include <limits.h>
#include <stdlib.h>
#include <string.h>
namespace ir {
bool fail(Error* error, int code, const char* message) {
    if (error) {
        error->code = code;
        snprintf(error->message, sizeof(error->message), "%s", message);
    }
    return false;
}
bool reserve(Buffer* b, uint32_t n, Error* e) {
    if (n <= b->capacity) {
        return true;
    }
    uint32_t cap = b->capacity ? b->capacity : 64;
    while (cap < n) {
        if (cap > UINT32_MAX / 2) {
            cap = n;
            break;
        }
        cap *= 2;
    }
    void* p = realloc(b->data, cap);
    if (!p) {
        return fail(e, 3, "Недостаточно памяти буфера");
    }
    b->data = static_cast<char*>(p);
    b->capacity = cap;
    return true;
}
bool assign(Buffer* b, Slice s, Error* e) {
    if (s.bytes == UINT32_MAX) {
        return fail(e, 2, "Слишком длинная строка");
    }
    if (!reserve(b, s.bytes + 1, e)) {
        return false;
    }
    if (s.bytes) {
        memmove(b->data, s.data, s.bytes);
    }
    b->size = s.bytes;
    b->data[b->size] = 0;
    return true;
}
void release(Buffer* b) {
    free(b->data);
    *b = {};
}
int compare(Slice a, Slice b) {
    uint32_t n = a.bytes < b.bytes ? a.bytes : b.bytes;
    int c = n ? memcmp(a.data, b.data, n) : 0;
    return c ? c : (a.bytes > b.bytes) - (a.bytes < b.bytes);
}
bool append(DocIdArray* a, uint32_t v, Error* e) {
    if (a->size == UINT32_MAX) {
        return fail(e, 3, "Переполнение массива ID");
    }
    if (a->size == a->capacity) {
        uint32_t cap = a->capacity ? a->capacity : 64;
        if (cap <= UINT32_MAX / 2) {
            cap *= 2;
        } else {
            cap = UINT32_MAX;
        }
        if (static_cast<uint64_t>(cap) * sizeof(uint32_t) > SIZE_MAX) {
            return fail(e, 3, "Переполнение размера массива");
        }
        void* p = realloc(a->data, static_cast<size_t>(cap) * sizeof(uint32_t));
        if (!p) {
            return fail(e, 3, "Недостаточно памяти массива");
        }
        a->data = static_cast<uint32_t*>(p);
        a->capacity = cap;
    }
    a->data[a->size++] = v;
    return true;
}
void release(DocIdArray* a) {
    free(a->data);
    *a = {};
}
bool read_u32(FILE* f, uint32_t* v, Error* e) {
    unsigned char b[4];
    if (fread(b, 1, 4, f) != 4) {
        return fail(e, ferror(f) ? 3 : 2, "Не удалось прочитать u32");
    }
    *v = 0;
    for (unsigned i = 0; i < 4; ++i) {
        *v |= static_cast<uint32_t>(b[i]) << (i * 8);
    }
    return true;
}
bool read_u64(FILE* f, uint64_t* v, Error* e) {
    unsigned char b[8];
    if (fread(b, 1, 8, f) != 8) {
        return fail(e, ferror(f) ? 3 : 2, "Не удалось прочитать u64");
    }
    *v = 0;
    for (unsigned i = 0; i < 8; ++i) {
        *v |= static_cast<uint64_t>(b[i]) << (i * 8);
    }
    return true;
}
bool write_u32(FILE* f, uint32_t v, Error* e) {
    unsigned char b[4];
    for (unsigned i = 0; i < 4; ++i) {
        b[i] = static_cast<unsigned char>(v >> (i * 8));
    }
    return fwrite(b, 1, 4, f) == 4 || fail(e, 3, "Ошибка записи u32");
}
bool write_u64(FILE* f, uint64_t v, Error* e) {
    unsigned char b[8];
    for (unsigned i = 0; i < 8; ++i) {
        b[i] = static_cast<unsigned char>(v >> (i * 8));
    }
    return fwrite(b, 1, 8, f) == 8 || fail(e, 3, "Ошибка записи u64");
}
static bool field(FILE* f, Buffer* b, uint32_t n, Error* e) {
    if (n == UINT32_MAX) {
        return fail(e, 2, "Недопустимая длина поля");
    }
    if (!reserve(b, n + 1, e)) {
        return false;
    }
    if (fread(b->data, 1, n, f) != n) {
        return fail(e, ferror(f) ? 3 : 2, "Усечённое поле корпуса");
    }
    if (memchr(b->data, 0, n)) {
        return fail(e, 2, "NUL в поле корпуса");
    }
    b->size = n;
    b->data[n] = 0;
    return true;
}
bool corpus_open(CorpusReader* r, const char* path, Error* e) {
    *r = {};
    r->file = fopen(path, "rb");
    if (!r->file) {
        return fail(e, 3, "Не удалось открыть корпус");
    }
    char magic[8];
    uint32_t version = 0, header = 0;
    uint64_t reserved = 0;
    if (fread(magic, 1, 8, r->file) != 8 || memcmp(magic, "IRCORP01", 8) ||
        !read_u32(r->file, &version, e) || !read_u32(r->file, &header, e) ||
        !read_u64(r->file, &r->count, e) || !read_u64(r->file, &reserved, e) || version != 1 ||
        header != 32 || reserved || r->count > UINT32_MAX) {
        corpus_close(r);
        return fail(e, 2, "Некорректный заголовок корпуса");
    }
    if (r->count == 0 && fgetc(r->file) != EOF) {
        corpus_close(r);
        return fail(e, 2, "Лишние данные корпуса");
    }
    return true;
}
bool corpus_next(CorpusReader* r, Document* d, Error* e) {
    uint32_t title = 0, url = 0, source = 0;
    uint64_t text = 0;
    if (!r->file || r->read_count >= r->count) {
        return fail(e, 2, "Выход за число документов");
    }
    if (!read_u32(r->file, &d->id, e) || !read_u32(r->file, &title, e) ||
        !read_u32(r->file, &url, e) || !read_u32(r->file, &source, e) ||
        !read_u64(r->file, &text, e)) {
        return false;
    }
    if (d->id != r->read_count + 1 || text >= UINT32_MAX) {
        return fail(e, 2, "Нарушены ID или размер документа");
    }
    off_t pos = ftello(r->file);
    if (pos < 0 || fseeko(r->file, 0, SEEK_END)) {
        return fail(e, 3, "Ошибка позиции корпуса");
    }
    off_t end = ftello(r->file);
    uint64_t bytes = static_cast<uint64_t>(title) + url + source + text;
    if (end < pos || bytes > static_cast<uint64_t>(end - pos) || fseeko(r->file, pos, SEEK_SET)) {
        return fail(e, 2, "Поля выходят за границы корпуса");
    }
    if (!field(r->file, &d->title, title, e) || !field(r->file, &d->url, url, e) ||
        !field(r->file, &d->source, source, e) ||
        !field(r->file, &d->text, static_cast<uint32_t>(text), e)) {
        return false;
    }
    ++r->read_count;
    if (r->read_count == r->count && fgetc(r->file) != EOF) {
        return fail(e, 2, "Лишние данные после корпуса");
    }
    return true;
}
void corpus_close(CorpusReader* r) {
    if (r->file) {
        fclose(r->file);
    }
    *r = {};
}
void release(Document* d) {
    release(&d->title);
    release(&d->url);
    release(&d->source);
    release(&d->text);
    d->id = 0;
}
} // namespace ir
