# Запуск ЛР05

Linux/WSL, C++17, Make, Python .venv с matplotlib из requirements.txt. Из корня:

```sh
make all
make fixtures
mkdir -p artifacts/lab05
bin/ir_freq --corpus build/fixture/corpus.bin --profile base-v1 --out artifacts/lab05/frequencies.tsv
.venv/bin/python src/lab05_zipf/plot.py --frequencies artifacts/lab05/frequencies.tsv --out artifacts/lab05/zipf
make test
make pipeline SNAPSHOT=data/snapshots/biomed-full
make reports SNAPSHOT=data/snapshots/biomed-full
```

Для полного измерения заменить фикстуру на общий corpus.bin с проверенным manifest. График фикстуры является проверкой кода. --out у plot.py задаёт префикс PNG/SVG. Частоты и ранги считает C++, Python получает только TSV. Профиль фиксирован base-v1; не использовать df или stem-частоты вместо cf.

Актуальный реальный вход — английские HTML-статьи MDPI + Frontiers, очищенные от Abstract/References/таблиц и допущенные по >=2000 слов body. Base-v1 сохраняет стоп-слова и не применяет stem-en-v1. Сумма cf должна совпадать с T ir_tokenize того же snapshot SHA; V сравнивается с base-индексом. Число слов допуска, df и stem-словарь имеют другой смысл.


HTML и решения остаются в MongoDB. Снимок biomed-full неизменяем. Для повторных запусков задайте новые PIPELINE_OUT и BENCHMARK_OUT. Журналы — artifacts/tests/ и artifacts/full/.
