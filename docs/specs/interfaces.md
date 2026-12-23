# Интерфейсы P0

## Текущий переход к английскому HTML-корпусу

Пользователь выбрал docs/biomed-html-corpus-sources.md: MDPI + Frontiers, >=2000 слов в основном тексте, 30–50 тысяч документов. Сохраняется исходный HTML и существующая SQLite-схема; XML-корпус не используется. Бинарные форматы corpus/index v1 не меняются.

Нужен дополнительный профиль `stem-en-v1` (enum STEM_EN=2, PROFILE_COUNT=3). Собственный английский стеммер применяется только к чистым ASCII-буквенным токенам. Старые base-v1/stem-ru-v1 и их точные байты/digest сохраняются. Reader индекса определяет три поддержанных профиля по digest. Новые снимки указывают `language: en` и `stem_profile: stem-en-v1`; обвязки выбирают профиль снимка, старые снимки без этих полей продолжают использовать stem-ru-v1.

Владение на этом этапе: data — новые HTML-адаптеры/обнаружение/пилот, index — английский стеммер/профили/reader digest и тесты текста, root — общие заголовки, Makefile, pipeline/benchmark/quality/reports, экспорт и контроль диска. Изменения экспортера/data-контрактов согласуются через root, чтобы не было одновременной записи.

Владелец: root. Версия контрактов 1 из ../information-retrieval-plan/01-data-and-api-contracts.md принята без изменения бинарных форматов и CLI.
Применять актуальные пути из ../project-guidelines.md.

Общие объявления: src/common/core.h (namespace ir); реализация принадлежит агенту index.
Текст: src/lab03_tokenization/text.h; реализация принадлежит text. Digest генерируется из config/base-v1.json и config/stem-ru-v1.json. Текстовый агент владеет профилями и генератором.
Индекс: src/lab07_index/index.h; реализация index. IndexReader::state непрозрачен; document_count и profile доступны поиску. Результаты lookup заменяют out, вызывающий освобождает DocIdArray.
Все структуры инициализируются нулями. corpus_next вызывается ровно count раз; corpus_close освобождает FILE. Document переиспользуется, release освобождает буферы. Ошибки передаются Error, коды 2/3 согласно контракту.
Публичные заголовки меняет только координатор после согласования. Общие функции не дублировать.

Фикстура `tests/common/fixtures/documents.json` содержит шесть документов из раздела 2 плана проверки. Генератор `tests/common/make_fixtures.py` создаёт бинарный корпус и manifest. Ожидаемые результаты запросов заданы вручную в `tests/lab08/expected/queries.json`.
