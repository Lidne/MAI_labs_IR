"""Локальный HTML-интерфейс к единственному поисковому ядру C++."""
import argparse
import html
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import subprocess
from urllib.parse import parse_qs, urlencode, urlsplit


def unescape(value: str) -> str:
    output = []
    position = 0
    replacements = {"t": "\t", "n": "\n", "r": "\r", "\\": "\\"}
    while position < len(value):
        if value[position] == "\\":
            position += 1
            if position == len(value) or value[position] not in replacements:
                raise ValueError("Некорректное экранирование ответа ядра")
            output.append(replacements[value[position]])
        else:
            output.append(value[position])
        position += 1
    return "".join(output)


def query_index(executable: str, index: str, query: str, page: int):
    process = subprocess.run(
        [executable, "--index", index, "--offset", str(page * 50), "--limit", "50"],
        input=query + "\n", text=True, encoding="utf-8", capture_output=True, timeout=30,
    )
    if process.returncode:
        raise RuntimeError("Не удалось прочитать поисковый индекс")
    lines = process.stdout.splitlines()
    if len(lines) < 3 or lines[0] != "BEGIN\t1" or lines[-1] != "END":
        raise RuntimeError("Нарушен протокол ядра")
    status = lines[1].split("\t")
    if status[0] == "ERROR" and len(status) == 3:
        return 0, [], unescape(status[2])
    if len(status) != 2 or status[0] != "OK":
        raise RuntimeError("Нарушен протокол статуса ядра")
    total = int(status[1])
    documents = []
    for line in lines[2:-1]:
        fields = line.split("\t")
        if len(fields) != 4 or fields[0] != "DOC":
            raise RuntimeError("Нарушен протокол документа ядра")
        document_id = int(fields[1])
        title, url = unescape(fields[2]), unescape(fields[3])
        if urlsplit(url).scheme.lower() not in ("http", "https"):
            raise RuntimeError("Недопустимая схема ссылки в индексе")
        documents.append((document_id, title, url))
    return total, documents, None


def form(query=""):
    return ('<form action="/search" method="get"><label>Запрос '
            f'<input name="q" value="{html.escape(query, quote=True)}" size="60"></label>'
            '<button type="submit">Найти</button></form>'
            '<p>Пробел и &amp;&amp; — И, || — ИЛИ, ! — НЕ. Поддерживаются скобки.</p>')


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        # Не раздувать журнал многокилобайтными ошибочными запросами.
        super().log_message("%s", (format % args)[:240])

    def do_GET(self):
        address = urlsplit(self.path)
        status = 200
        content = form()
        if address.path == "/search":
            query = ""
            try:
                values = parse_qs(address.query, keep_blank_values=True, encoding="utf-8", errors="strict", max_num_fields=8)
                if any(len(value) != 1 for value in values.values()):
                    raise ValueError("Повторяющиеся параметры недопустимы")
                query = values.get("q", [""])[0]
                page_text = values.get("page", ["0"])[0]
                if not page_text.isascii() or not page_text.isdecimal() or len(page_text) > 18:
                    raise ValueError("page должна быть целым неотрицательным числом")
                page = int(page_text)
                if page > (2**64 - 1) // 50:
                    raise ValueError("Слишком большая страница")
                if "\r" in query or "\n" in query or "\0" in query:
                    raise ValueError("Запрос должен занимать одну строку без NUL")
                if len(query.encode("utf-8")) > 8192:
                    raise ValueError("Превышен лимит 8192 байта")
                total, documents, error = query_index(self.server.executable, self.server.index, query, page)
                content = form(query)
                if error:
                    content += f'<p role="alert">{html.escape(error)}</p>'
                else:
                    content += f'<p>Найдено: {total}</p><ol start="{page * 50 + 1}">'
                    for document_id, title, url in documents:
                        content += (f'<li data-doc-id="{document_id}"><a href="{html.escape(url, quote=True)}">'
                                    f'{html.escape(title)}</a></li>')
                    content += "</ol>"
                    if (page + 1) * 50 < total:
                        link = "/search?" + urlencode({"q": query, "page": page + 1})
                        content += f'<a rel="next" href="{html.escape(link, quote=True)}">Следующие 50</a>'
            except (ValueError, UnicodeError) as error:
                status = 400
                content = form(query) + f'<p role="alert">{html.escape(str(error))}</p>'
            except (OSError, RuntimeError, subprocess.TimeoutExpired):
                status = 503
                content = form(query) + '<p role="alert">Поиск временно недоступен</p>'
        elif address.path != "/":
            status, content = 404, "<p>Страница не найдена</p>"
        body = ('<!doctype html><html lang="ru"><meta charset="utf-8"><title>Булев поиск</title>'
                '<meta name="viewport" content="width=device-width, initial-scale=1">'
                '<body><h1>Поиск по корпусу</h1>' + content + '</body></html>').encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", required=True)
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--executable", default="bin/ir_search")
    args = parser.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    server.index = str(Path(args.index).resolve())
    server.executable = str(Path(args.executable).resolve())
    print(f"http://127.0.0.1:{server.server_port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
