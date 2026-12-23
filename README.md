# Лабораторные по информационному поиску

ЛР01,02,03,04 (стемминг),05,07,08. Ядро C++17 без STL, собственные форматы и алгоритмы. Python используется для робота, извлечения, экспорта, веба, графиков и оформления результатов.

Готовый снимок `data/snapshots/biomed-full` содержит 31 000 статей MDPI и Frontiers. [Состояние корпуса](docs/specs/biomed-state.md), [эксперименты](docs/specs/biomed-full-results.md), [ручная оценка](docs/specs/quality-biomed-full.md).

## Среда и сборка

Основная среда — Linux/WSL. Не использовать Windows Python внутри Linux окружения. Системные компоненты проекта автоматически не устанавливаются. Требуются существующие Python3.12+, g++ с C++17 и make.

Команда `make reports` собирает все страницы через `pdflatex` по шаблону из `report_pattern/`. В Ubuntu нужны пакеты TeX Live `texlive-latex-recommended`, `texlive-latex-extra` и `texlive-lang-cyrillic`. Текст редактируется в `reports/labXX/report.md`, рисунки хранятся в `reports/figures/`. Параметр `SNAPSHOT` выбирает данные для технических сводок в `artifacts/reports/`. При смене снимка обновите результаты и рисунки в исходниках отчёта.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-lock.txt
make all
make test
make test-sanitize
```

`requirements.txt` фиксирует прямые зависимости; `requirements-lock.txt` — фактически проверенный набор с транзитивными пакетами. Окружение `.venv/`, данные, бинарные файлы и артефакты не входят в Git. Команды из Windows выполняются внутри Ubuntu WSL из каталога проекта, например `wsl -d Ubuntu -- bash -lc 'make test'`.

Для правил robots используется Protego: у стандартного urllib.robotparser в базовом Python 3.12 недостаточна поддержка применяемых сайтами `*`, `$` и приоритета наиболее длинного Allow/Disallow. Эта зависимость относится только к HTTP-обвязке; собственное C++ ядро не меняется.

## Корпус и воспроизведение

Сырые страницы, очередь и решения хранятся в MongoDB ir_biomed. Готовый снимок не перезаписывается. Для повторного запуска используйте новые каталоги результатов.

```sh
make pipeline SNAPSHOT=data/snapshots/biomed-full PIPELINE_OUT=artifacts/pipeline-repeat
make benchmark SNAPSHOT=data/snapshots/biomed-full BENCHMARK_OUT=artifacts/benchmark-repeat
```

## Малый локальный запуск

Тесты лежат в `tests/lab01/`, `tests/lab02/`, `tests/lab03/`, `tests/lab04/`, `tests/lab05/`, `tests/lab07/` и `tests/lab08/`. Общий тестовый корпус, генератор фикстур и C++-обвязка находятся в `tests/common/`. Отдельный Python-модуль можно запустить из корня, например `.venv/bin/python -m tests.lab04.test_quality -v`.

`make test-cpp` готовит фикстуры, собирает и запускает `bin/ir_tests` с модулями ЛР03–05, 07 и 08 без сборки и запуска CLI. Повторный запуск из корня — `bin/ir_tests`. Тесты токенизатора и нормализации работают в памяти. Для частот, индекса и поиска используются временные файлы. Стандартные контейнеры используются только в тестах C++17.

`make test-core` дополнительно проверяет CLI, веб-интерфейс и расчёт метрик на Python. `make test-sanitize` выполняет этот набор с ASan и UBSan и пишет журнал в `artifacts/tests/sanitize.log`.

`make test` работает без интернета и без полного корпуса. Он создаёт независимые фикстуры, проверяет восстановление робота на локальном HTTP, UTF-8, индексы, множества, обновления и веб-пагинацию. Журнал: `artifacts/tests/release.log`. Санитайзеры собираются отдельно в `build/sanitize/`.

```sh
make fixtures
make pipeline SNAPSHOT=build/fixture
.venv/bin/python src/lab08_search/main.py --index artifacts/pipeline/ДАЙДЖЕСТ/stem-ru-v1 --port 8080
```

Вместо `ДАЙДЖЕСТ` взять `snapshot_sha256` из `build/fixture/manifest.json`. Открыть `http://127.0.0.1:8080`. Для CLI: `bin/ir_search --index .../stem-ru-v1`; один запрос на строку, EOF завершает ввод. Операторы: `!`, `&&`/пробел, `||`, скобки. Приоритет в указанном порядке; сортировка результата по doc_id. CLI по умолчанию выдаёт все документы, веб —50 на страницу.

