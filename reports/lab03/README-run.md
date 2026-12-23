# Запуск ЛР03

Linux/WSL, g++ C++17, Make, Python 3.12+. Общая .venv и зависимости requirements.txt. Из корня:

```sh
make all
make test
make test-sanitize
make fixtures
bin/ir_tokenize --corpus build/fixture/corpus.bin --stats build/fixture/token-stats.tsv --dump
bin/ir_tokenize --corpus data/snapshots/biomed-full/corpus.bin --stats artifacts/lab03/stats.tsv
make benchmark SNAPSHOT=data/snapshots/biomed-full
make reports SNAPSHOT=data/snapshots/biomed-full
```

Перед записью статистики создать родительскую папку, например mkdir -p artifacts/lab03. --dump использовать для малых входов: печать входит в замер CLI. Текстовый вывод дампа не заменяет бинарный корпус.

Профили base-v1/stem-ru-v1/stem-en-v1 и build/profiles_generated.h генерируются Makefile автоматически. Актуальный полный вход — английские HTML-статьи MDPI + Frontiers, снимок с language=en и stem_profile=stem-en-v1. Ir_tokenize считает исходные вхождения; английский стеммер подключают нормализация/индекс/запрос. Порог допуска 2000 слов body не заменяет T токенизатора. Научные α/β — разделители, T-cell и дроби разбиваются, IL6 сохраняется; это описанные ограничения, не ошибка UTF-8.


HTML и решения остаются в MongoDB. Снимок biomed-full неизменяем. Для повторных запусков задайте новые PIPELINE_OUT и BENCHMARK_OUT. Журналы — artifacts/tests/ и artifacts/full/.
