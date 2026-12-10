# Запуск ЛР07

Linux/WSL, g++ C++17, Make, общая .venv с requirements.txt. Из корня:

```sh
make all
make test
make test-sanitize
make pipeline SNAPSHOT=data/snapshots/S1
bin/ir_inspect --index artifacts/pipeline/SNAPSHOT_SHA/base-v1 --verify
bin/ir_inspect --index artifacts/pipeline/SNAPSHOT_SHA/stem-en-v1 --verify
make benchmark SNAPSHOT=data/snapshots/S1
make reports
```

SNAPSHOT_SHA в примере заменить на SHA-256 из manifest: pipeline печатает точную папку результата. Актуальный снимок английского HTML MDPI + Frontiers имеет language=en/stem_profile=stem-en-v1. Ручная сборка: `bin/ir_index --corpus data/snapshots/S1/corpus.bin --snapshot-sha HEX --profile stem-en-v1 --memory-mib 256 --out artifacts/index-stem`. HEX берётся из manifest после проверки полного corpus.bin. Родительскую папку создать заранее, --out должен отсутствовать; промежуточные файлы вебу не передавать.

Три файла обязаны иметь одинаковые snapshot/profile digest. Reader поддерживает base-v1/stem-ru-v1/stem-en-v1; третий добавлен без изменения бинарного формата v1 или digest старых профилей. Поиск наследует профиль из индекса. Для сравнения base/en использовать один SHA, а не два независимо экспортированных корпуса.

Заголовки и таблицы полностью описаны в report.md и контракте. SQLite не является поисковым индексом. Полный снимок и сырые данные передаются один раз; восстановление индексов pipeline не требует сети. Immutable snapshot и frozen source.sqlite не изменять. Настоящие результаты — docs/specs/index.md, stem-en.md, biomed-state.md, artifacts/tests и report.md. Наличие команд не подтверждает полный прогон.
