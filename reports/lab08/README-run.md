# Запуск ЛР08

Linux/WSL, C++17, Make, Python 3.12+ и общая .venv с requirements.txt. Из корня:

```sh
make all
make test
make pipeline SNAPSHOT=data/snapshots/S1
printf 'cancer\nimmune && !therapy\n' | bin/ir_search --index artifacts/pipeline/SNAPSHOT_SHA/stem-en-v1
.venv/bin/python src/lab08_search/main.py --index artifacts/pipeline/SNAPSHOT_SHA/stem-en-v1 --port 8080
```

SNAPSHOT_SHA заменить на SHA-256 из manifest: pipeline печатает точную папку результата. Открыть http://127.0.0.1:8080/. Публичная публикация не выполняется. Для остановки сервера Ctrl+C. CLI читает один запрос на строку, выдаёт BEGIN/OK/DOC/END, поддерживает --offset K --limit L. Веб передаёт --limit 50, page начинается с нуля. Профиль задаётся самим индексом; пользователь запроса его не выбирает.

Актуальный источник — английские HTML MDPI + Frontiers. Нужен готовый проверенный индекс pipeline того же snapshot SHA; language=en выбирает stem-en-v1 и config/evaluation-queries-biomed.json. Для сравнения base/en и ручной P@5 использовать evaluate.py prepare/score из инструкции ЛР04; при незаполненных метках итоговая P@5 не объявляется.

Без полного корпуса make test создаёт offline-индексы и проверяет синтаксис, HTML, профили и пагинацию. Английскую цепочку дополнительно покрывают tests/test_stem_en.py и tests/test_english_pipeline.py. Снимок и исходный SQLite/HTML передаются один раз. Для восстановления достаточно SHA-проверенного snapshot и pipeline без повторной сети; frozen source.sqlite и готовый снимок не менять. Make reports обновляет отчёт по выбранному снимку и журналам; отсутствие полного корпуса/замеров/ручной релевантности остаётся явным ограничением. Публичная публикация и отправка преподавателю требуют отдельного поручения.
