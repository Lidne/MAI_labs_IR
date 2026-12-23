#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."

web=false
if [[ ${1:-} == --web ]]; then
    web=true
    shift
fi
if (( $# != 0 )); then
    printf 'Запуск: bash tools/demo/lab08.sh [--web]\n' >&2
    exit 2
fi

make bin/ir_search
mkdir -p artifacts/demo
out=$(mktemp -d artifacts/demo/lab08-XXXXXX)
bash tools/demo/lab07.sh "$out/indices"
index="$out/indices/stem-en-v1"

if [[ $web == true ]]; then
    printf '\nОткрой http://127.0.0.1:8080/ в браузере. Остановка через Ctrl+C.\n'
    exec .venv/bin/python src/lab08_search/main.py --index "$index" --port 8080
fi

queries=('cancer' 'immune && !therapy' '(cancer || immune) && gene')
printf '\nДемонстрационные запросы\n'
printf '%s\n' "${queries[@]}"
printf '\nРезультаты поиска\n'
printf '%s\n' "${queries[@]}" | bin/ir_search --index "$index" --limit 3
