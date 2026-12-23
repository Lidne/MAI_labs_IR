#include "unit.h"

#include <cmath>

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
}

void zipf_tests() {
    scenario("zipf.z01_z03_and_empty", zipf);
}
