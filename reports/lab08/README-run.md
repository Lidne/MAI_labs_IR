# Запуск ЛР08

Linux/WSL, C++17, Make, Python 3.12+ и общая .venv с requirements.txt. Из корня:

```sh
make all
make test
make pipeline SNAPSHOT=data/snapshots/biomed-full
printf 'cancer\nimmune && !therapy\n' | bin/ir_search --index artifacts/pipeline/SNAPSHOT_SHA/stem-en-v1
.venv/bin/python src/lab08_search/main.py --index artifacts/pipeline/SNAPSHOT_SHA/stem-en-v1 --port 8080
```

SNAPSHOT_SHA заменить на SHA-256 из manifest: pipeline печатает точную папку результата. Открыть http://127.0.0.1:8080/. Публичная публикация не выполняется. Для остановки сервера Ctrl+C. CLI читает один запрос на строку, выдаёт BEGIN/OK/DOC/END, поддерживает --offset K --limit L. Веб передаёт --limit 50, page начинается с нуля. Профиль задаётся самим индексом; пользователь запроса его не выбирает.

Актуальный источник — английские HTML MDPI + Frontiers. Нужен готовый проверенный индекс pipeline того же snapshot SHA; language=en выбирает stem-en-v1 и config/evaluation-queries-biomed.json. Для сравнения base/en и ручной P@5 использовать evaluate.py prepare/score из инструкции ЛР04; при незаполненных метках итоговая P@5 не объявляется.


HTML и решения остаются в MongoDB. Снимок biomed-full неизменяем. Для повторных запусков задайте новые PIPELINE_OUT и BENCHMARK_OUT. Журналы — artifacts/tests/ и artifacts/full/.
