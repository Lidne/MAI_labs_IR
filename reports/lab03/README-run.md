# Запуск ЛР03

Linux/WSL, g++ C++17, Make, Python 3.12+. Общая .venv и зависимости requirements.txt. Из корня:

```sh
make all
make test
make test-sanitize
make fixtures
bin/ir_tokenize --corpus build/fixture/corpus.bin --stats build/fixture/token-stats.tsv --dump
bin/ir_tokenize --corpus data/snapshots/S1/corpus.bin --stats artifacts/lab03/stats.tsv
make benchmark SNAPSHOT=data/snapshots/S1
make reports
```

Перед записью статистики создать родительскую папку, например mkdir -p artifacts/lab03. --dump использовать для малых входов: печать входит в замер CLI. Текстовый вывод дампа не заменяет бинарный корпус.

Профили base-v1/stem-ru-v1/stem-en-v1 и build/profiles_generated.h генерируются Makefile автоматически. Актуальный полный вход — английские HTML-статьи MDPI + Frontiers, снимок с language=en и stem_profile=stem-en-v1. Ir_tokenize считает исходные вхождения; английский стеммер подключают нормализация/индекс/запрос. Порог допуска 2000 слов body не заменяет T токенизатора. Научные α/β — разделители, T-cell и дроби разбиваются, IL6 сохраняется; это описанные ограничения, не ошибка UTF-8.

Локальная историческая фикстура make fixtures проверяет формат, UTF-8 и обратную совместимость, а tests/test_stem_en.py и tests/test_english_pipeline.py — английскую цепочку. Полный биомедицинский снимок передаётся один раз с сырым HTML; его immutable-данные и frozen hardlink не менять. IR_BIN выбирает санитайзерные CLI. Фактические журналы — artifacts/tests; ограничения — report.md, docs/specs/stem-en.md и biomed-state.md. Результаты старых космических пилотов не являются измерениями нового корпуса.
