# Запуск ЛР02

Linux/WSL, Python 3.12+, общая .venv. Из корня:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
make test
.venv/bin/python src/lab02_crawler/manage.py status config/crawler-biomed-pilot-mdpi.yaml
.venv/bin/python src/lab02_crawler/manage.py status config/crawler-biomed-pilot-frontiers.yaml
# Запуск выбранного пилота только если status подтверждает running=false:
.venv/bin/python src/lab02_crawler/manage.py start config/crawler-biomed-pilot-mdpi.yaml
# Прямой CLI с единственным аргументом — альтернатива manage, не второй процесс:
# .venv/bin/python src/lab02_crawler/main.py config/crawler-biomed-pilot-mdpi.yaml
```

Сбор с остановкой на 31 000 пригодных статьях запускает `make collect-biomed`. Для текущего рабочего сбора используется MongoDB. Порядок переноса прежней SQLite, продолжения и проверки прогресса описан в корневом README.md. Приведённые выше пилотные конфигурации воспроизводят прежние SQLite-сценарии.

Если списки URL отсутствуют, подготовить их чтением Sitemap:

```sh
.venv/bin/python src/lab01_corpus/biomed_discover.py --source mdpi --stage discover --max-sitemap-mib 32 --mongo-db ir_discover_mdpi --out artifacts/corpus/biomed-pilot
.venv/bin/python src/lab01_corpus/biomed_discover.py --source frontiers --stage discover --max-sitemap-mib 32 --mongo-db ir_discover_frontiers --out artifacts/corpus/biomed-pilot
```

Управляемая остановка: `.venv/bin/python src/lab02_crawler/manage.py stop config/crawler-biomed-pilot-mdpi.yaml`. Для продолжения проверить status и запустить start с тем же YAML; Frontiers управляется своим конфигом аналогично. Прямой foreground CLI останавливается Ctrl+C/SIGINT. Frontier и HTML сохраняются в SQLite; незавершённые задания восстанавливаются. PID/run ID/лог берутся из status и .run.json. При 403/challenge источник останавливается без смены идентичности или обхода ограничений.

После `export.py --freeze-raw` markers .frozen.json блокируют main/manage writer. Замороженную БД нельзя переобходить или исправлять, source.sqlite снимка связан с ней hardlink. Новые версии требуют отдельной рабочей БД и нового снимка. Lock/checkpoint/hardlink и отказ writer проверяются tests/test_export_freeze.py.

Make test выполняет offline HTTP-сценарии; make test-sanitize отдельно проверяет ядро. Общий SQLite/HTML передаётся один раз и не удаляется очисткой сборки. После полного сбора выполнить экспорт ЛР01 и использовать готовый SHA-проверенный снимок. report.md отражает фактическое состояние, а не просто запуск процесса.
