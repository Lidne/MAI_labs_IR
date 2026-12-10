# Запуск ЛР04

Linux/WSL, C++17, Make, общая Python .venv с requirements.txt. Все команды из корня:

```sh
make all
printf 'connection\nconnections\nconnecting\n' | bin/ir_stem --profile stem-en-v1
printf 'PATIENTS\nIL6\n' | bin/ir_stem --profile base-v1
.venv/bin/python tests/test_stem_en.py
make test
make test-sanitize
make pipeline SNAPSHOT=data/snapshots/S1
make benchmark SNAPSHOT=data/snapshots/S1
make reports
```

Ir_stem принимает строго одно слово на строку; реальный поиск вызывает normalize_token общим C++-путём ровно один раз. Актуальный stem-en-v1 реализует Porter1980 для чистых ASCII-букв; смешанные/цифровые и русские токены не усекаются после общей нормализации. Короткие<=2 сохраняются, словарных исключений нет. Старый stem-ru-v1 доступен для совместимости. Правила и SHA — config/stem-en-v1.json, docs/specs/stem-en.md; менять правила без нового профиля и перестройки индексов нельзя.

Для реального английского HTML-снимка MDPI + Frontiers pipeline выбирает base-v1/stem-en-v1. Ручная оценка:

```sh
.venv/bin/python src/lab04_stemming/evaluate.py prepare --snapshot data/snapshots/S1 --base artifacts/pipeline/SNAPSHOT_SHA/base-v1 --stem artifacts/pipeline/SNAPSHOT_SHA/stem-en-v1 --out artifacts/quality/S1
# Вручную заполнить relevant=true/false и rationale в labels.json по pool.json.
.venv/bin/python src/lab04_stemming/evaluate.py score --prepared artifacts/quality/S1 --labels artifacts/quality/S1/labels.json --out artifacts/quality/S1/scores.json
```

SNAPSHOT_SHA заменить реальным digest manifest. Для language=en список по умолчанию — config/evaluation-queries-biomed.json; prepare требует новый --out и сохраняет audit отдельно от слепого пула. Score отвергает незаполненные/дублирующие метки, P@5 делит строго на 5. Полный корпус и исходный HTML передаются одним комплектом; snapshot/frozen hardlink неизменяемы. Полная P@5 не возникает из synthetic golden и должна оставаться незаполненной до ручной оценки. Текущее состояние — report.md, docs/specs/quality.md и biomed-state.md.
