#include "cli.h"

#include <cstdlib>
#include <fstream>
#include <iostream>
#include <sys/wait.h>
#include <unistd.h>

const fs::path root = fs::current_path();
static const fs::path bin = fs::absolute(getenv("IR_BIN") ? getenv("IR_BIN") : "bin");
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

// Separate files avoid pipe deadlocks with large stdin and token dumps.
string run(vector<string> args, const string &input, int expected) {
    write_file("stdin", input);
    if (args.front() != "sha256sum") args.front() = (bin / args.front()).string();
    vector<char *> argv;
    for (auto &arg : args) argv.push_back(arg.data());
    argv.push_back(nullptr);
    pid_t pid = fork();
    CHECK(pid >= 0);
    if (!pid) {
        if (!freopen("stdin", "rb", stdin) || !freopen("stdout", "wb", stdout) ||
            !freopen("stderr", "wb", stderr)) _exit(126);
        alarm(60);
        execvp(argv[0], argv.data());
        _exit(127);
    }
    int status;
    CHECK(waitpid(pid, &status, 0) == pid);
    if (!WIFEXITED(status) || WEXITSTATUS(status) != expected) {
        string detail = WIFEXITED(status) ? "exit " + to_string(WEXITSTATUS(status))
                                         : "signal " + to_string(WTERMSIG(status));
        throw std::runtime_error(args.front() + " " + detail + ", expected " +
                                 to_string(expected) + "\n" + read_file("stderr"));
    }
    return read_file("stdout");
}

string sha256(const fs::path &path) {
    return run({"sha256sum", path.string()}).substr(0, 64);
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

vector<string> index_args(string name, string profile, int memory) {
    return {"ir_index", "--corpus", "corpus.bin", "--snapshot-sha", sha256("corpus.bin"),
            "--profile", profile, "--memory-mib", to_string(memory), "--out", name};
}

void build_index(string name, string profile, int memory) {
    run(index_args(name, profile, memory));
    run({"ir_inspect", "--index", name, "--verify"});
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
    text_tests();
    index_tests();
    search_tests();
    std::cout << total << " C++ scenarios, " << failures << " failed\n";
    return failures != 0;
}
