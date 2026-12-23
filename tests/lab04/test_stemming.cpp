#include "unit.h"

static string normalize(const string &word, int profile) {
    ir::Buffer result{};
    ir::Error error{};
    CHECK(ir::normalize_token(slice(word), profile, &result, &error));
    string value(result.data, result.size);
    ir::release(&result);
    return value;
}

static void golden(string name) {
    int profile = name == "ru" ? ir::STEM_RU : ir::STEM_EN;
    std::istringstream pairs(read_file(root / "tests/lab04/expected" / (name + ".tsv")));
    string word, stem;
    CHECK(pairs.peek() != EOF);
    while (pairs >> word) {
        CHECK(pairs >> stem);
        string actual = normalize(word, profile);
        if (actual != stem)
            throw std::runtime_error(word + " expected " + stem + ", got " + actual);
    }
}

static void normalization() {
    CHECK(normalize("ЁЛКА", ir::BASE) == "елка");
    CHECK(normalize("A320", ir::BASE) == "a320");
    CHECK(ir::parse_profile("other") == -1);
    for (auto bad : {"two words", "word!", "\xff"}) {
        ir::Buffer result{};
        ir::Error error{};
        CHECK(!ir::normalize_token(slice(bad), ir::STEM_RU, &result, &error));
        ir::release(&result);
        CHECK(error.code == 2);
    }
}

static void english_index() {
    corpus({{"Connections", "activated cancer patients IL6"},
            {"Connecting", "activation cancers patient IL6"}, {"Control", "connectionless therapy"}});
    build_index("base");
    build_index("stem", ir::STEM_EN);
    vector<Query> cases;
    for (auto q : {"connect", "CONNECTIONS", "connecting", "activated patients", "activation patient", "IL6"})
        cases.push_back({q, {1, 2}});
    search("stem", cases);
    search("base", {{"connect", {}}});
    const auto *digest = reinterpret_cast<const char *>(ir::profile_digest(ir::STEM_EN));
    for (auto file : {"stem/dict.bin", "stem/docs.bin", "stem/postings.bin"})
        CHECK(read_file(file).substr(56, 32) == string(digest, 32));
    write_file("stem/docs.bin", read_file("base/docs.bin"));
    ir::Error error{};
    CHECK(!valid_index("stem", error) && error.code == 2);
}

void stemming_tests() {
    scenario("stem.ru_golden", [] { golden("ru"); });
    scenario("stem.normalization", normalization);
    scenario("stem.en01_rules", [] { golden("en01"); });
    scenario("stem.en02_biomedical", [] { golden("en02"); });
    scenario("stem.en03_mixed_and_y", [] {
        golden("en03");
        CHECK(normalize(string(10000, 'y'), ir::STEM_EN) == string(9999, 'y') + "i");
    });
    scenario("stem.en05_index_search_and_mixing", english_index);
}
