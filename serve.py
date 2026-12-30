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
NOTES = '<script id="notes" type="application/json">'
END = '</script>'
MARKDOWN = {".md", ".markdown"}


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


def build(offline=False):
    template = INDEX.read_text(encoding="utf-8")
    before, rest = template.split(START, 1)
    _, after = rest.split(END, 1)
    middle, rest = after.split(NOTES, 1)
    _, after = rest.split(END, 1)
    rows = []
    notes = {}
    for entry in scan(ROOT):
        rows.append(json.dumps(entry))
        name, size, _ = entry
        # Browsers restrict sibling file reads on file://. Only the static
        # build needs a snapshot of note contents. Live requests load on demand.
        if offline and size is not None and Path(name).suffix.lower() in MARKDOWN:
            notes[name] = (ROOT / name).read_text(encoding="utf-8", errors="replace")
    # Prevent filenames or Markdown from closing a JSON script element.
    files = ",\n".join(rows).replace("<", r"\u003c")
    sources = json.dumps(notes, ensure_ascii=False, indent=1).replace("<", r"\u003c")
    return (before + START + "\n[\n" + files + "\n]\n" + END + middle
            + NOTES + "\n" + sources + "\n" + END + after)


class Browser(BaseHTTPRequestHandler):
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        request = urlsplit(self.path)
        name = unquote(request.path).lstrip("/")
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
        is_note = path.suffix.lower() in MARKDOWN and path.is_file()
        if path.is_dir() or (is_note and request.query != "raw=1"):
            self.send_response(HTTPStatus.FOUND)
            self.send_header("Location", "/#/" + quote(path.relative_to(ROOT).as_posix()))
            self.end_headers()
            return
        if not path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        mime = guess_type(path.name)[0] or "application/octet-stream"
        if is_note or path.suffix.lower() in {".sh", ".cmd", ".tex", ".log", ".txt"}:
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
    parser.add_argument("--build", action="store_true", help="embed the directory listing and Markdown contents in index.html and exit")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    if args.build:
        INDEX.write_text(build(offline=True), encoding="utf-8")
    else:
        with ThreadingHTTPServer(("127.0.0.1", args.port), Browser) as server:
            print(f"Serving http://127.0.0.1:{server.server_port}/", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