## Отчёты и архивы

```sh
make reports SNAPSHOT=data/snapshots/biomed-full
make package
make package SNAPSHOT=data/snapshots/S1
```

Единый отчёт по ЛР 01, 02, 03, 04, 05, 07 и 08 находится в `reports/Отчет по лабораторным курса инф. поиск.pdf`. Рядом лежит сводный Markdown. Разделы для пересборки и инструкции хранятся в `reports/labXX/`, архивы исходников — в `artifacts/packages/`. PDF передаётся один раз отдельно от архивов. В ЛР 01 и 02 приведены данные MongoDB по 31 000 принятых статей MDPI и Frontiers. В остальных работах используется тот же корпус. Подробности и запрос для проверки приведены в [аудите корпуса](docs/specs/biomed-state.md).

## Локальная MongoDB и сбор 31 000 HTML-статей

Из корня проекта в PowerShell запустите MongoDB через Docker Desktop. Compose публикует порт только на `127.0.0.1` и хранит данные в именованном томе `mongo-data`. Одноузловый replica set нужен для транзакций между очередью, документами и решениями. `docker compose down` сохраняет том. Ключ `-v` удаляет том с данными.

```powershell
docker compose up -d --wait
```

Откройте Mongo Express на `http://127.0.0.1:8081/` и выберите базу `ir_biomed`. В `documents` лежат скачанные страницы, в `frontier` — очередь обхода, в `collection_decisions` — решения об отборе. Mongo Express подключается к сервису `mongo` по внутренней сети Compose. В локальной конфигурации MongoDB работает без учётных данных. Для подключения к базе с аутентификацией задайте переменную `MONGO_EXPRESS_MONGODB_URL` с URI и нужным `authSource` перед запуском Compose.

Следующие команды выполняются в Ubuntu WSL, где создана общая `.venv`. Из другой WSL-среды можно перейти командой `wsl.exe -d Ubuntu --cd /mnt/c/Users/george/Projects/MaiLabs/MAI_labs_IR`.

Для собранной базы достаточно проверить состояние командой `make status-biomed`. Повторная загрузка не нужна.

### Только для нового сбора

С чистой базой `make collect-biomed` формирует очередь из списков Sitemap и запускает сбор. Успешный итог `status: complete` означает ровно 31 000 уникальных пригодных статей от двух издателей. Для прогресса во втором терминале используйте `make status-biomed`. Перезапуск возобновляет очередь MongoDB. Для собственной локальной настройки адреса доступна переменная `MONGO_URI`; имя базы задаётся в `config/crawler-biomed-mongo.yaml`.

### Экспорт в новый каталог и расчёты

Если biomed-full уже существует, используйте готовый снимок. Для нового экспорта нужен свободный путь.

```sh
.venv/bin/python src/lab01_corpus/export.py --mongo-config config/crawler-biomed-mongo.yaml --decisions --exclusions data/raw/ir_biomed.mongo.export-exclusions.json --out data/snapshots/biomed-full --require-full
make pipeline SNAPSHOT=data/snapshots/biomed-full
make reports SNAPSHOT=data/snapshots/biomed-full
make package SNAPSHOT=data/snapshots/biomed-full
```

Экспорт при остановленном писателе читает согласованное состояние MongoDB. Снимок содержит корпус, метаданные документов, журнал отклонений, исключения и manifest с SHA-256. HTML остаётся в MongoDB. Архив данных не заменяет резервную копию БД.
