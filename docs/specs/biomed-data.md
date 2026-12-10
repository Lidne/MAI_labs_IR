# Биомедицинский HTML-корпус: данные и пилот

Владелец: data. Актуальный источник требований: ../biomed-html-corpus-sources.md и interfaces.md. Тема выбрана пользователем, уникальность уже подтверждена; повторного запроса нет. MDPI + Frontiers, исходный HTML, не XML/API-корпус. Старые космические данные не используются для наполнения.

## Доступ и реальные проверки

Постоянный прежний User-Agent `MAI-IR-StudentCrawler/1.0`, без браузера/JS/прокси/смены идентичности. Robots обоих источников получены HTTP200, Protego0.7.0; общей Crawl-delay нет, выбрана задержка2.5s между началами запросов к одному origin. Домены обрабатываются отдельными процессами с отдельными SQLite/очередями, поэтому лимиты независимы, активный запрос максимум один на origin.

`artifacts/corpus/biomed-pilot/` хранит отдельные robots events, discovery JSON, исходные HTML/XML-карты с SHA и кандидатов. XML используется только как Sitemap. Для содержимого скачиваются только MDPI `/1422-0067/...` и Frontiers `/journals/.../articles/10.3389/.../full` как text/html. PDF/XML статей, картинки, метрики и поисковые страницы не входят в очередь.

Реальные HTML-пробы: MDPI19/11/3292 —424735B, основной текст2043 слова по зафиксированному английскому regex; MDPI21/1/1 —143833B, citation metadata есть, но секций полного текста в этом фактически полученном HTML нет →parse_failed, не fallback. Frontiers fnins.2010.00058 —1036444B/6783 слова, fimmu.2018.00366 —1162510B/4465 слов. Числа отличаются от малой выборки в исходном документе из-за фактического HTML/точных границ текущего адаптера; результат не подгонялся.

MDPI индекс sitemap и все3 реально перечисленные карты повторно получены: **117239 уникальных HTML-кандидатов** (31215+49923+36101 после шаблона). Размеры карт8527544,8142999,5887840B. Первая карта реально превысила8MiB, после этого **только для чтения XML-карт** предел повышен до32MiB; cap HTML-статей остаётся8MiB. Полные сырые карты и namespace-подсчёт сохранены.

Frontiers discovery сначала дважды получил временный read timeout45s (без403); после паузы ограниченный повтор успешно прочитал robots, index и первую карту. Третья попытка не меняла User-Agent/маршрут/способ доступа. Итог двух карт будет зафиксирован после завершения; числа из исходного описания не объявляются нашим измерением.

Обнаружение Frontiers завершено: собственный повторный подсчёт **35644 уникальных HTML-кандидата** из первых двух карт (15965+19679), по50000 url/loc в каждой, размер7820175/7806029B. Это нижняя граница всего архива, остальные13 карт не читались. По каждому из10 DOI-семейств выбрано12 статей разных лет/номеров, всего120.

## Адаптеры и контроль отбора

`src/lab01_corpus/biomed_extract.py`, общий dispatch `extract.py`, версия **biomed-html-v5**. Старые адаптеры сохранены. Поля: title/body/text, normalized doi, journal, article_type, language=en, published_at_raw, word_count, body_sections/topic_evidence, text_sha256.

MDPI: только верхние `article section[id^=sec]` без повторного обхода вложенных секций. Frontiers: единственный `.ArticleContent`, последовательный обход прямых блоков с известной границей Statements/References/других служебных заголовков. Abstract не включается, сбор прекращается перед служебными разделами. Из копий узлов исключены figure/table/скрипты/стили и семейства html-fig/html-table/html-caption/ArticleFigure/ArticleTable. Неизвестная структура даёт parse_failed, не весь body/main.

Типы: полноценные research/review/methods/clinical/protocol; editorial/correction/retraction исключаются. DOI и журнал проверяются по выбранному scope; неанглийские метаданные исключаются. Для MDPI одного IJMS недостаточно: требуется минимум2 независимых биомедицинских терм-префикса в названии/ключевых словах/начале основного текста; список явный и сохраняется в коде, далее проверяется ручным пилотом. Это фильтр тематики, не замена C++ токенизатора.

Слова допуска: `\b[A-Za-z]+(?:[-'][A-Za-z]+)*\b` только в очищенном body, без заголовка. Подсчёт не заменяет продуктовый токенизатор. DOI/дубли/экспорт/manifest языка делает root.

Проверка `tests/test_biomed_data.py`:4 теста,0.133s,OK. Независимые expected проверяют вложенные секции без удвоения, Abstract/References/Funding/figures/tables без попадания в body, inline well-known, DOI, неизменный namespace url/loc без изображений, неизвестный HTML/типы и чисто физическую статью вне биомедтемы. Freeze-guard main/manage дополнительно проверен `tests/test_crawler.py`:10 тестов,37.220s,OK; даже пустой/битый frozen marker блокирует writer доconnect и не меняет БД, status разрешён.

## Управляемые процессы

Пилот MDPI:120 реальных URL из117239, равномерные позиции по(volume,issue,article), `mdpi-selection.json`. PID8114/SID8114, config `config/crawler-biomed-pilot-mdpi.yaml`, журнал `artifacts/corpus/biomed-pilot/mdpi.sqlite.log`, БД `mdpi.sqlite`, run metadata `mdpi.sqlite.run.json`. Максимум120 документов/370 запросов, HTML cap8MiB, два ограниченных HTTP-повтора. Это пилот, не массовый запуск.

Пилот Frontiers:120 реальных URL из35644, по12 на каждое DOI-семейство; config `config/crawler-biomed-pilot-frontiers.yaml`, БД/журнал `artifacts/corpus/biomed-pilot/frontiers.sqlite` и `.log`. PID/run ID берётся из `.run.json` и актуального manage status, не из предположений.

```sh
.venv/bin/python src/lab02_crawler/manage.py status config/crawler-biomed-pilot-mdpi.yaml
.venv/bin/python src/lab02_crawler/manage.py stop config/crawler-biomed-pilot-mdpi.yaml
# После running=false:
.venv/bin/python src/lab02_crawler/manage.py start config/crawler-biomed-pilot-mdpi.yaml
```

Перед возобновлением проверять status/lock и frozen marker. Замороженную БД никогда не запускать писателем. При403/challenge источник останавливается, идентичность не меняется.

## G1 и следующее действие

Рабочий биомедицинский сбор поддерживает MongoDB. Адаптер `biomed-html-v6` извлекает верхнеуровневые секции внутри `article #article-contents`, включая именные секции MDPI. Импорт SQLite пересчитывает результаты локально. Пилот ниже описывает исторические результаты v5. Команды переноса, продолжения и экспорта приведены в корневом [README.md](../../README.md).

**Аудит пилота G1 завершён.** Каждый робот сохранил 120 HTML-страниц. После общего экспорта осталось 106 статей MDPI и 95 Frontiers. Журнал ручной проверки 10 текстов от каждого издателя сверен с итоговым `documents.jsonl` по URL, DOI, источнику и длине. Итог, дисковый прогноз и границы проверки приведены в [biomed-state.md](biomed-state.md).
