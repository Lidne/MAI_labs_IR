#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."
source tools/demo/corpus.sh

make bin/ir_index bin/ir_inspect
mkdir -p artifacts/demo
if (( $# == 0 )); then
    out=$(mktemp -d artifacts/demo/lab07-XXXXXX)
else
    out=$1
    mkdir -- "$out"
fi

sha=$(sha256sum "$corpus" | cut -d ' ' -f 1)
for profile in base-v1 stem-en-v1; do
    printf '\nИндекс %s\n' "$profile"
    bin/ir_index --corpus "$corpus" --snapshot-sha "$sha" \
        --profile "$profile" --memory-mib 256 --out "$out/$profile"
    bin/ir_inspect --index "$out/$profile" --verify
    bin/ir_inspect --index "$out/$profile" --dump |
        awk -F '\t' 'NR <= 4 || $2 == "microbiome" || $2 == "microbiom"'
    ls -lh "$out/$profile/"*.bin
done
printf '\nИндексы в %s\n' "$out"
