"""Дополнить англоязычный снимок подборками абзацев из принятых статей."""
import argparse
from collections import Counter, defaultdict
from html import escape
import hashlib
import json
import random
import re
import sqlite3
import sys

from pymongo.errors import PyMongoError

from biomed_extract import WORD_PATTERN
from export import export
from extract import EXTRACTION_VERSION, LEGACY_EXTRACTION_VERSION, SYNTHETIC_SOURCE


MIN_WORDS = 2000
MAX_PARAGRAPHS_PER_ARTICLE = 3
RELATED_ARTICLES = 40
GENERATOR_VERSION = "paragraphs-v1"
INVALID_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


def paragraph_bank(snapshot):
    paragraphs = []
    seen = set()
    articles = []
    by_term = defaultdict(list)
    for url, extracted in snapshot.execute("SELECT url, extracted FROM accepted ORDER BY url"):
        article = json.loads(extracted)
        ids = []
        for line in article["body"].splitlines():
            line = INVALID_XML.sub("", line)
            words = len(WORD_PATTERN.findall(line))
            key = line.casefold()
            if not 35 <= words <= 350 or key in seen:
                continue
            seen.add(key)
            ids.append(len(paragraphs))
            paragraphs.append((line, words, len(articles)))
        if not ids:
            continue
        terms = sorted({word.lower() for word in WORD_PATTERN.findall(article["title"]) if len(word) >= 5})
        for term in terms:
            by_term[term].append(len(articles))
        articles.append((url, INVALID_XML.sub("", article["title"]), terms, ids))
    return paragraphs, articles, by_term


def related_paragraphs(anchor, articles, by_term, rng):
    scores = defaultdict(float)
    for term in articles[anchor][2]:
        matches = by_term[term]
        for article in matches:
            scores[article] += 1 / len(matches)
    scores.pop(anchor, None)
    ranked = sorted(scores, key=lambda article: (-scores[article], article))
    related = ranked[:RELATED_ARTICLES]
    if len(related) < RELATED_ARTICLES:
        other = [article for article in range(len(articles)) if article != anchor and article not in scores]
        related.extend(rng.sample(other, min(len(other), RELATED_ARTICLES - len(related))))
    return [p for article in [anchor, *related] for p in articles[article][3]]


def choose_paragraphs(pool, paragraphs, usage, reuse_limit, target_words, rng):
    selected = {}
    by_article = Counter()
    total = 0
    for _ in range(min(800, len(pool) * 3)):
        paragraph = rng.choice(pool)
        _, words, article = paragraphs[paragraph]
        if (paragraph in selected or len(usage[paragraph]) >= reuse_limit or
                by_article[article] >= MAX_PARAGRAPHS_PER_ARTICLE):
            continue
        selected[paragraph] = words
        by_article[article] += 1
        total += words
        if total >= target_words:
            break
    return selected, total


def too_similar(selected, total, usage, lengths):
    overlap = defaultdict(int)
    for paragraph, words in selected.items():
        for previous in usage[paragraph]:
            overlap[previous] += words
            if 2 * overlap[previous] >= min(total, lengths[previous]):
                return True
    return False


def supplement_rows(snapshot, source_counts, *, target, additional, seed):
    if not source_counts or not set(source_counts) <= {"mdpi", "frontiers"}:
        raise ValueError("На входе нужны оригинальные документы MDPI или Frontiers")
    original_count = sum(source_counts.values())
    count = additional if additional is not None else target - original_count
    if count <= 0:
        raise ValueError(f"Целевой объём должен превышать число принятых статей ({original_count})")
    paragraphs, articles, by_term = paragraph_bank(snapshot)
    if len(articles) < 4:
        raise ValueError("Для смешивания нужно минимум четыре статьи с подходящими абзацами")
    print(f"Принято оригиналов: {original_count}; абзацев: {len(paragraphs)}; дополнение: {count}", file=sys.stderr)

    rng = random.Random(seed)
    pools = [related_paragraphs(i, articles, by_term, rng) for i in range(len(articles))]
    usage = [[] for _ in paragraphs]
    lengths = []
    bank_words = sum(words for _, words, _ in paragraphs)
    reuse_limit = max(12, (4 * count * 3200 + bank_words - 1) // bank_words)
    for index in range(count):
        for _ in range(80):
            anchor = rng.randrange(len(articles))
            target_words = int(rng.triangular(MIN_WORDS, 4400, 2500))
            selected, total = choose_paragraphs(pools[anchor], paragraphs, usage, reuse_limit, target_words, rng)
            if total >= target_words and not too_similar(selected, total, usage, lengths):
                break
        else:
            raise ValueError(f"Пул абзацев исчерпан после {index} документов. Уменьшите объём или добавьте исходные статьи")
        title = "Synthetic reading: " + articles[anchor][1]
        body = "\n".join(f'<p data-origin="{escape(articles[paragraphs[p][2]][0])}">{escape(paragraphs[p][0])}</p>'
                         for p in selected)
        raw_html = (f'<article lang="en" data-generator="{GENERATOR_VERSION}" data-seed="{seed}">\n'
                    f'<h1>{escape(title)}</h1>\n{body}\n</article>')
        row = {"url": f"https://synthetic.invalid/biomed/{index + 1:06d}", "raw_html": raw_html,
               "source": SYNTHETIC_SOURCE, "crawled_at": 0, "checked_at": 0,
               "content_sha256": hashlib.sha256(raw_html.encode("utf-8")).hexdigest(), "raw_bytes_size": 0}
        snapshot.execute("""INSERT INTO documents
            (url, raw_html, source, crawled_at, checked_at, content_sha256, raw_bytes_size, http_status, encoding)
            VALUES (:url, :raw_html, :source, :crawled_at, :checked_at, :content_sha256, :raw_bytes_size, 0, 'utf-8')""", row)
        lengths.append(total)
        for paragraph in selected:
            usage[paragraph].append(index)
        yield row
        if (index + 1) % 5000 == 0:
            print(f"Сгенерировано {index + 1} из {count}", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--db", help="SQLite робота или source.sqlite готового снимка")
    source.add_argument("--mongo-config", help="YAML робота с MongoDB")
    volume = parser.add_mutually_exclusive_group()
    volume.add_argument("--target", type=int, default=30000, help="Итоговое число документов (по умолчанию 30000)")
    volume.add_argument("--add", type=int, help="Точное число новых документов")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", required=True, help="Новый каталог снимка")
    parser.add_argument("--exclusions", help="Правила исключений исходного снимка")
    parser.add_argument("--extraction-version", choices=(EXTRACTION_VERSION, LEGACY_EXTRACTION_VERSION),
                        default=EXTRACTION_VERSION, help="Версия извлечения оригинальных статей")
    args = parser.parse_args()
    if args.target < 1 or (args.add is not None and args.add < 1):
        parser.error("Количество документов должно быть положительным")

    def supplement(snapshot, source_counts):
        return supplement_rows(snapshot, source_counts, target=args.target, additional=args.add, seed=args.seed)

    try:
        print("Копирование исходных данных и отбор статей", file=sys.stderr)
        manifest = export(args.db, args.out, MIN_WORDS, exclusions=args.exclusions, extraction_version=args.extraction_version,
                          mongo_config=args.mongo_config, supplement=supplement)
        print(json.dumps(manifest, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, sqlite3.Error, PyMongoError) as error:
        print(f"Ошибка генерации: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
