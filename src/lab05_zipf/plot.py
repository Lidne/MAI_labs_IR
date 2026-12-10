"""График готовых частот C++; текст корпуса здесь не обрабатывается."""
import argparse
import csv
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--frequencies", "--input", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path, help="PNG либо префикс PNG/SVG")
    args = parser.parse_args()
    with args.frequencies.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream, delimiter="\t"))
    if not rows:
        parser.error("Нет частот для графика")
    ranks = [int(row["rank"]) for row in rows]
    actual = [int(row["cf"]) for row in rows]
    expected = [float(row["zipf_expected"]) for row in rows]
    if any(x <= 0 for x in ranks + actual + expected):
        parser.error("Ранги и частоты должны быть положительными")
    fig, ax = plt.subplots(figsize=(8, 5))
    ax.loglog(ranks, actual, label="Измеренные cf", linewidth=1.2)
    ax.loglog(ranks, expected, label="Ципф: C/r", linestyle="--")
    ax.set(xlabel="Ранг r", ylabel="Частота вхождений cf", title=f"base-v1: {sum(actual)} токенов, {len(rows)} термов")
    ax.legend()
    ax.grid(True, which="both", alpha=0.2)
    fig.tight_layout()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    prefix = args.out.with_suffix("") if args.out.suffix.lower() == ".png" else args.out
    fig.savefig(str(prefix) + ".png", dpi=160)
    fig.savefig(str(prefix) + ".svg")
    plt.close(fig)


if __name__ == "__main__":
    main()
