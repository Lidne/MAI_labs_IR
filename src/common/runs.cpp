#include "runs.h"
#include "sort.h"
#include <stdlib.h>
#include <string.h>
namespace ir {
static bool path_name(const RunBuilder* b, uint32_t id, Buffer* out, Error* e) {
    size_t size = strlen(b->directory) + 40;
    if (size >= UINT32_MAX || !reserve(out, static_cast<uint32_t>(size), e)) {
        return false;
    }
    int n = snprintf(out->data, out->capacity, "%s/run-%u.bin", b->directory, id);
    if (n < 0 || static_cast<uint32_t>(n) >= out->capacity) {
        return fail(e, 3, "Длинный путь run");
    }
    out->size = static_cast<uint32_t>(n);
    return true;
}
static bool put(FILE* f, Slice term, uint64_t value, Error* e) {
    return write_u32(f, term.bytes, e) && write_u64(f, value, e) &&
           (fwrite(term.data, 1, term.bytes, f) == term.bytes || fail(e, 3, "Ошибка записи run"));
}
bool run_next(RunCursor* c, Error* e) {
    int first = fgetc(c->file);
    if (first == EOF) {
        c->present = false;
        return !ferror(c->file) || fail(e, 3, "Ошибка чтения run");
    }
    if (ungetc(first, c->file) == EOF) {
        return fail(e, 3, "Ошибка чтения run");
    }
    uint32_t n = 0;
    if (!read_u32(c->file, &n, e) || !read_u64(c->file, &c->value, e)) {
        return false;
    }
    if (!n || n == UINT32_MAX) {
        return fail(e, 2, "Недопустимый терм run");
    }
    if (!reserve(&c->term, n + 1, e)) {
        return false;
    }
    if (fread(c->term.data, 1, n, c->file) != n) {
        return fail(e, 2, "Усечённый run");
    }
    c->term.size = n;
    c->term.data[n] = 0;
    c->present = true;
    return true;
}
bool run_open(RunCursor* c, const char* path, Error* e) {
    *c = {};
    c->file = fopen(path, "rb");
    if (!c->file) {
        return fail(e, 3, "Не удалось открыть run");
    }
    return run_next(c, e);
}
void run_close(RunCursor* c) {
    if (c->file) {
        fclose(c->file);
    }
    release(&c->term);
    *c = {};
}
static bool count_run_bytes(RunBuilder* b, FILE* f, Error* e) {
    long bytes = ftell(f);
    if (bytes < 0 || static_cast<uint64_t>(bytes) > UINT64_MAX - b->temporary_bytes) {
        return fail(e, 3, "Ошибка подсчёта объёма временных файлов");
    }
    b->temporary_bytes += static_cast<uint64_t>(bytes);
    return true;
}
static bool flush(RunBuilder* b, Error* e) {
    if (!b->size) {
        return true;
    }
    auto comparator = [b](const RunRecord& a, const RunRecord& c) {
        int result =
            compare({b->arena.data + a.offset, a.bytes}, {b->arena.data + c.offset, c.bytes});
        return result || b->frequencies ? result : (a.value > c.value) - (a.value < c.value);
    };
    if (!merge_sort(b->records, b->size, comparator, e)) {
        return false;
    }
    Buffer path{};
    if (b->next_id == UINT32_MAX || !path_name(b, b->next_id, &path, e)) {
        release(&path);
        return fail(e, 3, "Слишком много блоков");
    }
    FILE* f = fopen(path.data, "wb");
    release(&path);
    if (!f) {
        return fail(e, 3, "Не удалось создать run");
    }
    bool ok = true;
    for (uint32_t i = 0; i < b->size && ok;) {
        RunRecord record = b->records[i++];
        while (i < b->size && comparator(record, b->records[i]) == 0) {
            if (b->frequencies) {
                if (record.value > UINT64_MAX - b->records[i].value) {
                    ok = fail(e, 3, "Переполнение cf");
                    break;
                }
                record.value += b->records[i].value;
            }
            ++i;
        }
        if (ok) {
            ok = put(f, {b->arena.data + record.offset, record.bytes}, record.value, e);
        }
    }
    ok = ok && count_run_bytes(b, f, e);
    if (fclose(f) && ok) {
        ok = fail(e, 3, "Ошибка закрытия run");
    }
    if (ok) {
        ok = append(&b->runs, b->next_id++, e);
        ++b->initial_runs;
        b->size = 0;
        b->arena.size = 0;
    }
    return ok;
}
bool run_add(RunBuilder* b, Slice term, uint64_t value, Error* e) {
    if (!term.bytes || term.bytes > b->budget / 4) {
        return fail(e, 2, "Терм превышает бюджет блока");
    }
    uint64_t required = static_cast<uint64_t>(b->arena.size) + term.bytes +
                        (static_cast<uint64_t>(b->size) + 1) * sizeof(RunRecord) * 2;
    if (b->size && required > b->budget / 2 && !flush(b, e)) {
        return false;
    }
    if (b->arena.size > UINT32_MAX - term.bytes || b->size == UINT32_MAX) {
        return fail(e, 3, "Переполнение блока");
    }
    if (b->size == b->capacity) {
        uint32_t cap = b->capacity ? b->capacity * 2 : 64;
        if (cap < b->capacity || static_cast<uint64_t>(cap) * sizeof(RunRecord) > SIZE_MAX) {
            return fail(e, 3, "Переполнение массива блока");
        }
        void* p = realloc(b->records, static_cast<size_t>(cap) * sizeof(RunRecord));
        if (!p) {
            return fail(e, 3, "Недостаточно памяти блока");
        }
        b->records = static_cast<RunRecord*>(p);
        b->capacity = cap;
    }
    if (!reserve(&b->arena, b->arena.size + term.bytes, e)) {
        return false;
    }
    b->records[b->size++] = {b->arena.size, term.bytes, value};
    memcpy(b->arena.data + b->arena.size, term.data, term.bytes);
    b->arena.size += term.bytes;
    return true;
}
static bool merge_runs(RunBuilder* b, uint32_t a, uint32_t c, uint32_t out, Error* e) {
    Buffer pa{}, pc{}, po{};
    RunCursor left{}, right{};
    FILE* f = nullptr;
    bool ok = path_name(b, a, &pa, e) && path_name(b, c, &pc, e) && path_name(b, out, &po, e) &&
              run_open(&left, pa.data, e) && run_open(&right, pc.data, e);
    if (ok) {
        f = fopen(po.data, "wb");
        if (!f) {
            ok = fail(e, 3, "Не удалось создать слияние");
        }
    }
    while (ok && (left.present || right.present)) {
        int cmp = !left.present    ? 1
                  : !right.present ? -1
                                   : compare({left.term.data, left.term.size},
                                             {right.term.data, right.term.size});
        if (!cmp && !b->frequencies) {
            cmp = (left.value > right.value) - (left.value < right.value);
        }
        if (cmp == 0) {
            uint64_t value = left.value;
            if (b->frequencies) {
                if (value > UINT64_MAX - right.value) {
                    ok = fail(e, 3, "Переполнение cf при слиянии");
                    break;
                }
                value += right.value;
            }
            ok = put(f, {left.term.data, left.term.size}, value, e) && run_next(&left, e) &&
                 run_next(&right, e);
        } else {
            RunCursor* chosen = cmp < 0 ? &left : &right;
            ok = put(f, {chosen->term.data, chosen->term.size}, chosen->value, e) &&
                 run_next(chosen, e);
        }
    }
    ok = ok && count_run_bytes(b, f, e);
    if (f && fclose(f) && ok) {
        ok = fail(e, 3, "Ошибка закрытия слияния");
    }
    run_close(&left);
    run_close(&right);
    if (ok && (remove(pa.data) || remove(pc.data))) {
        ok = fail(e, 3, "Не удалось удалить временный run");
    }
    release(&pa);
    release(&pc);
    release(&po);
    return ok;
}
bool run_finish(RunBuilder* b, Buffer* path, Error* e) {
    if (!flush(b, e)) {
        return false;
    }
    if (!b->runs.size) {
        Buffer p{};
        if (!path_name(b, b->next_id, &p, e)) {
            return false;
        }
        FILE* f = fopen(p.data, "wb");
        release(&p);
        if (!f) {
            return fail(e, 3, "Не удалось создать пустой run");
        }
        if (fclose(f)) {
            return fail(e, 3, "Ошибка закрытия run");
        }
        if (!append(&b->runs, b->next_id++, e)) {
            return false;
        }
    }
    while (b->runs.size > 1) {
        DocIdArray next{};
        bool ok = true;
        for (uint32_t i = 0; i < b->runs.size && ok; i += 2) {
            uint32_t id = b->runs.data[i];
            if (i + 1 < b->runs.size) {
                if (b->next_id == UINT32_MAX) {
                    ok = fail(e, 3, "Переполнение номера run");
                    break;
                }
                id = b->next_id++;
                ok = merge_runs(b, b->runs.data[i], b->runs.data[i + 1], id, e);
            }
            if (ok) {
                ok = append(&next, id, e);
            }
        }
        release(&b->runs);
        b->runs = next;
        if (!ok) {
            return false;
        }
    }
    return path_name(b, b->runs.data[0], path, e);
}
void run_release(RunBuilder* b) {
    release(&b->arena);
    free(b->records);
    release(&b->runs);
    *b = {};
}
} // namespace ir
