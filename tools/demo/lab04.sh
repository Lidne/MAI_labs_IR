#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."
source tools/demo/corpus.sh

make bin/ir_stem bin/ir_tokenize
mkdir -p artifacts/demo
out=$(mktemp -d artifacts/demo/lab04-XXXXXX)

dump_first_document "$out" |
    awk -F '\t' 'length($2) >= 6 && !seen[$2]++ && count < 12 { print $2; count++ }' \
    > "$out/words.txt"
bin/ir_stem --profile base-v1 < "$out/words.txt" > "$out/base-v1.txt"
bin/ir_stem --profile stem-en-v1 < "$out/words.txt" > "$out/stem-en-v1.txt"

printf '\nСлова из первой статьи корпуса %s\n' "$corpus"
printf 'Слово\tbase-v1\tstem-en-v1\n'
paste "$out/words.txt" "$out/base-v1.txt" "$out/stem-en-v1.txt"
