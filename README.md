# Лабораторные по информационному поиску

ЛР01,02,03,04 (стемминг),05,07,08. Ядро C++17 без STL, собственные форматы и алгоритмы. Python используется для робота, извлечения, экспорта, веба, графиков и оформления результатов.

Реализация и приёмка учитываются отдельно. Полный корпус30–50тыс. пригодных длинных статей пока не получен; текущие снимки — пилот. Подробное состояние: [docs/specs/README.md](docs/specs/README.md), [реестр задач](docs/specs/tasks.md).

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

```sh
.venv/bin/python src/lab02_crawler/main.py config/crawler.yaml
.venv/bin/python src/lab01_corpus/export.py --db data/crawl.sqlite --out data/snapshots/S1 --require-full
make pipeline SNAPSHOT=data/snapshots/S1
make benchmark SNAPSHOT=data/snapshots/S1
```

Перед большим обходом нужны проверки [источников](docs/space-corpus-sources.md), robots, представительного пилота, ёмкости и свободного диска. Уникальность выбранной темы пользователь подтвердил. Если источники не дают требуемого количества статей от2000 буквенных слов в теле, большой обход не считается разрешённым по контрольному этапу плана. Запущенный робот сохраняет SQLite-очередь; остановка SIGTERM/SIGINT и повтор той же команды продолжают состояние. Не запускать два экземпляра для одной БД. Состояние процессов и точные команды — [runs.md](docs/specs/runs.md).

Снимок содержит `corpus.bin`, `documents.jsonl`, `manifest.json` и согласованную сырую БД `source.sqlite`. Для восстановления без сети повторить экспорт сохранённой БД с тем же порогом. Готовый снимок не перезаписывается. Конвейер проверяет SHA-256 и создаёт новые результаты в `artifacts/pipeline/<digest>/`; повторные прогоны задаются `PIPELINE_OUT=artifacts/другое-имя`. Замеры аналогично используют `BENCHMARK_OUT`.

Политика ручных исключений сохраняется в снимке как `exclusions.json` с SHA-256. При восстановлении явно передать `--exclusions data/snapshots/S1/exclusions.json`, чтобы изменения текущего конфига не изменили старый корпус. Ранее проверенный пилотный снимок — `data/snapshots/pilot-stratified`: 19 статей, три источника; это пилот. Его данные не включаются повторно в каждый лабораторный ZIP.

## Малый локальный запуск

`make test-cpp` собирает и запускает 21 сценарий для ЛР03–05, 07 и 08. После подготовки фикстур можно повторить запуск из корня командой `bin/ir_tests`. Тесты вызывают CLI через POSIX, используют C++17 и системную утилиту `sha256sum` (Linux/WSL). Стандартные контейнеры используются только в тестах. Сторонний тестовый фреймворк не нужен.

`make test-core` дополнительно проверяет веб-интерфейс и расчёт метрик на Python. `make test-sanitize` выполняет этот набор с ASan и UBSan и пишет журнал в `artifacts/tests/sanitize.log`.

`make test` работает без интернета и без полного корпуса. Он создаёт независимые фикстуры, проверяет восстановление робота на локальном HTTP, UTF-8, индексы, множества, обновления и веб-пагинацию. Журнал: `artifacts/tests/release.log`. Санитайзеры собираются отдельно в `build/sanitize/`.

```sh
make fixtures
make pipeline SNAPSHOT=build/fixture
.venv/bin/python src/lab08_search/main.py --index artifacts/pipeline/ДАЙДЖЕСТ/stem-ru-v1 --port 8080
```

Вместо `ДАЙДЖЕСТ` взять `snapshot_sha256` из `build/fixture/manifest.json`. Открыть `http://127.0.0.1:8080`. Для CLI: `bin/ir_search --index .../stem-ru-v1`; один запрос на строку, EOF завершает ввод. Операторы: `!`, `&&`/пробел, `||`, скобки. Приоритет в указанном порядке; сортировка результата по doc_id. CLI по умолчанию выдаёт все документы, веб —50 на страницу.

## Отчёты и архивы

```sh
make reports SNAPSHOT=data/snapshots/biomed-tested
make package
make package SNAPSHOT=data/snapshots/S1
```

