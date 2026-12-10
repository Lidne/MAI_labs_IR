"""Последовательные замеры трёх повторов на вложенных частях одного снимка."""
import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import platform
import re
import statistics
import struct
import subprocess
import sys
import threading
import time
from urllib.parse import urlencode
from urllib.request import urlopen

from pipeline import checked_snapshot, stem_profile


def subset(source, destination, count):
    destination.mkdir(parents=True)
    text_bytes = 0
    with source.open("rb") as incoming, (destination / "corpus.bin").open("wb") as outgoing:
        incoming.read(32)
        outgoing.write(struct.pack("<8sIIQQ", b"IRCORP01", 1, 32, count, 0))
        for _ in range(count):
            header = incoming.read(24)
            if len(header) != 24:
                raise ValueError("усечённая запись корпуса")
            _, title, url, origin, text = struct.unpack("<IIIIQ", header)
            remaining = title + url + origin + text
            outgoing.write(header)
            while remaining:
                block = incoming.read(min(remaining, 1024 * 1024))
                if not block:
                    raise ValueError("усечённое тело корпуса")
                outgoing.write(block)
                remaining -= len(block)
            text_bytes += text
    with (destination / "corpus.bin").open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return digest, text_bytes


def measure(command, output, data=None):
    output.mkdir(parents=True, exist_ok=True)
    time_file = output / "time.txt"
    timed = Path("/usr/bin/time").is_file()
    actual = (["/usr/bin/time", "-f", "%e\n%M", "-o", str(time_file)] if timed else []) + list(map(str, command))
    start = time.perf_counter()
    result = subprocess.run(actual, input=data, encoding="utf-8", text=True, capture_output=True)
    elapsed = time.perf_counter() - start
    (output / "stdout.txt").write_text(result.stdout, encoding="utf-8")
    (output / "stderr.txt").write_text(result.stderr, encoding="utf-8")
    if result.returncode:
        raise RuntimeError(f"Замер неуспешен: {command}, code={result.returncode}, {result.stderr[-500:]}")
    rss = int(time_file.read_text().splitlines()[1]) if timed else None
    metrics = {"load_seconds": [float(value) for value in re.findall(r"load_seconds=([0-9.]+)", result.stderr)],
               "compute_seconds": [float(value) for value in re.findall(r"compute_seconds=([0-9.]+)", result.stderr)]}
    return {"command": list(map(str, command)), "wall_seconds": elapsed, "peak_rss_kib": rss, "core_metrics": metrics,
            "interval": "end-to-end subprocess, включая загрузку/вывод; запуск time при его наличии"}


