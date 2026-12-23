# Запуск ЛР04

Linux/WSL, C++17, Make, общая Python .venv с requirements.txt. Все команды из корня:

```sh
make all
printf 'connection\nconnections\nconnecting\n' | bin/ir_stem --profile stem-en-v1
printf 'PATIENTS\nIL6\n' | bin/ir_stem --profile base-v1
make test-cpp
make test
make test-sanitize
make pipeline SNAPSHOT=data/snapshots/biomed-full
make benchmark SNAPSHOT=data/snapshots/biomed-full
make reports SNAPSHOT=data/snapshots/biomed-full
```

Ir_stem принимает строго одно слово на строку; реальный поиск вызывает normalize_token общим C++-путём ровно один раз. Актуальный stem-en-v1 реализует Porter1980 для чистых ASCII-букв; смешанные/цифровые и русские токены не усекаются после общей нормализации. Короткие<=2 сохраняются, словарных исключений нет. Старый stem-ru-v1 доступен для совместимости. Правила и SHA — config/stem-en-v1.json, docs/specs/stem-en.md; менять правила без нового профиля и перестройки индексов нельзя.

Для реального английского HTML-снимка MDPI + Frontiers pipeline выбирает base-v1/stem-en-v1. Ручная оценка:

```sh
.venv/bin/python src/lab04_stemming/evaluate.py prepare --snapshot data/snapshots/biomed-full --base artifacts/pipeline/SNAPSHOT_SHA/base-v1 --stem artifacts/pipeline/SNAPSHOT_SHA/stem-en-v1 --out artifacts/quality/biomed-full
# Вручную заполнить relevant=true/false и rationale в labels.json по pool.json.
.venv/bin/python src/lab04_stemming/evaluate.py score --prepared artifacts/quality/biomed-full --labels artifacts/quality/biomed-full/labels.json --out artifacts/quality/biomed-full/scores.json
```


HTML и решения остаются в MongoDB. Снимок biomed-full неизменяем. Для повторных запусков задайте новые PIPELINE_OUT и BENCHMARK_OUT. Журналы — artifacts/tests/ и artifacts/full/.
