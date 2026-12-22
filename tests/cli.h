#pragma once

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
string run(vector<string> args, const string &input = "", int expected = 0);
string sha256(const fs::path &path);
string little(uint64_t value, unsigned size = 4);

struct Document {
    string title, body;
};
void corpus(const vector<Document> &docs, bool raw = false);
void fixture();
vector<string> index_args(string name, string profile = "base-v1", int memory = 1);
void build_index(string name = "index", string profile = "base-v1", int memory = 1);

struct Query {
    string text;
    vector<int> ids;
    bool error = false;
};
void search(const string &index, const vector<Query> &cases, bool final_newline = true);

using Test = void (*)();
void scenario(const char *name, Test test);
void text_tests();
void index_tests();
void search_tests();
