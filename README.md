# Лабораторные по информационному поиску

ЛР01,02,03,04 (стемминг),05,07,08. Ядро C++17 без STL, собственные форматы и алгоритмы. Python используется для робота, извлечения, экспорта, веба, графиков и оформления результатов.

Реализация и приёмка учитываются отдельно. Полный корпус30–50тыс. пригодных длинных статей пока не получен; текущие снимки — пилот. Подробное состояние: [docs/specs/README.md](docs/specs/README.md), [реестр задач](docs/specs/tasks.md).

## Среда и сборка

Основная среда — Linux/WSL. Не использовать Windows Python внутри Linux окружения. Системные компоненты проекта автоматически не устанавливаются. Требуются существующие Python3.12+, g++ с C++17 и make. PDF создаются локально через ReportLab с кириллицей DejaVuSans из `/usr/share/fonts/truetype/dejavu/`.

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

```sh
.venv/bin/python src/lab02_crawler/main.py config/crawler.yaml
.venv/bin/python src/lab01_corpus/export.py --db data/crawl.sqlite --out data/snapshots/S1 --require-full
make pipeline SNAPSHOT=data/snapshots/S1
make benchmark SNAPSHOT=data/snapshots/S1
```

Перед большим обходом нужны проверки [источников](docs/space-corpus-sources.md), robots, представительного пилота, ёмкости и свободного диска. Уникальность выбранной темы пользователь подтвердил. Если источники не дают требуемого количества статей от2000 буквенных слов в теле, большой обход не считается разрешённым по контрольному этапу плана. Запущенный робот сохраняет SQLite-очередь; остановка SIGTERM/SIGINT и повтор той же команды продолжают состояние. Не запускать два экземпляра для одной БД. Состояние процессов и точные команды — [runs.md](docs/specs/runs.md).

Снимок содержит `corpus.bin`, `documents.jsonl`, `manifest.json` и согласованную сырую БД `source.sqlite`. Для восстановления без сети повторить экспорт сохранённой БД с тем же порогом. Готовый снимок не перезаписывается. Конвейер проверяет SHA-256 и создаёт новые результаты в `artifacts/pipeline/<digest>/`; повторные прогоны задаются `PIPELINE_OUT=artifacts/другое-имя`. Замеры аналогично используют `BENCHMARK_OUT`.

Политика ручных исключений сохраняется в снимке как `exclusions.json` с SHA-256. При восстановлении явно передать `--exclusions data/snapshots/S1/exclusions.json`, чтобы изменения текущего конфига не изменили старый корпус. Проверенный текущий снимок — `data/snapshots/pilot-stratified`: 19 статей, три источника; это пилот. Его данные не включаются повторно в каждый лабораторный ZIP.

## Малый локальный запуск

`make test` работает без интернета и без полного корпуса. Он создаёт независимые фикстуры, проверяет восстановление робота на локальном HTTP, UTF-8, индексы, множества, обновления и веб-пагинацию. Журнал: `artifacts/tests/release.log`. Санитайзеры собираются отдельно в `build/sanitize/`.

```sh
make fixtures
make pipeline SNAPSHOT=build/fixture
.venv/bin/python src/lab08_search/main.py --index artifacts/pipeline/ДАЙДЖЕСТ/stem-ru-v1 --port 8080
```

Вместо `ДАЙДЖЕСТ` взять `snapshot_sha256` из `build/fixture/manifest.json`. Открыть `http://127.0.0.1:8080`. Для CLI: `bin/ir_search --index .../stem-ru-v1`; один запрос на строку, EOF завершает ввод. Операторы: `!`, `&&`/пробел, `||`, скобки. Приоритет в указанном порядке; сортировка результата по doc_id. CLI по умолчанию выдаёт все документы, веб —50 на страницу.

## Отчёты и архивы

```sh
make reports
make package
make package SNAPSHOT=data/snapshots/S1
```

Отчёты лежат в `reports/labXX/`, архивы и manifest SHA-256 — в `artifacts/packages/`. Текущий комплект построен на пилоте MDPI + Frontiers из 201 статьи. Данные, проверка восстановления и дисковый расчёт описаны в [аудите пилота](docs/specs/biomed-state.md).

## Сбор 31 000 HTML-статей

Запускать из корня проекта в том же дистрибутиве Linux/WSL, в котором создана `.venv`. Текущая `.venv` создана в Ubuntu с Python 3.12. Если терминал открыт в Arch WSL, перейдите в Ubuntu явной командой `wsl.exe -d Ubuntu --cd /mnt/c/Users/george/Projects/MaiLabs/MAI_labs_IR`. Даже на общем диске символическая ссылка `.venv/bin/python` разрешается в системный Python текущего дистрибутива.

`make prepare-biomed` формирует SQLite-очередь без HTTP-запросов. Команда ниже также запускает сетевой сбор.

```bash
mkdir -p artifacts/corpus
set -o pipefail
make collect-biomed 2>&1 | tee -a artifacts/corpus/biomed-collection.log
```

Очередь формируется из сохранённых списков Sitemap в `artifacts/corpus/biomed-pilot/`. Если они отсутствуют, их можно подготовить командами из [инструкции ЛР02](reports/lab02/README-run.md). Сборщик возобновляется той же командой. Успешный итог `status: complete` означает ровно 31 000 уникальных пригодных статей, в том числе статьи обоих издателей. Досрочные остановки по диску, исчерпанию очереди или сигналу оставляют SQLite для продолжения.

После успешного сбора создайте снимок и результаты:

```sh
.venv/bin/python src/lab01_corpus/export.py --db data/raw/biomed.sqlite --exclusions data/raw/biomed.sqlite.export-exclusions.json --out data/snapshots/biomed-full --require-full --freeze-raw
make pipeline SNAPSHOT=data/snapshots/biomed-full
make reports SNAPSHOT=data/snapshots/biomed-full
make package SNAPSHOT=data/snapshots/biomed-full
```

`--freeze-raw` требует, чтобы SQLite и снимок находились на одном томе с поддержкой hardlink. Файл исключений рядом с SQLite сохраняет решения о дублях, принятые в ходе сбора. Для восстановления, которое распаковывает вторую сырую БД, учтите отдельный дисковый бюджет.

Опция `SNAPSHOT` у упаковки добавляет один общий архив данных с manifest, сырым SQLite и точной политикой исключений. Эти данные не копируются в семь кодовых ZIP. Готовый архив данных проверяется и переиспользуется без перезаписи; в имени и manifest различаются пилот и полный корпус. Для текущего проверенного пилота можно передать `SNAPSHOT=data/snapshots/pilot-stratified`.
