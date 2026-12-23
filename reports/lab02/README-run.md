# Запуск ЛР02

Команды выполняются из корня проекта в Ubuntu WSL с общей .venv. Сырые страницы, очередь и решения находятся в MongoDB ir_biomed. Для готового корпуса повторный сбор не нужен.

```sh
make status-biomed
make test
make reports SNAPSHOT=data/snapshots/biomed-full
```

Для выгрузки из остановленного сборщика в новый каталог выполните команду

```sh
.venv/bin/python src/lab01_corpus/export.py --mongo-config config/crawler-biomed-mongo.yaml --decisions --exclusions data/raw/ir_biomed.mongo.export-exclusions.json --out data/snapshots/biomed-repeat --require-full
```

Сравните snapshot_sha256 с docs/specs/biomed-state.md. Журналы лежат в artifacts/tests/release.log и artifacts/full/mongo.log. Для нового сбора на пустой базе см. README.md.
