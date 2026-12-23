#include "unit.h"

static bool collect(ir::Slice token, void *context, ir::Error *) {
    static_cast<vector<string> *>(context)->emplace_back(token.data, token.bytes);
    return true;
}

static vector<string> tokens(const string &input) {
    vector<string> words;
    ir::Error error{};
    CHECK(ir::tokenize(slice(input), collect, &words, &error));
    return words;
}

static void rules() {
    string input = "\uFEFFМАИ — Ёлка ёж COVID-19 B52 A320 C++ C# научно-технический 3.14 объе\u0301кт\t\nметод 🚀";
    vector<string> words = {"МАИ", "Ёлка", "ёж", "COVID", "19", "B52", "A320", "C", "C",
                            "научно", "технический", "3", "14", "объект", "метод"};
    CHECK(tokens(input) == words);
}

static void boundaries() {
    CHECK(tokens("").empty());
    CHECK(tokens("🚀\t\r\n").empty());
    CHECK(tokens("end") == vector<string>{"end"});
    CHECK(tokens("start") == vector<string>{"start"});
}

static void long_token() {
    string word, tail;
    for (int i = 0; i < 10000; ++i) {
        word += "я";
        tail += "x ";
    }
    vector<string> expected(10001, "x");
    expected.front() = word;
    CHECK(tokens(word + " " + tail) == expected);
}

static void invalid_utf8() {
    for (auto bad : {"\xc0\xaf", "\xed\xa0\x80", "\xf4\x90\x80\x80", "\x80", "\xe2\x82", "\xd0x"}) {
        ir::Error error{};
        vector<string> words;
        CHECK(!ir::tokenize(slice(bad), collect, &words, &error));
        CHECK(error.code == 2 && words.empty());
    }
}

static void sink_failure() {
    auto reject = [](ir::Slice, void *, ir::Error *error) {
        return ir::fail(error, 3, "sink failed");
    };
    ir::Error error{};
    CHECK(!ir::tokenize(slice("one two"), reject, nullptr, &error));
    CHECK(error.code == 3 && string(error.message) == "sink failed");
}

void tokenization_tests() {
    scenario("tokenization.rules", rules);
    scenario("tokenization.document_boundaries", boundaries);
    scenario("tokenization.long_token_and_repetitions", long_token);
    scenario("tokenization.invalid_utf8", invalid_utf8);
    scenario("tokenization.sink_failure", sink_failure);
}
