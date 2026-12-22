#include "cli.h"

static string tokenize(std::initializer_list<string> texts, int status = 0) {
    vector<Document> docs;
    for (const auto &text : texts) docs.push_back({"T", text});
    corpus(docs, true);
    return run({"ir_tokenize", "--corpus", "corpus.bin", "--stats", "stats.tsv", "--dump"}, "", status);
}

static void rules() {
    string input = "\uFEFFМАИ — Ёлка ёж COVID-19 B52 A320 C++ C# научно-технический 3.14 объе\u0301кт\t\nметод 🚀";
    vector<string> words = {"МАИ", "Ёлка", "ёж", "COVID", "19", "B52", "A320", "C", "C",
                            "научно", "технический", "3", "14", "объект", "метод"};
    string expected;
    size_t bytes = 0;
    for (const auto &word : words) {
        expected += "1\t" + word + "\n";
        bytes += word.size();
    }
    CHECK(tokenize({input}) == expected);
    string stats = read_file("stats.tsv");
    for (string row : vector<string>{"tokens\t15", "token_characters\t56",
                                     "token_bytes\t" + to_string(bytes), "text_bytes\t" + to_string(input.size())})
        CHECK(stats.find("\n" + row + "\n") != string::npos);
}

static void boundaries() {
    CHECK(tokenize({"", "🚀\t\r\n", "end", "start"}) == "3\tend\n4\tstart\n");
    CHECK(tokenize({"🚀"}).empty());
    CHECK(read_file("stats.tsv").find("mean_token_bytes\tN/A") != string::npos);
}

static void long_token() {
    string word, tail, expected;
    for (int i = 0; i < 10000; ++i) {
        word += "я";
        tail += "x ";
        expected += "1\tx\n";
    }
    CHECK(tokenize({word + " " + tail}) == "1\t" + word + "\n" + expected);
}

static void invalid_utf8() {
    for (auto bad : {"\xc0\xaf", "\xed\xa0\x80", "\xf4\x90\x80\x80", "\x80", "\xe2\x82", "\xd0x"}) {
        tokenize({bad}, 2);
        CHECK(read_file("stderr").find("doc_id=1") != string::npos);
    }
}

static void truncated() {
    corpus({{"T", "word"}});
    fs::resize_file("corpus.bin", fs::file_size("corpus.bin") - 1);
    run({"ir_tokenize", "--corpus", "corpus.bin", "--stats", "stats.tsv"}, "", 2);
}

static void golden(string name) {
    string profile = name == "ru" ? "stem-ru-v1" : "stem-en-v1";
    std::istringstream pairs(read_file(root / "tests/expected" / (name + ".tsv")));
    string input, expected, word, stem;
    while (pairs >> word) {
        CHECK(pairs >> stem);
        input += word + "\n";
        expected += stem + "\n";
    }
    CHECK(!input.empty());
    input.pop_back();
    CHECK(run({"ir_stem", "--profile", profile}, input) == expected);
}

static void stem_cli() {
    CHECK(run({"ir_stem", "--profile", "base-v1"}, "ЁЛКА\r\nA320\n") == "елка\na320\n");
    for (auto bad : {"two words\n", "\n", "word!\n", "\xff\n"})
        run({"ir_stem", "--profile", "stem-ru-v1"}, bad, 2);
    run({"ir_stem", "--profile", "other"}, "", 2);
}

static void profiles() {
    CHECK(sha256(root / "config/base-v1.json") == "8bde39498f7794bbf8da9d094b3604c6c61d0427b13c286f00618b285dc802f2");
    CHECK(sha256(root / "config/stem-ru-v1.json") == "1c2c975c7bf23f6d15aa4ab97c797928de28dd4c18cd8693dcca369255679ff4");
    CHECK(sha256(root / "config/stem-en-v1.json") == "99b2f0b63ce1d3b42aa89a6ab3da4695c57f51081249ba76cce23e3a91f84edb");
    CHECK(read_file(root / "config/stem-en-v1.json").find("\"yo\":\"е\"") != string::npos);
}

static void english_index() {
    corpus({{"Connections", "activated cancer patients IL6"},
            {"Connecting", "activation cancers patient IL6"}, {"Control", "connectionless therapy"}});
    build_index("base");
    build_index("stem", "stem-en-v1");
    vector<Query> cases;
    for (auto q : {"connect", "CONNECTIONS", "connecting", "activated patients", "activation patient", "IL6"})
        cases.push_back({q, {1, 2}});
    search("stem", cases);
    search("base", {{"connect", {}}});
    string hex = sha256(root / "config/stem-en-v1.json"), digest;
    for (size_t i = 0; i < hex.size(); i += 2)
        digest += static_cast<char>(std::stoi(hex.substr(i, 2), nullptr, 16));
    for (auto file : {"stem/dict.bin", "stem/docs.bin", "stem/postings.bin"})
        CHECK(read_file(file).substr(56, 32) == digest);
    write_file("stem/docs.bin", read_file("base/docs.bin"));
    run({"ir_inspect", "--index", "stem", "--verify"}, "", 2);
}

void text_tests() {
    scenario("tokenization.rules_and_statistics", rules);
    scenario("tokenization.document_boundaries", boundaries);
    scenario("tokenization.long_token_and_repetitions", long_token);
    scenario("tokenization.invalid_utf8", invalid_utf8);
    scenario("tokenization.truncated_corpus", truncated);
    scenario("stem.ru_golden", [] { golden("ru"); });
    scenario("stem.base_and_cli_errors", stem_cli);
    scenario("stem.en01_rules", [] { golden("en01"); });
    scenario("stem.en02_biomedical", [] { golden("en02"); });
    scenario("stem.en03_mixed_and_y", [] {
        golden("en03");
        CHECK(run({"ir_stem", "--profile", "stem-en-v1"}, string(10000, 'y') + "\n") == string(9999, 'y') + "i\n");
    });
    scenario("stem.en04_profile_bytes", profiles);
    scenario("stem.en05_index_search_and_mixing", english_index);
}
