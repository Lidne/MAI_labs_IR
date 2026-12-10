"""Управление отдельным процессом робота в Linux: start/status/stop CONFIG."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import time
from main import load_config


def status(database):
    lock_path = Path(str(database) + ".lock")
    locked = False
    pid = None
    if lock_path.exists():
        with lock_path.open("r+") as lock:
            value = lock.read().strip()
            pid = int(value) if value.isdigit() else None
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(lock, fcntl.LOCK_UN)
            except BlockingIOError:
                locked = True
    result = {"pid": pid, "running": locked, "database": str(database),
              "frozen": Path(str(database) + ".frozen.json").exists()}
    if database.exists():
        try:
            with sqlite3.connect("file:" + str(database) + "?mode=ro", uri=True) as db:
                result["last_progress_at"] = db.execute("SELECT max(timestamp) FROM events").fetchone()[0]
                result["documents"] = db.execute("SELECT count(*) FROM documents").fetchone()[0]
                result["frontier"] = dict(db.execute("SELECT status,count(*) FROM frontier GROUP BY status"))
        except sqlite3.OperationalError as error:
            if "no such table" in str(error) and locked:
                result["initializing"] = True
            else:
                raise
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("start", "status", "stop"))
    parser.add_argument("config")
    args = parser.parse_args()
    config_path = Path(args.config).resolve()
    config = load_config(config_path)
    database = config["database_path"]
    state = status(database)
    if args.action == "start":
        if state["frozen"]:
            raise ValueError("БД заморожена снимком; запуск писателя запрещён")
        if state["running"]:
            raise ValueError("робот уже запущен")
        database.parent.mkdir(parents=True, exist_ok=True)
        log_path = Path(str(database) + ".log")
        with log_path.open("a", encoding="utf-8") as log:
            process = subprocess.Popen([sys.executable, str(Path(__file__).with_name("main.py")), str(config_path)],
                                       stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True,
                                       close_fds=True)
        run = {"pid": process.pid, "started_at": int(time.time()), "config": str(config_path),
               "log": str(log_path), "database": str(database), "session_id": process.pid}
        # Let the child take its lock; verify instead of assuming detached success.
        for _ in range(20):
            time.sleep(0.1)
            if process.poll() is not None:
                break
            state = status(database)
            if state["running"] and state["pid"] == process.pid:
                break
        state = status(database)
        state["launch"] = run
        exit_code = process.poll()
        if exit_code is not None and exit_code != 0:
            raise ValueError("робот завершился с ошибкой; см. " + str(log_path))
        if exit_code == 0:
            state["completed"] = True
            state["child_exit_code"] = 0
        elif not state["running"] or state["pid"] != process.pid:
            process.terminate()
            raise ValueError("дочерний процесс не подтвердил владение блокировкой БД")
        Path(str(database) + ".run.json").write_text(json.dumps(run, indent=2) + "\n", encoding="utf-8")
    elif args.action == "stop" and state["running"]:
        pid = state["pid"]
        command = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
        if str(Path(__file__).with_name("main.py")).encode() not in command or str(config_path).encode() not in command:
            raise ValueError("PID не соответствует конфигурации, сигнал не отправлен")
        os.kill(pid, signal.SIGTERM)
        state["stop_requested_at"] = int(time.time())
    print(json.dumps(state, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, sqlite3.Error) as error:
        print("Ошибка управления: " + str(error), file=sys.stderr)
        sys.exit(2)
