# Реестр задач

## Актуальный этап после смены корпуса

Пользователь выбрал английский HTML-корпус MDPI + Frontiers и подтвердил уникальность. Таблица ниже фиксирует историю первого этапа; текущие задачи:

| ID | Владелец | Файлы / входы | Проверяемый выход | Статус |
|---|---|---|---|---|
| B1 | data | biomed HTML-адаптеры v5, discovery, config/crawler-biomed*, tests/test_biomed_data.py, biomed-data.md | собственные robots,117239+35644 кандидатов,120+120 пилот,10 ручных аудитов/источник | IN_PROGRESS: роботы работают; полный запуск ещё не разрешён G1 |
| B2 | index | stem_en.cpp, stem-en-v1.json, generator3, reader digest, test_stem_en.py, stem-en.md | собственный английский стеммер, старые digest сохранены,5 групп golden/index/search | LOCAL_PASS: make all и5 групп; общийASan root проверен |
| B3 | root | export.py/raw_freeze.py, manifests языка/DOI, pipeline/benchmark/evaluate/reports/package | base/en по одному снимку, DOI-дедуп, безопасный freeze без второй копии HTML | LOCAL_PASS:3 freezeCLI и1 Englishpipeline; все50 offlineгрупп PASS,27 группASan PASS |
| B4 | root + data | пилотные длины/размеры, конфиги full и неизменяемый raw | G1, место с запасом, управляемый полный сбор >=30k пригодных статей | WAITING_PILOT: уникальность подтверждена, XML не используется |
| B5 | root | полный биомедицинский снимок, заранее заданные evaluation-queries-biomed.json | полные индексы, реальные замеры, качество, новые7PDF/ZIP и общийархив | WAITING_B4 |

Единственный редактор: root. Все задачи используют контракты interfaces.md и исходные карточки лабораторных.

| ID | Цель / владелец | Зависимости и входы | Область записи | Выход / приёмка | Статус |
|---|---|---|---|---|---|
| P0 | Контракты, среда, фикстуры / root | исходные планы | общие заголовки, tests/fixtures, Makefile, docs/specs | согласованные API, шесть документов, сборочные команды | DONE: make all PASS, фикстура создана |
| C1/R0/C2 | Источники, пилот, робот, экспорт / data | P0, сеть | src/lab01_corpus, src/lab02_crawler, config/crawler*, config/sources*, tests/test_crawler.py, docs/specs/data.md | robots, пилот с длинами, SQLite restart/recheck, экспорт по контракту | LOCAL_PASS: 360 URL → 19 пригодных статей, робот/экспорт проверены; G1 по ёмкости не пройден |
| T1/T2 | Токенизация и стемминг / text | P0 | src/lab03_tokenization кроме text.h, src/lab04_stemming, config/*-v1.json, tools/generate_profiles.py, tests/test_text.py, docs/specs/text.md | CLI, собственный UTF-8, golden, общая нормализация | LOCAL_PASS:7 групп release+ASan/UBSan; полная ЛР ожидаетC3 |
| D1/I1/Z1 | Структуры, индекс, частоты / index | P0, API текста | src/common кроме core.h, src/lab07_index кроме index.h, src/lab05_zipf, tests/test_index.py, docs/specs/index.md | блочная сортировка/слияние, reader/writer/inspect, частоты | LOCAL_PASS: 5 групп release+ASan/UBSan, оба индекса пилота verify PASS; полная ЛР ожидает C3 |
| Q1/Q2/W1 | Поиск и веб / root | P0, API index/text | src/lab08_search, tests/test_search.py | булевы множества, протокол, страницы 50/50/1 | LOCAL_PASS:4 группы,100 случайных выражений,HTTP50/50/1; см.search.md |
| C3 | Полный корпус / data + root | C1/R0/C2, пригодность источников | data, artifacts/corpus | 30–50 тыс. длинных уникальных статей, минимум два источника, manifest | WAITING_G1: по поручению продолжать проверяются Хабр и «Элементы»; ёмкость пока не подтверждена |
| C4 | Проверка дополнительных источников / data | предложение source-expansion-proposal.md, сообщение «продолжи выполнение» | отдельные expanded-конфиги/адаптеры, artifacts/corpus/expanded-pilot, docs/specs/expanded-evidence.md | robots, границы каталогов, небольшой реальный пилот, решение о пригодности | IN_PROGRESS: Habr delay10s; Elementy delay60s и запрет пагинации астрономических новостей |
| V1 | Интеграция, замеры, отчёты, архивы / root | все реализации; C3 для финальной приёмки | Makefile, src/common/*py, reports, artifacts, docs/specs | реальные журналы, семь PDF/исходников, чистая распаковка | LOCAL_PASS: пилотный pipeline/benchmark, PDF/ZIP, чистая сборка; полная приёмка ожидает C3 |
| E1 | Оценка стемминга / index + root + text | config/evaluation-queries.json, два индекса одного снимка | src/lab04_stemming/evaluate.py, tests/test_quality.py, docs/specs/quality*.md | prepare слепого пула, строгая разметка, P@5 /5 | LOCAL_PASS: 6 синтетических групп; AI-пилот 47 пар обоснован, base0.2667/stem0.3500; человеческая оценка полного корпуса ожидает C3 |

Результаты проверок и передача: каждый владелец пишет в свой docs/specs/{data,text,index}.md, координатор переносит подтверждённые результаты сюда. DONE только после критериев приёмки; локальная готовность кода не означает приёмку полной лабораторной.
