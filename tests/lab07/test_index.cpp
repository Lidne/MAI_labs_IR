#include "unit.h"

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

static void reader() {
    fixture();
    build_index();
    ir::IndexReader index{};
    ir::Error error{};
    CHECK(ir::index_open(&index, "index", &error));
    CHECK(index.document_count == 6 && index.profile == ir::BASE);
    ir::DocIdArray ids{};
    CHECK(ir::index_lookup(&index, slice("институт"), &ids, &error));
    CHECK(ids.size == 2 && ids.data[0] == 2 && ids.data[1] == 5);
    CHECK(ir::index_lookup(&index, slice("нет"), &ids, &error));
    CHECK(ids.size == 0);
    ir::release(&ids);
    ir::Buffer title{}, url{};
    CHECK(ir::index_document(&index, 5, &title, &url, &error));
    CHECK(string(title.data, title.size) == "Авиационный институт");
    CHECK(string(url.data, url.size) == "https://fixture.invalid/005");
    ir::release(&title);
    ir::release(&url);
    ir::index_close(&index);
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
    build_index("large", ir::BASE, 8);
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
    build_index("stem", ir::STEM_RU);
    struct Mutation { string name; size_t offset; string value; };
    vector<Mutation> changes = {
        {"dict.bin", 0, "BADMAGIC"}, {"dict.bin", 8, little(99)},
        {"dict.bin", 96, little(UINT64_MAX, 8)}, {"dict.bin", 108, little(999)},
        {"postings.bin", 96, little(0)}, {"docs.bin", 96, little(0, 8)}
    };
    auto reject = [] { ir::Error error{}; CHECK(!valid_index("index", error) && error.code == 2); };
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

static void preserve_existing() {
    fixture();
    build_index();
    string before = read_file("index/dict.bin");
    const unsigned char snapshot[32] = {1};
    ir::Error error{};
    CHECK(!ir::build_index("corpus.bin", "index", snapshot, ir::BASE, 1024 * 1024, &error));
    CHECK(error.code == 2);
    CHECK(read_file("index/dict.bin") == before);
}

void index_tests() {
    scenario("index.reader", reader);
    scenario("index.i01_i07_binary_contract", binary_contract);
    scenario("index.i02_i05_i06_i10_multirun", multirun);
    scenario("index.i08_i09_corruptions", corruptions);
    scenario("index.i11_preserve_existing", preserve_existing);
}
