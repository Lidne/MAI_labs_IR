# Запуски

## Актуальное состояние

Текущий полный локальный `make test` после Protego, исправлений manager и новых адаптеров PASS: 34 группы (7 текст, 5 индекс/частоты, 4 поиск/веб, 6 качество, 8 робот, 3 дополнительные адаптеры, 1 сквозная). Журналы artifacts/tests/release.log и make-test-current.log. ASan/UBSan ядра — 22 группы PASS; после него C++ код не менялся.

Агентская пилотная оценка завершена: 47 меток, средняя P@5 base=0.2666666667, stem=0.3500000000. В scores-agent-pilot.json сохранено assessor=AI/агент; human_reviewed=false в метках. Независимая техническая сверка всех 432 ссылок на абзацы и их SHA-256 пройдена (evidence-verification.json), смысловые суждения не выдаются за человеческие. Слепой pool и исходный labels.json с null не менялись.

Браузерный артефакт исправлен: после `select_page(bringToFront=true)` безопасный `take_screenshot` без filePath вернул изображения. Они сохранены в artifacts/screenshots/home.png и results-current.png, просмотрены, относятся к форме и выдаче «космос» по 19 статьям (12 результатов). Скриншоты теперь готовы; ниже сохранена история прежних ошибок. Резервный отдельный процесс Chrome не запускался.

Исходный стратифицированный пилот завершён: PID 2794 больше не работает, 360 документов в БД, вся очередь done. Новый обход поверх этой БД не запущен. Идёт отдельная проверка Хабра и «Элементов»; её процессы и ограничения агент данных записывает в data.md и отдельный каталог expanded-pilot.

Рабочий пилотный снимок: `data/snapshots/pilot-stratified`, 19 принятых статей, SHA-256 `1494273aece48eba7c9adb04ae86c949f6a48ff429b2555bd6ae21265c44bab1`, extraction `space-html-v3`, full_corpus=false. Восстановление из сохранённых source.sqlite и exclusions.json без сети выполнено в build/restored-pilot; corpus.bin побайтно даёт тот же SHA-256.

`make pipeline SNAPSHOT=data/snapshots/pilot-stratified PIPELINE_OUT=artifacts/pipeline-verified` PASS. Совпадают document_count, text_bytes=966802, tokens=76109, сумма cf, число термов base-индекса и частотного словаря. Base V=18833, stem V=11963; оба бинарных индекса прошли verify.

`make benchmark SNAPSHOT=data/snapshots/pilot-stratified` PASS: три последовательных повтора на 1/9/19 документах, реальные байты, wall/RSS, отдельные load/compute CLI и HTTP end-to-end, scaling PNG/SVG. Результаты `artifacts/benchmark/<digest>/results.json`; кэш не контролировался, это пилотные измерения.

`evaluate.py prepare` по этому снимку и двум индексам PASS: `artifacts/quality/pilot-stratified`, 47 пар запрос/документ. Метки null: реальный P@5 не выдумывается. Для полной оценки нужен полный снимок и ручная разметка.

Общие make test и test-sanitize PASS с шестью quality-сценариями (29 групп всего / 22 группы ядра). После добавления --exclusions агент данных повторил 6 crawler-сценариев, PASS; итоговый чистый пакетный прогон фиксируется в `artifacts/tests/reproduction-final.log`. Все PDF/ZIP маркированы неполной приёмкой.

Ниже — история промежуточных запусков; она не заменяет это актуальное состояние.

Владелец: root. На старте активного робота и БД нет. Большой обход не запущен: ожидается проверка пилота.
Среда: wsl -d Ubuntu -- bash -lc; каталог /mnt/c/Users/george/Projects/MaiLabs/MAI_labs_IR.
Первичная проверка: доступны /usr/bin/g++, /usr/bin/make, /usr/bin/python3; RAM 15933 MiB, доступно около 15 GiB, диск около 77 GiB. pandoc/xelatex/pdftotext в PATH не обнаружены.
Перед любым возобновлением робота проверить процесс, lock и SQLite; второй экземпляр не запускать.

## Проверенные локальные прогоны

- make all PASS: шесть C++CLI, -O2 -Wall -Wextra -Werror.
- make test PASS:23сценарные группы на 2026-12-10 до добавления quality; итоговый журнал artifacts/tests/release.log.
- make test-sanitize PASS:16групп ядра ASan/UBSan, без ошибок. Журнал artifacts/tests/sanitize.log. Последующие quality-сценарии будут включены отдельным повтором после новых файлов.
- pipeline PASS: data/snapshots/pilot-legacy (2длинных документа двух источников, SHAfe51f901ffd780e4f6da3e3efa77f3abf41a7e69a7e422d883ff2a472b15b339); artifacts/pipeline/<digest>. Оба профиля и verify успешны. full_corpus=false.
- benchmark PASS: artifacts/benchmark/<digest> и artifacts/benchmark-final-pilot/<digest>. Второй включает реальныйHTTP и scaling.png/svg; три последовательных повтора на вложенных частях, full_corpus=false.
- make reports PASS:7PDF, кириллица/pypdf проверены. make package PASS:7ZIP, CRC+SHAсодержимого.
- Чистая распаковка artifacts/packages/lab08.zip в build/reproduction/project: make all test PASS,23группы; существующее общее Linuxокружение передано абсолютным PYTHON. Журнал в build/reproduction/project/artifacts/tests/release.log. Этот прогон предшествует добавлению quality/новых отчётов, потребуется итоговый пакетный повтор.

## Активный пилот

Управляемый detached-процесс2794, start_new_session=True. Конфиг artifacts/corpus/pilot-stratified/crawler-pilot.yaml, очередь/сыройHTML artifacts/corpus/pilot-stratified/crawl.sqlite.120URLкаждого источника, максимум450запросов, задержка2sна домен. Список360URLи метод выборки: selection.json рядом сБД.

Проверка: `.venv/bin/python src/lab02_crawler/manage.py status artifacts/corpus/pilot-stratified/crawler-pilot.yaml`.
Остановка: та же команда с stop; дождаться running=false. Возобновление: та же команда с start. Перед start обязателен status. Управляющий скрипт проверяет flock и соответствиеPIDконфигурации перед сигналом.
Последнее подтверждениеroot: процессжив,169сохранённых документов; позднее data сообщил215. Итоговые числа брать из текущего status/summary, а не этого промежуточного текста.

Первые pilot-first и pilot-legacy неизменяемы. pilot-first содержит обнаруженную служебную страницу«О проекте»InSpace и НЕявляется пригодным корпусом; адаптер исправлен в space-html-v2. Новые снимки создавать под новым именем. СтаруюБДи готовые снимки не удалять.

## Браузер

Демонстрационный веб: port8080, индекс artifacts/pipeline/fe51.../stem-ru-v1; запущенroot. Обе страницы открыты и проверены вChrome. PNGснимков нет: toolотклонил filePathкак вне егоworkspace roots, capture безпути завершилсятаймаутом. Резервный запуск отдельногоheadlessChrome автоматическаяпроверка отклонила с `blocked by policy`. Обход ограничений не выполнялся.
