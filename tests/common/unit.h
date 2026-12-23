#pragma once
#include "lab03_tokenization/text.h"
#include "lab07_index/index.h"

#include <filesystem>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

namespace fs = std::filesystem;
using std::string;
using std::to_string;
using std::vector;

#define CHECK(expr) do { if (!(expr)) throw std::runtime_error( \
    string(__FILE__) + ":" + to_string(__LINE__) + " " #expr); } while (false)

extern const fs::path root;
string read_file(const fs::path &path);
void write_file(const fs::path &path, const string &bytes);
inline ir::Slice slice(const string &text) {
    CHECK(text.size() <= UINT32_MAX);
    return {text.data(), static_cast<uint32_t>(text.size())};
}

string little(uint64_t value, unsigned size = 4);

struct Document {
    string title, body;
};
void corpus(const vector<Document> &docs, bool raw = false);
void fixture();
void build_index(const char *name = "index", int profile = ir::BASE, int memory = 1);
bool valid_index(const char *name, ir::Error &error);

struct Query {
    string text;
    vector<int> ids;
    bool error = false;
};
void search(const char *index, const vector<Query> &cases);

string frequencies(int memory, int status = 0);

using Test = void (*)();
void scenario(const char *name, Test test);
void tokenization_tests();
void stemming_tests();
void zipf_tests();
void index_tests();
void search_tests();
