"""Run python3 serve.py for a live directory index, or use --build for static hosting."""

import argparse
import json
import os
import shutil
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from mimetypes import guess_type
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

SCRIPT = Path(__file__).resolve()
ROOT = SCRIPT.parent
INDEX = ROOT / "index.html"
START = '<script id="entries" type="application/json">'
END = '</script>'


def visible(path):
    return (not path.name.startswith(".") and not path.is_symlink()
            and path not in (INDEX, SCRIPT))


def scan(folder):
    for path in sorted(folder.iterdir(), key=lambda p: p.name.casefold()):
        if not visible(path):
            continue
        try:
            directory = path.is_dir()
            if not directory and not path.is_file():
                continue
            info = path.stat()
            yield [path.relative_to(ROOT).as_posix(), None if directory else info.st_size,
                   int(info.st_mtime)]
            if directory:
                yield from scan(path)
        except (FileNotFoundError, PermissionError):
            continue


def build():
    template = INDEX.read_text(encoding="utf-8")
    before, rest = template.split(START, 1)
    _, after = rest.split(END, 1)
    # Escape '<' so a filename can never close the JSON script element.
    rows = [json.dumps(entry).replace("<", r"\u003c") for entry in scan(ROOT)]
    return before + START + "\n[\n" + ",\n".join(rows) + "\n]\n" + END + after


class Browser(BaseHTTPRequestHandler):
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        name = unquote(urlsplit(self.path).path).lstrip("/")
        if name in ("", "index.html"):
            page = build().encode()
            self.headers_for("text/html; charset=utf-8", len(page))
            if self.command == "GET":
                self.wfile.write(page)
            return

        path = ROOT
        for part in name.rstrip("/").split("/"):
            path = path / part
            if not part or part.startswith(".") or "\x00" in part or not visible(path):
                self.send_error(HTTPStatus.NOT_FOUND)
                return
        if path.is_dir():
            self.send_response(HTTPStatus.FOUND)
            self.send_header("Location", "/#/" + quote(path.relative_to(ROOT).as_posix()))
            self.end_headers()
            return
        if not path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        mime = guess_type(path.name)[0] or "application/octet-stream"
        if path.suffix.lower() in {".md", ".sh", ".cmd", ".tex", ".log", ".txt"}:
            mime = "text/plain; charset=utf-8"
        with path.open("rb") as source:
            self.headers_for(mime, os.fstat(source.fileno()).st_size)
            if self.command == "GET":
                shutil.copyfileobj(source, self.wfile)

    def headers_for(self, mime, size):
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true", help="update the snapshot in index.html and exit")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    if args.build:
        INDEX.write_text(build(), encoding="utf-8")
    else:
        with ThreadingHTTPServer(("127.0.0.1", args.port), Browser) as server:
            print(f"Serving http://127.0.0.1:{server.server_port}/", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
