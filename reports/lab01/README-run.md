# Запуск ЛР01

Среда: Linux/WSL, Python 3.12+, g++ с C++17, Make. Все команды из корня общего проекта. Системные пакеты не устанавливать; использовать существующие исправные инструменты.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
make all
make test
.venv/bin/python src/lab02_crawler/manage.py status config/crawler-biomed-pilot-mdpi.yaml
.venv/bin/python src/lab02_crawler/manage.py status config/crawler-biomed-pilot-frontiers.yaml
# Текущий комплект данных распаковывается отдельно от архива исходников.
make pipeline SNAPSHOT=data/snapshots/biomed-tested
make reports SNAPSHOT=data/snapshots/biomed-tested
```

Окружение создаётся один раз. Полный сбор в MongoDB запускается командой `make collect-biomed`. После статуса complete используйте команды экспорта и индексации из корневого README.md вместе с файлом `ir_biomed.mongo.export-exclusions.json`. Папка нового снимка должна отсутствовать.

`--freeze-raw` удерживает flock, выполняет WAL checkpoint и создаёт source.sqlite как hardlink, без второй физической копии большого HTML. Маркеры .frozen.json запрещают writer исходной БД и снимка. Не удалять маркер и не выполнять recheck frozen-файла; hardlink нельзя изменять сторонним инструментом. При активном писателе или провале --require-full команда отказывает. Эта операция предназначена для завершённого сбора, не для продолжающегося пилота.

Сырой SQLite/HTML и corpus.bin передаются одним общим комплектом, не семью копиями. Для восстановления без сети достаточно сверить SHA-256 manifest и повторить pipeline на готовом snapshot. Если нужен повторный экспорт из source.sqlite, использовать тот же extraction/config исключений и новый --out; старые данные не перезаписывать, заранее учесть место. Для английского manifest pipeline выбирает stem-en-v1. Точное состояние: docs/specs/biomed-state.md и runs.md. Наличие команды не означает выполненный полный прогон.
