#include "cli.h"

#include <cmath>
#include <map>

using Postings = std::map<string, vector<int>>;

// Decode the v1 layout independently of the production reader.
static uint64_t number(const string &bytes, size_t pos, size_t width = 8) {
    CHECK(pos <= bytes.size() && width <= bytes.size() - pos);
    uint64_t value = 0;
    for (size_t i = 0; i < width; ++i)
        value |= uint64_t(static_cast<unsigned char>(bytes[pos + i])) << (8 * i);
    return value;
}

static Postings read_index(const fs::path &dir) {
    string dict = read_file(dir / "dict.bin"), posts = read_file(dir / "postings.bin");
    Postings result;
    size_t count = number(dict, 88);
    CHECK(count <= (dict.size() - 96) / 24);
    for (size_t i = 0; i < count; ++i) {
        size_t pos = 96 + i * 24;
        size_t length = number(dict, pos + 8, 4);
        string term = dict.substr(number(dict, pos), length);
        CHECK(term.size() == length && !result.count(term));
        size_t df = number(dict, pos + 12, 4), offset = number(dict, pos + 16);
        CHECK(offset <= posts.size() && df <= (posts.size() - offset) / 4);
        for (size_t j = 0; j < df; ++j)
            result[term].push_back(number(posts, offset + j * 4, 4));
    }
    CHECK(result.size() == count);
    return result;
}

static void binary_contract() {
    fixture();
    build_index();
    Postings expected = {{"авиационный", {5}}, {"автомобиль", {1, 2}}, {"дорога", {1, 2}},
                         {"желтый", {2}}, {"и", {3}}, {"институт", {2, 5}}, {"красный", {1}},
                         {"механизм", {4}}, {"ноги", {3}}, {"руки", {3, 4}}, {"самолет", {5}}, {"человек", {3}}};
    CHECK(read_index("index") == expected);
    CHECK(fs::file_size("index/postings.bin") == 96 + 4 * 16);
    string docs = read_file("index/docs.bin");
    vector<string> titles = {"Красный автомобиль", "Желтый автомобиль", "Руки и ноги",
                             "Руки", "Авиационный институт", "🚀"};
    CHECK(number(docs, 88) == titles.size());
    for (size_t i = 0; i < titles.size(); ++i) {
        size_t pos = 96 + i * 24;
        CHECK(docs.substr(number(docs, pos), number(docs, pos + 16, 4)) == titles[i]);
        CHECK(docs.substr(number(docs, pos + 8), number(docs, pos + 20, 4)) ==
              "https://fixture.invalid/00" + to_string(i + 1));
    }
}

static string frequencies(int memory, int status = 0) {
    string file = "freq-" + to_string(memory) + ".tsv";
    run({"ir_freq", "--corpus", "corpus.bin", "--profile", "base-v1",
         "--memory-mib", to_string(memory), "--out", file}, "", status);
    return status ? "" : read_file(file);
}

static void multirun() {
    string words;
    Postings expected = {{"документ", {1}}};
    for (int i = 0; i < 50000; ++i) {
        string term = "терм" + to_string(i % 1300);
        words += term + " ";
        expected[term] = {1};
    }
    corpus({{"Документ", words}});
    build_index("small");
    build_index("large", "base-v1", 8);
    string manifest = read_file("small/manifest.json");
    auto pos = manifest.find("\"initial_runs\"");
    CHECK(pos != string::npos);
    auto colon = manifest.find(':', pos);
    CHECK(colon != string::npos && std::stoi(manifest.substr(colon + 1)) > 1);
    pos = manifest.find("\"temporary_bytes\"");
    CHECK(pos != string::npos);
    CHECK(std::stoull(manifest.substr(manifest.find(':', pos) + 1)) > 0);
    CHECK(read_index("small") == expected);
    for (auto name : {"dict.bin", "postings.bin", "docs.bin"})
        CHECK(read_file(fs::path("small") / name) == read_file(fs::path("large") / name));
    string data = frequencies(1);
    CHECK(data == frequencies(8));
    std::istringstream rows(data);
    string line, term;
    std::getline(rows, line);
    int total = 0, rank, cf;
    while (std::getline(rows, line)) {
        std::istringstream row(line);
        CHECK(row >> rank >> term >> cf);
        total += cf;
    }
    CHECK(total == 50001);
}

static void corruptions() {
    fixture();
    build_index();
    build_index("stem", "stem-ru-v1");
    struct Mutation { string name; size_t offset; string value; };
    vector<Mutation> changes = {
        {"dict.bin", 0, "BADMAGIC"}, {"dict.bin", 8, little(99)},
        {"dict.bin", 96, little(UINT64_MAX, 8)}, {"dict.bin", 108, little(999)},
        {"postings.bin", 96, little(0)}, {"docs.bin", 96, little(0, 8)}
    };
    auto reject = [] { run({"ir_inspect", "--index", "index", "--verify"}, "", 2); };
    for (const auto &change : changes) {
        string path = "index/" + change.name;
        string original = read_file(path);
        write_file(path, string(original).replace(change.offset, change.value.size(), change.value));
        reject();
        write_file(path, original);
    }
    string docs = read_file("index/docs.bin");
    write_file("index/docs.bin", read_file("stem/docs.bin"));
    reject();
    write_file("index/docs.bin", docs);
    fs::resize_file("index/postings.bin", fs::file_size("index/postings.bin") - 1);
    reject();
}

static void zipf() {
    corpus({{"", "кот кот пес А а Ё е"}});
    std::istringstream rows(frequencies(1));
    string line, term;
    std::getline(rows, line);
    CHECK(line == "rank\tterm\tcf\trelative_frequency\tzipf_expected");
    double sum = 0, relative, predicted;
    int n = 0, rank, cf;
    for (auto word : {"а", "е", "кот", "пес"}) {
        CHECK(rows >> rank >> term >> cf >> relative >> predicted);
        ++n;
        CHECK(rank == n && term == word && cf == (n == 4 ? 1 : 2));
        CHECK(std::abs(relative - cf / 7.0) < 1e-10);
        CHECK(std::abs(predicted - 7.0 / (1 + 0.5 + 1.0 / 3 + 0.25) / n) < 1e-8);
        sum += predicted;
    }
    CHECK(!(rows >> line) && std::abs(sum - 7) < 1e-8);
    corpus({});
    frequencies(8, 2);
    CHECK(read_file("stderr").find("Нет токенов") != string::npos);
}

static void preserve_existing() {
    fixture();
    build_index();
    string before = read_file("index/dict.bin");
    run(index_args("index"), "", 2);
    CHECK(read_file("index/dict.bin") == before);
}

void index_tests() {
    scenario("zipf.z01_z03_and_empty", zipf);
    scenario("index.i01_i07_binary_contract", binary_contract);
    scenario("index.i02_i05_i06_i10_multirun", multirun);
    scenario("index.i08_i09_corruptions", corruptions);
    scenario("index.i11_preserve_existing", preserve_existing);
}
