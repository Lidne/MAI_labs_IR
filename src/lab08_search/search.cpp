#include "search.h"
#include "../lab03_tokenization/text.h"
#include <stdlib.h>
#include <string.h>

namespace ir {
enum Kind { TERM, AND, OR, NOT, OPEN, CLOSE };
struct Lexeme { Kind kind; Buffer term; };
struct Parser {
    IndexReader* index;
    Lexeme* items;
    uint32_t count;
    uint32_t position;
    Error* error;
};

static bool push(Parser* parser, Kind kind, Slice token = {nullptr, 0}) {
    if (parser->count == 4096) {
        return fail(parser->error, 2, "Превышен лимит 4096 лексем");
    }
    Lexeme* item = &parser->items[parser->count++];
    item->kind = kind;
    if (kind == TERM) {
        return normalize_token(token, parser->index->profile, &item->term, parser->error);
    }
    return true;
}

static bool token_sink(Slice token, void* context, Error*) {
    return push(static_cast<Parser*>(context), TERM, token);
}

static bool lex(Parser* parser, Slice query) {
    uint32_t position = 0;
    while (position < query.bytes) {
        char character = query.data[position];
        if (character == '&' || character == '|') {
            if (position + 1 == query.bytes || query.data[position + 1] != character) {
                return fail(parser->error, 2, "Одинокий & или | недопустим");
            }
            if (!push(parser, character == '&' ? AND : OR)) {
                return false;
            }
            position += 2;
        } else if (character == '!' || character == '(' || character == ')') {
            if (!push(parser, character == '!' ? NOT : (character == '(' ? OPEN : CLOSE))) {
                return false;
            }
            ++position;
        } else {
            uint32_t begin = position;
            while (position < query.bytes && !strchr("&|!()", query.data[position])) {
                if (query.data[position] == '\0') {
                    return fail(parser->error, 2, "NUL в запросе недопустим");
                }
                ++position;
            }
            if (!tokenize({query.data + begin, position - begin}, token_sink, parser, parser->error)) {
                return false;
            }
        }
    }
    return true;
}

static bool combine(DocIdArray* left, DocIdArray* right, bool is_union, Error* error) {
    DocIdArray merged = {};
    uint32_t first = 0;
    uint32_t second = 0;
    while (first < left->size || second < right->size) {
        uint32_t value = 0;
        bool keep = is_union;
        if (second == right->size || (first < left->size && left->data[first] < right->data[second])) {
            value = left->data[first++];
        } else if (first == left->size || right->data[second] < left->data[first]) {
            value = right->data[second++];
        } else {
            value = left->data[first++];
            ++second;
            keep = true;
        }
        if (keep && !append(&merged, value, error)) {
            release(&merged);
            return false;
        }
    }
    release(left);
    *left = merged;
    return true;
}

static bool parse_or(Parser* parser, uint32_t depth, DocIdArray* result);

static bool parse_unary(Parser* parser, uint32_t depth, DocIdArray* result) {
    if (depth > 128) {
        return fail(parser->error, 2, "Превышена глубина 128");
    }
    if (parser->position == parser->count) {
        return fail(parser->error, 2, "Ожидался операнд");
    }
    Lexeme* item = &parser->items[parser->position++];
    if (item->kind == TERM) {
        return index_lookup(parser->index, {item->term.data, item->term.size}, result, parser->error);
    }
    if (item->kind == OPEN) {
        if (!parse_or(parser, depth + 1, result)) {
            return false;
        }
        if (parser->position == parser->count || parser->items[parser->position].kind != CLOSE) {
            return fail(parser->error, 2, "Ожидалась закрывающая скобка");
        }
        ++parser->position;
        return true;
    }
    if (item->kind == NOT) {
        DocIdArray excluded = {};
        if (!parse_unary(parser, depth + 1, &excluded)) {
            release(&excluded);
            return false;
        }
        uint32_t cursor = 0;
        for (uint64_t id = 1; id <= parser->index->document_count; ++id) {
            if (cursor < excluded.size && excluded.data[cursor] == id) {
                ++cursor;
            } else if (!append(result, static_cast<uint32_t>(id), parser->error)) {
                release(&excluded);
                return false;
            }
        }
        release(&excluded);
        return true;
    }
    return fail(parser->error, 2, "Ожидался терм, ! или открывающая скобка");
}

static bool parse_and(Parser* parser, uint32_t depth, DocIdArray* result) {
    if (!parse_unary(parser, depth, result)) {
        return false;
    }
    while (parser->position < parser->count) {
        Kind kind = parser->items[parser->position].kind;
        if (kind == OR || kind == CLOSE) {
            break;
        }
        if (kind == AND) {
            ++parser->position;
        }
        DocIdArray right = {};
        bool ok = parse_unary(parser, depth, &right) && combine(result, &right, false, parser->error);
        release(&right);
        if (!ok) {
            return false;
        }
    }
    return true;
}

static bool parse_or(Parser* parser, uint32_t depth, DocIdArray* result) {
    if (!parse_and(parser, depth, result)) {
        return false;
    }
    while (parser->position < parser->count && parser->items[parser->position].kind == OR) {
        ++parser->position;
        DocIdArray right = {};
        bool ok = parse_and(parser, depth, &right) && combine(result, &right, true, parser->error);
        release(&right);
        if (!ok) {
            return false;
        }
    }
    return true;
}

bool search(IndexReader* index, Slice query, DocIdArray* result, Error* error) {
    release(result);
    if (query.bytes > 8192) {
        return fail(error, 2, "Превышен лимит 8192 байта");
    }
    Parser parser = {index, nullptr, 0, 0, error};
    parser.items = static_cast<Lexeme*>(calloc(4096, sizeof(Lexeme)));
    if (!parser.items) {
        return fail(error, 3, "Недостаточно памяти для запроса");
    }
    bool ok = lex(&parser, query);
    if (ok && parser.count) {
        ok = parse_or(&parser, 0, result);
        if (ok && parser.position != parser.count) {
            ok = fail(error, 2, "Лишняя закрывающая скобка");
        }
    }
    for (uint32_t i = 0; i < parser.count; ++i) {
        release(&parser.items[i].term);
    }
    free(parser.items);
    if (!ok) {
        release(result);
    }
    return ok;
}
}
