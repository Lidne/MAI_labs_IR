"""Последовательный запуск CLI-сценариев с сохранением фактического журнала."""
import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=["all", "core"], default="all")
    parser.add_argument("--log", default="artifacts/tests/release.log")
    args = parser.parse_args()
    tests = ["tests/test_search.py", "tests/test_quality.py"]
    if args.suite == "all":
        tests.extend(["tests/test_crawler.py", "tests/test_expanded_data.py", "tests/test_biomed_data.py", "tests/test_export_freeze.py", "tests/test_english_pipeline.py", "tests/test_e2e.py"])
    log_path = Path(args.log)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    failures = []
    with log_path.open("w", encoding="utf-8") as log:
        log.write(f"UTC: {datetime.now(timezone.utc).isoformat()}\nPython: {sys.version}\nIR_BIN: {os.environ.get('IR_BIN', 'bin')}\n")
        binary = Path(os.environ.get("IR_BIN", "bin")) / "ir_tests"
        commands = [[str(binary)]] + [[sys.executable, test, "-v"] for test in tests]
        for command in commands:
            log.write(f"\nCOMMAND: {command!r}\n")
            log.flush()
            completed = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            print(completed.stdout, end="", flush=True)
            log.write(completed.stdout)
            log.write(f"EXIT: {completed.returncode}\n")
            if completed.returncode:
                failures.append(command[1] if len(command) > 1 else command[0])
        log.write(f"\nRESULT: {'FAIL ' + ', '.join(failures) if failures else 'PASS'}\n")
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
