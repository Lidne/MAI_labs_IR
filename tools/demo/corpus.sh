# Путь к корпусу для всех демонстраций. Относительный путь считается от корня проекта.
corpus="data/snapshots/biomed-demo-200/corpus.bin"

if [[ ! -f $corpus ]]; then
    printf 'Корпус не найден: %s. Проверь путь в tools/demo/corpus.sh.\n' "$corpus" >&2
    return 1
fi

dump_first_document() {
    local out=$1
    PYTHONPATH=src/common .venv/bin/python - "$corpus" "$out/first-document" <<'PY'
from pathlib import Path
import sys

from benchmark import subset

subset(Path(sys.argv[1]), Path(sys.argv[2]), 1)
PY
    bin/ir_tokenize --corpus "$out/first-document/corpus.bin" \
        --stats "$out/first-document/stats.tsv" --dump
}