Единый отчёт по ЛР 01, 02, 03, 04, 05, 07 и 08 находится в `reports/Отчет по лабораторным курса инф. поиск.pdf`. Рядом лежит сводный Markdown. Разделы для пересборки и инструкции хранятся в `reports/labXX/`, архивы исходников — в `artifacts/packages/`. PDF передаётся один раз отдельно от архивов. В ЛР 01 и 02 приведены данные MongoDB по 31 000 принятых статей MDPI и Frontiers. Измерения ЛР 03–05, 07 и 08 относятся к пилоту из 201 статьи. Подробности и запрос для проверки приведены в [аудите корпуса](docs/specs/biomed-state.md).

## Локальная MongoDB и сбор 31 000 HTML-статей

Из корня проекта в PowerShell запустите MongoDB через Docker Desktop. Compose публикует порт только на `127.0.0.1` и хранит данные в именованном томе `mongo-data`. Одноузловый replica set нужен для транзакций между очередью, документами и решениями. `docker compose down` сохраняет том. Ключ `-v` удаляет том с данными.

```powershell
docker compose up -d --wait
```

Откройте Mongo Express на `http://127.0.0.1:8081/` и выберите базу `ir_biomed`. В `documents` лежат скачанные страницы, в `frontier` — очередь обхода, в `collection_decisions` — решения об отборе. Mongo Express подключается к сервису `mongo` по внутренней сети Compose. В локальной конфигурации MongoDB работает без учётных данных. Для подключения к базе с аутентификацией задайте переменную `MONGO_EXPRESS_MONGODB_URL` с URI и нужным `authSource` перед запуском Compose.

Следующие команды выполняются в Ubuntu WSL, где создана общая `.venv`. Из другой WSL-среды можно перейти командой `wsl.exe -d Ubuntu --cd /mnt/c/Users/george/Projects/MaiLabs/MAI_labs_IR`.

Перед окончательным переносом остановите сборщик SQLite через Ctrl+C в его терминале, чтобы перенести и последние записи. Импорт читает SQLite согласованно, сохраняет исходные HTML, очередь, ссылки после перенаправлений и журнал событий, заново рассчитывает отбор и пишет очищенный текст и метаданные в `collection_decisions.extracted`. Основной HTML лежит в `documents.raw_html`. Импорт принимает пустую целевую базу. После прерванного импорта можно указать другое пустое имя базы в копии YAML, сохранив предыдущие данные для диагностики.

```bash
.venv/bin/python -m pip install -r requirements-lock.txt
make migrate-biomed
make status-biomed
```

После `status: ready` продолжите сбор. `make prepare-biomed` отдельно готовит очередь в MongoDB без HTTP. Если очередь уже импортирована, для её продолжения достаточно вызвать сборщик напрямую.

```bash
mkdir -p artifacts/corpus
set -o pipefail
.venv/bin/python src/lab01_corpus/biomed_collect.py --config config/crawler-biomed-mongo.yaml 2>&1 | tee -a artifacts/corpus/biomed-collection.log
```

С чистой базой `make collect-biomed` формирует очередь из списков Sitemap и запускает сбор. Успешный итог `status: complete` означает ровно 31 000 уникальных пригодных статей от двух издателей. Для прогресса во втором терминале используйте `make status-biomed`. Перезапуск возобновляет очередь MongoDB. Для собственной локальной настройки адреса доступна переменная `MONGO_URI`; имя базы задаётся в `config/crawler-biomed-mongo.yaml`.

После успешного сбора создайте снимок и результаты:

```sh
.venv/bin/python src/lab01_corpus/export.py --mongo-config config/crawler-biomed-mongo.yaml --exclusions data/raw/ir_biomed.mongo.export-exclusions.json --out data/snapshots/biomed-full --require-full
make pipeline SNAPSHOT=data/snapshots/biomed-full
make reports SNAPSHOT=data/snapshots/biomed-full
make package SNAPSHOT=data/snapshots/biomed-full
```

Экспорт из MongoDB выполняется при остановленном писателе. В каталоге снимка появится переносимый `source.sqlite`, поэтому для последующей индексации и восстановления не нужен запущенный сервер. Файл исключений из результата сборщика сохраняет решения о дублях. Заложите место под копию сырых HTML в снимке и под архив. Для старых снимков с `extraction_version=biomed-html-v5` при повторном экспорте из SQLite укажите `--extraction-version biomed-html-v5`.

Опция `SNAPSHOT` у упаковки добавляет один общий архив данных с manifest, сырым SQLite и точной политикой исключений. Эти данные не копируются в семь кодовых ZIP. Готовый архив данных проверяется и переиспользуется без перезаписи; в имени и manifest различаются пилот и полный корпус. Для текущего проверенного пилота можно передать `SNAPSHOT=data/snapshots/pilot-stratified`.
