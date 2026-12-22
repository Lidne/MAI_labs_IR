# Q1/Q2/W1 — поиск и веб

Текущие проверки C++ запускаются командой `make test-cpp`, вместе с веб-интерфейсом и метриками — `make test-core`. Ниже сохранены команды и замеры прежних запусков на Python.

Владелец: root. Исходники src/lab08_search/. API index/text из interfaces.md используется напрямую; второй нормализации/поиска на Python нет.

Реализация: лексер до 4096 элементов, tokenize текстовых участков, однократная нормализация; рекурсивный спуск OR→AND→unary с глубиной128; линейные слияния отсортированных массивов; NOT от плотного диапазона1..N. Учитывается нулевой токеновый документ. CLI читает строки с ограничением8192, не обрывает последующие запросы после ошибки, выводит протокол и все ID; поддерживает offset/limit. Загрузка и вычисление измеряются раздельно в stderr монотонными часами.

Веб: http.server на127.0.0.1, subprocess без shell,50 результатов на страницу, строгий page, однострочный q, HTML escaping, разрешены только ссылки HTTP/HTTPS. Веб работает на реальных индексах пилота.

Проверки 2026-12-10: ` .venv/bin/python tests/test_search.py -v` —4 группы PASS. Включены12 golden запросов, ошибки/лимиты/CRLF/EOF,100 случайных выражений с независимым Python oracle, одинаковая нормализация stem, HTTP50/50/1 и равенство ID с CLI, HTML escaping и ошибочные параметры. Итоговый журнал будет artifacts/tests/release.log после общего запуска.

Первый реальный E2E: `make pipeline SNAPSHOT=data/snapshots/pilot-first PIPELINE_OUT=artifacts/pipeline-real-e2e` PASS для9 документов; `make pipeline SNAPSHOT=data/snapshots/pilot-legacy` PASS для2 длинных статей двух источников. Оба manifest явно full_corpus=false.

Последовательные реальные замеры трёх повторов: `make benchmark SNAPSHOT=data/snapshots/pilot-first` и `make benchmark SNAPSHOT=data/snapshots/pilot-legacy` PASS; результаты artifacts/benchmark/<digest>/results.json. Это малые снимки, не скорость полного корпуса и не P@5.

Ограничения: полная приёмка ЛР08 ожидает корпус 30–50 тыс., ручную релевантность и полные замеры. Обе страницы открыты и проверены в Chrome. Скриншоты успешно получены через существующий браузер после bringToFront: artifacts/screenshots/home.png и results-current.png. Выдача относится к снимку 19 статей, запрос «космос», total=12. Прежние ошибки сохранения и запрещённый резервный запуск не обходились; сработал предусмотренный браузерный инструмент.
