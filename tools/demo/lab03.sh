#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."
source tools/demo/corpus.sh

make bin/ir_tokenize
mkdir -p artifacts/demo
out=$(mktemp -d artifacts/demo/lab03-XXXXXX)

printf '\nПервые токены первой статьи\n'
dump_first_document "$out" | awk 'NR <= 12'

printf '\nСтатистика корпуса %s\n' "$corpus"
bin/ir_tokenize --corpus "$corpus" --stats "$out/stats.tsv"
cat "$out/stats.tsv"
printf '\nРезультаты в %s\n' "$out"
