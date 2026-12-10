"""Подготовка ограниченной общей очереди; HTTP не выполняется, полный запуск отдельный."""
import argparse
import fcntl
import json
from pathlib import Path
import sqlite3
import sys
import time
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lab02_crawler"))
from main import Crawler, load_config
from storage import connect
from biomed_discover import article_url


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config/crawler-biomed.yaml")
    parser.add_argument("--candidates", default="artifacts/corpus/biomed-pilot")
    parser.add_argument("--mdpi-count", type=int, default=20000)
    parser.add_argument("--frontiers-count", type=int, default=20000)
    args = parser.parse_args()
    if min(args.mdpi_count, args.frontiers_count) < 1:
        parser.error("оба источника должны быть представлены положительным числом URL")
    config = load_config(Path(args.config).resolve())
    database_path = config["database_path"]
    database_path.parent.mkdir(parents=True, exist_ok=True)
    result = {"database": str(database_path), "http_requests": 0, "sources": {}}
    with Path(str(database_path) + ".lock").open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if Path(str(database_path) + ".frozen.json").exists():
            raise ValueError("замороженная БД не изменяется")
        database = connect(database_path)
        try:
            crawler = Crawler(config, database)
            selected_sources = {source["id"]: source for source in config["sources"]}
            for source_id, count in (("mdpi", args.mdpi_count), ("frontiers", args.frontiers_count)):
                source = selected_sources[source_id]
                population = json.loads((Path(args.candidates) / (source_id + "-candidates.json")).read_text())["urls"]
                population = sorted({url for url in population if article_url(url, source_id)})
                if count > len(population):
                    raise ValueError("недостаточно обнаруженных URL для " + source_id)
                chosen = list(dict.fromkeys(source["seeds"]))
                selected_urls = set(chosen)
                for index in range(count):
                    url = population[index * (len(population) - 1) // (count - 1)] if count > 1 else population[0]
                    if url not in selected_urls:
                        chosen.append(url)
                        selected_urls.add(url)
                chosen = chosen[:count]
                before = crawler.frontier_count
                epoch = time.time()
                with database:
                    for rank, url in enumerate(chosen):
                        crawler.enqueue(url, source)
                        # A short explicit schedule preserves the stratified order
                        # without inventing discovery timestamps or article IDs.
                        database.execute("UPDATE frontier SET next_attempt_at=? WHERE url=? AND status='queued' AND attempts=0",
                                         (epoch + rank / 1000.0, url))
                result["sources"][source_id] = {"selected": len(chosen), "new_queue_rows": crawler.frontier_count - before,
                    "candidate_population": len(population)}
            crawler.session.close()
        finally:
            database.close()
    Path(str(database_path) + ".seed.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, sqlite3.Error, KeyError) as error:
        print("Очередь не подготовлена: " + str(error), file=sys.stderr)
        sys.exit(2)
