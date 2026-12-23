#include "unit.h"
#include "lab05_zipf/frequencies.h"
#include "lab08_search/search.h"

#include <cstdlib>
#include <fstream>
#include <iostream>

const fs::path root = fs::current_path();
static int total, failures;

string read_file(const fs::path &path) {
    std::ifstream in(path, std::ios::binary);
    if (!in) throw std::runtime_error("Cannot read " + path.string());
    return string(std::istreambuf_iterator<char>(in), {});
}

void write_file(const fs::path &path, const string &bytes) {
    std::ofstream out;
    out.exceptions(std::ios::failbit | std::ios::badbit);
    out.open(path, std::ios::binary);
    out << bytes;
    out.close();
}

string little(uint64_t value, unsigned size) {
    string bytes;
    for (unsigned i = 0; i < size; ++i) {
        bytes += static_cast<char>(value & 255);
        value >>= 8;
    }
    return bytes;
}

void corpus(const vector<Document> &docs, bool raw) {
    string data = "IRCORP01" + little(1) + little(32) + little(docs.size(), 8) + little(0, 8);
    int id = 0;
    for (const auto &doc : docs) {
        string url = "https://fixture.invalid/" + to_string(++id);
        string text = raw ? doc.body : doc.title + "\n" + doc.body;
        data += little(id) + little(doc.title.size()) + little(url.size()) + little(7) +
                little(text.size(), 8) + doc.title + url + "fixture" + text;
    }
    write_file("corpus.bin", data);
}

void fixture() {
    fs::copy_file(root / "build/fixture/corpus.bin", "corpus.bin");
}

bool valid_index(const char *name, ir::Error &error) {
    ir::IndexReader reader{};
    if (!ir::index_open(&reader, name, &error)) return false;
    bool valid = ir::index_verify(&reader, &error);
    ir::index_close(&reader);
    return valid;
}

void build_index(const char *name, int profile, int memory) {
    const unsigned char snapshot[32] = {1}; // Synthetic ID for temporary test files.
    ir::Error error{};
    if (!ir::build_index("corpus.bin", name, snapshot, profile, memory * 1024ULL * 1024, &error)
        || !valid_index(name, error))
        throw std::runtime_error(error.message);
}

string frequencies(int memory, int status) {
    ir::Error error{};
    bool ok = ir::frequencies("corpus.bin", "freq.tsv", memory * 1024ULL * 1024, &error);
    CHECK(ok == (status == 0) && error.code == status);
    return ok ? read_file("freq.tsv") : "";
}

void search(const char *index, const vector<Query> &cases) {
    CHECK(!cases.empty());
    ir::IndexReader reader{};
    ir::Error error{};
    CHECK(ir::index_open(&reader, index, &error));
    for (const auto &q : cases) {
        ir::DocIdArray ids{};
        error = {};
        bool ok = ir::search(&reader, slice(q.text), &ids, &error);
        bool match = q.error ? !ok && error.code == 2 : ok && ids.size == q.ids.size();
        for (size_t i = 0; ok && match && i < ids.size; ++i)
            match = ids.data[i] == static_cast<uint32_t>(q.ids[i]);
        ir::release(&ids);
        if (!match) {
            ir::index_close(&reader);
            throw std::runtime_error("Unexpected result for " + q.text.substr(0, 100) + " " + error.message);
        }
    }
    ir::index_close(&reader);
}

void scenario(const char *name, Test test) {
    ++total;
    char directory[] = "/tmp/ir-test-XXXXXX";
    CHECK(mkdtemp(directory));
    fs::current_path(directory);
    try {
        test();
        std::cout << name << " ... ok" << std::endl;
    } catch (const std::exception &error) {
        ++failures;
        std::cerr << name << " ... FAIL " << error.what() << std::endl;
    }
    fs::current_path(root);
    fs::remove_all(directory);
}

int main() {
    tokenization_tests();
    stemming_tests();
    zipf_tests();
    index_tests();
    search_tests();
    std::cout << total << " C++ scenarios, " << failures << " failed\n";
    return failures != 0;
}
