#include "cli.h"

#include <random>

static void check_block(std::istringstream &out, int number, const Query &query, size_t total) {
    string line;
    CHECK(std::getline(out, line) && line == "BEGIN\t" + to_string(number));
    CHECK(std::getline(out, line));
    if (query.error) {
        CHECK(line.rfind("ERROR\t", 0) == 0);
    } else {
        CHECK(line == "OK\t" + to_string(total));
        for (int id : query.ids) {
            CHECK(std::getline(out, line));
            CHECK(line.rfind("DOC\t" + to_string(id) + "\t", 0) == 0);
        }
    }
    CHECK(std::getline(out, line) && line == "END");
}

void search(const string &index, const vector<Query> &cases, bool final_newline) {
    string input;
    for (const auto &q : cases) input += q.text + "\n";
    CHECK(!cases.empty());
    if (!final_newline) input.pop_back();
    std::istringstream out(run({"ir_search", "--index", index}, input));
    int number = 0;
    for (const auto &q : cases) {
        try {
            check_block(out, ++number, q, q.ids.size());
        } catch (const std::exception &e) {
            throw std::runtime_error(q.text.substr(0, 100) + " " + e.what());
        }
    }
    CHECK(out.peek() == EOF);
}

static void golden() {
    fixture();
    build_index();
    std::istringstream rows(read_file(root / "build/fixture/queries.tsv"));
    vector<Query> cases;
    string line;
    while (std::getline(rows, line)) {
        std::istringstream row(line);
        Query q;
        std::getline(row, q.text, '\t');
        int id;
        while (row >> id) q.ids.push_back(id);
        cases.push_back(q);
    }
    CHECK(cases.size() == 12);
    search("index", cases);
    string long_word, many_terms;
    for (int i = 0; i < 4097; ++i) {
        long_word += "а";
        many_terms += "a ";
    }
    vector<string> errors = {"a ||", "()", "a & b", "a | b", "(a", "!", "a)", long_word,
                             string(129, '!') + "a", string(129, '(') + "a" + string(129, ')'), many_terms};
    cases.clear();
    for (const auto &q : errors) cases.push_back({q, {}, true});
    cases.push_back({"руки", {3, 4}});
    search("index", cases);
    search("index", {{"  руки\t&& !ноги\r", {4}}, {"институт", {2, 5}}}, false);
}

// Each bit represents one of the six fixture documents, including the empty one.
struct Expression {
    string text;
    unsigned mask;
};

static Expression expression(std::mt19937 &rng, int depth) {
    static const Expression terms[] = {{"автомобиль", 0b000011}, {"руки", 0b001100},
                                       {"ноги", 0b000100}, {"институт", 0b010010}, {"zzz", 0}};
    if (!depth || rng() % 4 == 0) return terms[rng() % 5];
    bool negate = rng() % 3 == 0;
    auto a = expression(rng, depth - 1);
    if (negate) return {"!(" + a.text + ")", a.mask ^ 0b111111};
    auto b = expression(rng, depth - 1);
    static const char *ops[] = {"||", "&&", " "};
    int op = rng() % 3;
    return {"(" + a.text + ")" + ops[op] + "(" + b.text + ")",
            op == 0 ? a.mask | b.mask : a.mask & b.mask};
}

static void random_queries() {
    fixture();
    build_index();
    std::mt19937 rng(7108);
    vector<Query> cases;
    for (int i = 0; i < 100; ++i) {
        auto expr = expression(rng, 4);
        Query query{expr.text, {}};
        for (int bit = 0; bit < 6; ++bit)
            if (expr.mask & (1u << bit)) query.ids.push_back(bit + 1);
        cases.push_back(query);
    }
    search("index", cases, false);
}

static void normalization() {
    corpus({{"РУКИ ЁЛКА", "машинами"}});
    build_index("stem", "stem-ru-v1");
    search("stem", {{"рука", {1}}, {"елки", {1}}, {"машина", {1}}});
}

static void pages() {
    vector<Document> docs;
    for (int i = 0; i < 101; ++i) docs.push_back({"Общий " + to_string(i), "общий"});
    corpus(docs);
    build_index();
    for (int offset : {0, 1, 49, 50, 51, 100, 101}) {
        Query q{"общий", {}};
        for (int id = offset + 1; id <= offset + 50 && id <= 101; ++id) q.ids.push_back(id);
        std::istringstream out(run({"ir_search", "--index", "index", "--offset", to_string(offset),
                                    "--limit", "50"}, q.text));
        check_block(out, 1, q, 101);
        CHECK(out.peek() == EOF);
    }
}

void search_tests() {
    scenario("search.golden_and_errors", golden);
    scenario("search.random_expressions", random_queries);
    scenario("search.stem_normalization", normalization);
    scenario("search.page_boundaries", pages);
}