def measure_web(index, output, query="!неизвестныйтерм"):
    spec = importlib.util.spec_from_file_location("ir_benchmark_web", Path("src/lab08_search/web.py"))
    web = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(web)
    server = web.ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    server.index, server.executable = str(index.resolve()), str(Path("bin/ir_search").resolve())
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    output.mkdir(parents=True)
    url = f"http://127.0.0.1:{server.server_port}/search?" + urlencode({"q": query, "page": 0})
    try:
        start = time.perf_counter()
        with urlopen(url, timeout=30) as response:
            body = response.read()
            if response.status != 200:
                raise RuntimeError("Ошибка HTTP в замере веба")
        elapsed = time.perf_counter() - start
        (output / "response.html").write_bytes(body)
        return {"command": [url], "wall_seconds": elapsed, "peak_rss_kib": None,
                "response_bytes": len(body), "interval": "HTTP GET с получением полного HTML страницы; включает старт C++ CLI и загрузку индекса; сервер уже запущен"}
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def plot_scaling(results, destination, full, selected_profile):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    figure, axes = plt.subplots(1, 2, figsize=(11, 4))
    for name in ("tokenize", "freq", "index-base-v1", "index-" + selected_profile):
        axes[0].plot([row["text_bytes"] / 1024 for row in results],
                     [row["operations"][name]["median_wall_seconds"] for row in results], marker="o", label=name)
    axes[0].set(xlabel="Реальный объём text, КиБ", ylabel="Медиана end-to-end, с")
    axes[0].legend(fontsize=8)
    for name in ("search", "web"):
        axes[1].plot([row["document_count"] for row in results],
                     [row["operations"][name]["median_wall_seconds"] for row in results], marker="o", label=name)
    axes[1].set(xlabel="Документов", ylabel="Медиана end-to-end, с")
    axes[1].legend()
    figure.suptitle("Полный корпус" if full else "Пилот: ограниченная выборка, влияние запуска процессов")
    figure.tight_layout()
    figure.savefig(destination / "scaling.png", dpi=160)
    figure.savefig(destination / "scaling.svg")
    plt.close(figure)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", required=True)
    parser.add_argument("--out", default="artifacts/benchmark")
    args = parser.parse_args()
    try:
        snapshot, source_manifest, source_digest = checked_snapshot(args.snapshot)
        selected_profile = stem_profile(source_manifest)
        destination = Path(args.out) / source_digest
        if destination.exists():
            raise ValueError(f"замер уже существует: {destination}; используйте другой --out")
        destination.mkdir(parents=True)
        counts = sorted({max(1, source_manifest["document_count"] * portion // 100) for portion in (10, 50, 100)})
        results = []
        for count in counts:
            part = destination / str(count)
            digest, text_bytes = subset(snapshot / "corpus.bin", part / "snapshot", count)
            corpus = part / "snapshot/corpus.bin"
            repetitions = {name: [] for name in ("tokenize", "freq", "index-base-v1", "index-" + selected_profile, "search", "web")}
            for repeat in range(3):
                target = part / str(repeat)
                target.mkdir(parents=True)
                repetitions["tokenize"].append(measure(["bin/ir_tokenize", "--corpus", corpus, "--stats", target / "tokens.tsv"], target / "tokenize"))
                repetitions["freq"].append(measure(["bin/ir_freq", "--corpus", corpus, "--profile", "base-v1", "--out", target / "frequency.tsv"], target / "freq"))
                for profile in ("base-v1", selected_profile):
                    repetitions["index-" + profile].append(measure(["bin/ir_index", "--corpus", corpus, "--snapshot-sha", digest,
                        "--profile", profile, "--memory-mib", "256", "--out", target / profile], target / ("index-" + profile)))
                queries = ("cell\nmicrobiome\ncell || immune || gene\n!unseenbenchmarkterm\n!(cell && cancer) || inflammation\n"
                           if source_manifest.get("language") == "en" else
                           "космос\nквазар\nкосмос || станция || ракета\n!неизвестныйтерм\n!(станция && ракета) || телескоп\n")
                repetitions["search"].append(measure(["bin/ir_search", "--index", target / selected_profile], target / "search", queries))
                repetitions["web"].append(measure_web(target / selected_profile, target / "web",
                    "!unseenbenchmarkterm" if source_manifest.get("language") == "en" else "!неизвестныйтерм"))
            results.append({"document_count": count, "text_bytes": text_bytes, "snapshot_sha256": digest,
                "operations": {name: {"median_wall_seconds": statistics.median(row["wall_seconds"] for row in rows),
                    "runs": rows} for name, rows in repetitions.items()}})
        report = {"created_utc": datetime.now(timezone.utc).isoformat(), "source_snapshot_sha256": source_digest,
            "full_corpus": source_manifest.get("full_corpus", False), "os": platform.platform(), "python": sys.version,
            "stem_profile": selected_profile, "language": source_manifest.get("language", "ru"),
            "compiler": subprocess.check_output(["g++", "--version"], text=True).splitlines()[0],
            "flags": "Makefile default -std=c++17 -O2 -Wall -Wextra -Werror; см. журнал сборки",
            "cache": "состояние кэша не контролировалось", "results": results,
            "limits": "На малых снимках времена запуска доминируют. P@5 этим замером не оценивается. Веб показывает50результатов; CLI для NOT печатает весь универсум."}
        plot_scaling(results, destination, report["full_corpus"], selected_profile)
        (destination / "results.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"Реальные последовательные замеры: {destination}/results.json; full_corpus={report['full_corpus']}")
        return 0
    except (OSError, ValueError, KeyError, RuntimeError) as error:
        print(f"Ошибка замеров: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
