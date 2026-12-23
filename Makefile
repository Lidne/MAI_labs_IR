PYTHON ?= .venv/bin/python
BIOMED_CONFIG ?= config/crawler-biomed-mongo.yaml
BIOMED_CANDIDATES ?= artifacts/corpus/biomed-pilot
CXX ?= g++
CXXFLAGS ?= -std=c++17 -O2 -Wall -Wextra -Werror
BIN ?= bin
PIPELINE_OUT ?= artifacts/pipeline
BENCHMARK_OUT ?= artifacts/benchmark
COMMON = src/common/core.cpp
TEXT = src/lab03_tokenization/text.cpp src/lab04_stemming/stem.cpp src/lab04_stemming/stem_en.cpp
RUNS = src/common/runs.cpp
READER = src/lab07_index/reader.cpp
HEADERS = $(wildcard src/common/*.h src/lab03_tokenization/*.h src/lab05_zipf/*.h src/lab07_index/*.h src/lab08_search/*.h)
PROGRAMS = ir_tokenize ir_stem ir_freq ir_index ir_inspect ir_search

.PHONY: all profiles fixtures test test-core test-sanitize pipeline benchmark reports package migrate-biomed prepare-biomed collect-biomed status-biomed clean
all: $(addprefix $(BIN)/,$(PROGRAMS))

build/profiles_generated.h: config/base-v1.json config/stem-ru-v1.json config/stem-en-v1.json tools/generate_profiles.py
	$(PYTHON) tools/generate_profiles.py

profiles: build/profiles_generated.h

$(BIN):
	mkdir -p $(BIN)

$(BIN)/ir_tokenize: src/lab03_tokenization/main.cpp $(COMMON) $(TEXT) $(HEADERS) build/profiles_generated.h | $(BIN)
	$(CXX) $(CXXFLAGS) $(COMMON) $(TEXT) $< -o $@

$(BIN)/ir_stem: src/lab04_stemming/main.cpp $(COMMON) $(TEXT) $(HEADERS) build/profiles_generated.h | $(BIN)
	$(CXX) $(CXXFLAGS) $(COMMON) $(TEXT) $< -o $@

$(BIN)/ir_freq: src/lab05_zipf/freq_main.cpp src/lab05_zipf/frequencies.cpp $(COMMON) $(RUNS) $(TEXT) $(HEADERS) build/profiles_generated.h | $(BIN)
	$(CXX) $(CXXFLAGS) $(COMMON) $(RUNS) $(TEXT) src/lab05_zipf/frequencies.cpp $< -o $@

$(BIN)/ir_index: src/lab07_index/index_main.cpp src/lab07_index/writer.cpp $(READER) $(COMMON) $(RUNS) $(TEXT) $(HEADERS) build/profiles_generated.h | $(BIN)
	$(CXX) $(CXXFLAGS) $(COMMON) $(RUNS) $(TEXT) $(READER) src/lab07_index/writer.cpp $< -o $@

$(BIN)/ir_inspect: src/lab07_index/inspect_main.cpp $(READER) $(COMMON) $(TEXT) $(HEADERS) build/profiles_generated.h | $(BIN)
	$(CXX) $(CXXFLAGS) $(COMMON) $(TEXT) $(READER) $< -o $@

$(BIN)/ir_search: src/lab08_search/main.cpp src/lab08_search/search.cpp $(READER) $(COMMON) $(TEXT) $(HEADERS) build/profiles_generated.h | $(BIN)
	$(CXX) $(CXXFLAGS) $(COMMON) $(TEXT) $(READER) src/lab08_search/search.cpp $< -o $@

fixtures:
	$(PYTHON) -m tests.common.make_fixtures

TEST_SOURCES = tests/common/unit.cpp tests/lab03/test_tokenization.cpp \
	tests/lab04/test_stemming.cpp tests/lab05/test_zipf.cpp \
	tests/lab07/test_index.cpp tests/lab08/test_search.cpp

TEST_MODULES = $(COMMON) $(RUNS) $(TEXT) src/lab05_zipf/frequencies.cpp \
	$(READER) src/lab07_index/writer.cpp src/lab08_search/search.cpp

$(BIN)/ir_tests: $(TEST_SOURCES) tests/common/unit.h $(TEST_MODULES) $(HEADERS) build/profiles_generated.h | $(BIN)
	$(CXX) $(CXXFLAGS) -Isrc -Itests/common $(TEST_SOURCES) $(TEST_MODULES) -o $@

.PHONY: test-cpp
test-cpp: fixtures $(BIN)/ir_tests
	$(BIN)/ir_tests

test: all fixtures $(BIN)/ir_tests
	IR_BIN=$(BIN) $(PYTHON) src/common/validate.py --suite all

test-core: all fixtures $(BIN)/ir_tests
	IR_BIN=$(BIN) $(PYTHON) src/common/validate.py --suite core

test-sanitize: fixtures
	$(MAKE) all build/sanitize/ir_tests BIN=build/sanitize CXXFLAGS='-std=c++17 -O1 -g -Wall -Wextra -Werror -fsanitize=address,undefined -fno-omit-frame-pointer -fno-pie -no-pie'
	IR_BIN=build/sanitize ASAN_OPTIONS=detect_leaks=1 UBSAN_OPTIONS=halt_on_error=1 $(PYTHON) src/common/validate.py --suite core --log artifacts/tests/sanitize.log

pipeline: all
	$(PYTHON) src/common/pipeline.py --snapshot "$(SNAPSHOT)" --out "$(PIPELINE_OUT)"

benchmark: all
	$(PYTHON) src/common/benchmark.py --snapshot "$(SNAPSHOT)" --out "$(BENCHMARK_OUT)"

reports:
	$(PYTHON) src/common/reports.py $(if $(strip $(SNAPSHOT)),--snapshot "$(SNAPSHOT)",)

package:
	$(PYTHON) src/common/package.py $(if $(strip $(SNAPSHOT)),--snapshot "$(SNAPSHOT)",)

migrate-biomed:
	$(PYTHON) src/lab01_corpus/biomed_migrate_mongo.py --config "$(BIOMED_CONFIG)"

prepare-biomed:
	@"$(PYTHON)" -c "import requests, yaml, bs4, protego, pymongo" 2>/dev/null || { \
		echo "Зависимости робота недоступны для $(PYTHON). Запустите make в том дистрибутиве WSL, где создана .venv (для текущего окружения — Ubuntu), или установите requirements.txt в своё окружение." >&2; \
		exit 1; \
	}
	$(PYTHON) src/lab01_corpus/biomed_seed_queue.py --config "$(BIOMED_CONFIG)" --candidates "$(BIOMED_CANDIDATES)" --mdpi-count 24000 --frontiers-count 24000

collect-biomed: prepare-biomed
	$(PYTHON) src/lab01_corpus/biomed_collect.py --config "$(BIOMED_CONFIG)"

status-biomed:
	$(PYTHON) src/lab02_crawler/manage.py status "$(BIOMED_CONFIG)"

clean:
	$(PYTHON) -c 'import shutil; shutil.rmtree("build", ignore_errors=True); shutil.rmtree("bin", ignore_errors=True)'
