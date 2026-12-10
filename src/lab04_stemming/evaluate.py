"""Ручная оценка P@5 одного снимка; поиск выполняется только C++ CLI."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
PROFILES = ("base-v1", "stem-ru-v1")


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def natural(value, name, minimum=0):
    if type(value) is not int or value < minimum:
        raise ValueError(f"{name}: требуется целое число >= {minimum}")
    return value


def unescape(value):
    result = []
    position = 0
    replacements = {"t": "\t", "n": "\n", "r": "\r", "\\": "\\"}
    while position < len(value):
        character = value[position]
        if character == "\\":
            position += 1
            if position == len(value) or value[position] not in replacements:
                raise ValueError("Неизвестное экранирование в протоколе")
            character = replacements[value[position]]
        result.append(character)
        position += 1
    return "".join(result)


def protocol_number(value):
    if not value or not value.isascii() or not value.isdecimal():
        raise ValueError("Неверное целое число в протоколе")
    return int(value)


def parse_response(text, document_count):
    if "\r" in text or "\0" in text:
        raise ValueError("Неэкранированный CR или NUL в протоколе")
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    if len(lines) < 3 or lines[0] != "BEGIN\t1" or lines[-1] != "END":
        raise ValueError("Ожидался ровно один полный блок ответа C++")
    status = lines[1].split("\t")
    if len(status) != 2 or status[0] != "OK":
        raise ValueError("C++ не вернул успешный статус запроса")
    total = protocol_number(status[1])
    if total > document_count:
        raise ValueError("total превышает число документов снимка")
    documents = []
    previous = 0
    for line in lines[2:-1]:
        fields = line.split("\t")
        if len(fields) != 4 or fields[0] != "DOC":
            raise ValueError("Неверная запись DOC")
        number = protocol_number(fields[1])
        if not previous < number <= document_count:
            raise ValueError("ID вне снимка, повторены или не отсортированы")
        title, url = unescape(fields[2]), unescape(fields[3])
        address = urlsplit(url)
        if (address.scheme not in ("http", "https") or not address.netloc or "\0" in title + url
                or any(ord(character) < 32 for character in url)):
            raise ValueError("Некорректные метаданные документа")
        documents.append({"doc_id": number, "title": title, "url": url})
        previous = number
    if len(documents) != min(5, total):
        raise ValueError("Число DOC не равно min(5, total)")
    return total, documents


def checked_snapshot(directory):
    directory = Path(directory)
    manifest = read_json(directory / "manifest.json")
    count = natural(manifest["document_count"], "document_count", 1)
    sha = digest(directory / "corpus.bin")
    if sha != manifest["snapshot_sha256"]:
        raise ValueError("SHA-256 корпуса не совпадает с manifest")
    with (directory / "corpus.bin").open("rb") as stream:
        header = stream.read(32)
    if len(header) != 32 or struct.unpack("<8sIIQQ", header) != (b"IRCORP01", 1, 32, count, 0):
        raise ValueError("Некорректный заголовок корпуса")
    return sha, count, manifest.get("full_corpus", False) is True


def checked_index(directory, snapshot_sha, count, profile, inspect):
    directory = Path(directory)
    profile_sha = digest(ROOT / "config" / (profile + ".json"))
    hashes = {}
    for kind, name, magic in ((1, "dict.bin", b"IRDICT01"), (2, "postings.bin", b"IRPOST01"),
                              (3, "docs.bin", b"IRDOCS01")):
        path = directory / name
        with path.open("rb") as stream:
            data = stream.read(96)
        if len(data) != 96:
            raise ValueError("Усечённый индекс")
        actual_magic, version, header, actual_kind, flags = struct.unpack_from("<8sIIII", data)
        if (actual_magic, version, actual_kind, flags) != (magic, 1, kind, 0) or header < 96:
            raise ValueError("Неверный заголовок индекса")
        if data[24:56].hex() != snapshot_sha or data[56:88].hex() != profile_sha:
            raise ValueError("Индекс относится к другому снимку или профилю")
        if kind == 3 and struct.unpack_from("<Q", data, 88)[0] != count:
            raise ValueError("Число документов индекса не совпадает со снимком")
        hashes[name] = digest(path)
    result = subprocess.run([str(inspect), "--index", str(directory), "--verify"], capture_output=True,
                            text=True, encoding="utf-8", timeout=120)
    if result.returncode:
        raise ValueError("Индекс не прошёл C++ ir_inspect --verify: " + result.stderr[-500:])
    return {"profile_sha256": profile_sha, "files_sha256": hashes}


def checked_queries(path):
    queries = read_json(path)
    if not isinstance(queries, list) or not queries:
        raise ValueError("Нужен непустой заранее зафиксированный список запросов")
    result = []
    seen = set()
    for position, row in enumerate(queries, 1):
        query, need = row["query"], row["need"]
        if not isinstance(query, str) or not query or any(c in query for c in "\r\n\0") or len(query.encode()) > 8192:
            raise ValueError("Недопустимый однострочный запрос")
        if query in seen or not isinstance(need, str) or not need.strip():
            raise ValueError("Повторён запрос или отсутствует описание потребности")
        seen.add(query)
        result.append({"query_id": f"Q{position:02}", "query": query, "need": need})
    return result


def prepare(args):
    output = Path(args.out)
    if output.exists():
        raise ValueError("Каталог результата уже существует; выберите новый --out")
    snapshot_sha, count, full = checked_snapshot(args.snapshot)
    source_manifest = read_json(Path(args.snapshot) / "manifest.json")
    selected_profile = getattr(args, "stem_profile", None) or source_manifest.get("stem_profile", "stem-en-v1" if source_manifest.get("language") == "en" else "stem-ru-v1")
    if selected_profile not in ("stem-ru-v1", "stem-en-v1"):
        raise ValueError("Неподдержанный профиль стемминга")
    profiles = ("base-v1", selected_profile)
    queries_path = args.queries or ROOT / "config" / ("evaluation-queries-biomed.json" if source_manifest.get("language") == "en" else "evaluation-queries.json")
    queries = checked_queries(queries_path)
    audit = {"schema": 1, "created_utc": datetime.now(timezone.utc).isoformat(),
             "snapshot_sha256": snapshot_sha, "document_count": count, "full_corpus": full,
             "profiles": profiles, "queries_sha256": digest(queries_path), "queries": queries, "indexes": {}, "runs": {}}
    pool = {}
    for profile, directory in zip(profiles, (args.base, args.stem)):
        audit["indexes"][profile] = checked_index(directory, snapshot_sha, count, profile, args.inspect)
        audit["runs"][profile] = {}
        for query in queries:
            response = subprocess.run([str(args.search), "--index", str(directory), "--limit", "5"],
                                      input=query["query"] + "\n", text=True, encoding="utf-8",
                                      capture_output=True, timeout=60)
            if response.returncode:
                raise ValueError("Ошибка C++ ir_search: " + response.stderr[-500:])
            _, documents = parse_response(response.stdout, count)
            query_id = query["query_id"]
            audit["runs"][profile][query_id] = response.stdout
            for document in documents:
                key = (query_id, document["doc_id"])
                record = {"query_id": query_id, **document}
                if key in pool and pool[key] != record:
                    raise ValueError("Метаданные одного doc_id различаются между индексами")
                pool[key] = record
    output.mkdir(parents=True)
    pool_value = {"schema": 1, "snapshot_sha256": snapshot_sha, "full_corpus": full,
                  "queries": queries, "documents": [pool[key] for key in sorted(pool)]}
    write_json(output / "pool.json", pool_value)
    pool_sha = digest(output / "pool.json")
    audit["pool_sha256"] = pool_sha
    write_json(output / "evaluation.json", audit)
    write_json(output / "labels.json", {"pool_sha256": pool_sha, "labels": [
        {"query_id": query_id, "doc_id": number, "relevant": None, "rationale": ""}
        for query_id, number in sorted(pool)]})
    print(f"Подготовлено {len(pool)} пар запрос/документ. Размечайте pool.json и labels.json; evaluation.json содержит варианты для аудита.")


def score(args):
    directory = Path(args.prepared)
    if Path(args.out).exists():
        raise ValueError("Файл результата уже существует; выберите новый --out")
    audit = read_json(directory / "evaluation.json")
    profiles = tuple(audit.get("profiles", PROFILES))
    if len(profiles) != 2 or profiles[0] != "base-v1" or profiles[1] not in ("stem-ru-v1", "stem-en-v1"):
        raise ValueError("Неподдержанная пара профилей в аудите")
    pool = read_json(directory / "pool.json")
    labels = read_json(args.labels)
    pool_sha = digest(directory / "pool.json")
    if audit["pool_sha256"] != pool_sha or labels["pool_sha256"] != pool_sha:
        raise ValueError("Разметка относится к другому или изменённому пулу")
    count = natural(audit["document_count"], "document_count", 1)
    if audit["snapshot_sha256"] != pool["snapshot_sha256"] or audit["queries"] != pool["queries"]:
        raise ValueError("Снимок или запросы пула не совпадают с аудитом")
    expected = {}
    for row in pool["documents"]:
        key = (row["query_id"], natural(row["doc_id"], "doc_id", 1))
        if key in expected:
            raise ValueError("Повторён документ пула")
        expected[key] = row
    judged = {}
    for row in labels["labels"]:
        key = (row["query_id"], natural(row["doc_id"], "doc_id", 1))
        if key in judged or key not in expected:
            raise ValueError("Повторённая или лишняя метка")
        if type(row["relevant"]) is not bool or not isinstance(row["rationale"], str) or not row["rationale"].strip():
            raise ValueError("Каждая метка требует relevant=true/false и непустого rationale")
        judged[key] = row["relevant"]
    if judged.keys() != expected.keys():
        raise ValueError("Не все документы пула размечены")
    results = []
    referenced = set()
    query_ids = set()
    for query in audit["queries"]:
        query_id = query["query_id"]
        if query_id in query_ids:
            raise ValueError("Повторён query_id")
        query_ids.add(query_id)
        result = dict(query)
        for profile in profiles:
            total, documents = parse_response(audit["runs"][profile][query_id], count)
            relevant = 0
            for document in documents:
                key = (query_id, document["doc_id"])
                if expected.get(key) != {"query_id": query_id, **document}:
                    raise ValueError("Пул не совпадает с сохранённым протоколом")
                referenced.add(key)
                relevant += judged[key]
            result[profile] = {"count": total, "shown": len(documents), "relevant_at_5": relevant,
                               "p_at_5": relevant / 5}
        results.append(result)
    if referenced != expected.keys() or not results:
        raise ValueError("Пул содержит лишние пары или отсутствуют запросы")
    report = {"schema": 1, "snapshot_sha256": audit["snapshot_sha256"],
              "profiles": profiles,
              "full_corpus": audit["full_corpus"], "pool_sha256": pool_sha,
              "assessor": labels.get("assessor", "unspecified"),
              "labels_sha256": digest(args.labels), "denominator": 5,
              "definition": "P@5: число релевантных среди первых пяти / 5; недостающие позиции нерелевантны. Порядок doc_id; ранжирования нет.",
              "queries": results, "mean_p_at_5": {profile: sum(row[profile]["p_at_5"] for row in results) / len(results)
                                                      for profile in profiles}}
    write_json(args.out, report)
    print(f"P@5 вычислен по {len(results)} запросам; full_corpus={report['full_corpus']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare_parser = commands.add_parser("prepare", help="Создать слепой объединённый пул и пустые метки")
    prepare_parser.add_argument("--snapshot", required=True, type=Path)
    prepare_parser.add_argument("--base", required=True, type=Path)
    prepare_parser.add_argument("--stem", required=True, type=Path)
    prepare_parser.add_argument("--queries", type=Path)
    prepare_parser.add_argument("--stem-profile", choices=("stem-ru-v1", "stem-en-v1"))
    prepare_parser.add_argument("--search", type=Path, default=ROOT / "bin/ir_search")
    prepare_parser.add_argument("--inspect", type=Path, default=ROOT / "bin/ir_inspect")
    prepare_parser.add_argument("--out", required=True, type=Path)
    score_parser = commands.add_parser("score", help="Проверить ручные метки и вычислить P@5")
    score_parser.add_argument("--prepared", required=True, type=Path)
    score_parser.add_argument("--labels", required=True, type=Path)
    score_parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    try:
        (prepare if args.command == "prepare" else score)(args)
        return 0
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        print(f"Ошибка оценки: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
