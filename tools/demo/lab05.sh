#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."
source tools/demo/corpus.sh

make bin/ir_freq
mkdir -p artifacts/demo
out=$(mktemp -d artifacts/demo/lab05-XXXXXX)

bin/ir_freq --corpus "$corpus" --profile base-v1 --out "$out/frequencies.tsv"
.venv/bin/python src/lab05_zipf/plot.py \
    --frequencies "$out/frequencies.tsv" --out "$out/zipf"

head -n 6 "$out/frequencies.tsv"
printf '\nТаблица %s/frequencies.tsv\nГрафик %s/zipf.png\n' "$out" "$out"
