"""Optional local static preview run by the host PM. No project code runs in Python."""

import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import sys
import time
from urllib.parse import quote, unquote, urlsplit

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from development import digest, file_at, require, sensitive_value
import handoff

TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript",
    ".mjs": "text/javascript",
    ".css": "text/css",
    ".json": "application/json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".woff2": "font/woff2",
    ".ico": "image/x-icon",
    ".gif": "image/gif",
}


def snapshot(folder, expected, names):
    manifest = handoff.collect(folder)
    require(digest(manifest) == expected, "候选已变化")
    require(names and names[0].lower().endswith(".html"), "首个文件须为页面")
    items = {}
    for name in names:
        mime = TYPES.get(Path(name).suffix.lower())
        require(name in manifest and mime, "只允许明确列出的候选静态资源")
        data = file_at(folder.resolve(), name).read_bytes()
        require(
            hashlib.sha256(data).hexdigest() == manifest[name]
            and not sensitive_value(name, data),
            "文件变动或疑似凭证",
        )
        items[name] = (mime, data)
    return items


def serve(items, entry, expected, notify=False):
    prefix = "/" + secrets.token_urlsafe(18) + "/"

    page = None
    if notify:
        from dsh_page import Page

        page = Page(entry, prefix)

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            if page:
                return page.handle(self, authority)
            self.send_error(405)

        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.headers.get("Host") != authority:
                return self.send_error(403)
            path = unquote(urlsplit(self.path).path)
            item = items.get(path[len(prefix) :]) if path.startswith(prefix) else None
            if page and path == page.url:
                item = (TYPES[".html"], page.data)
            if item is None:
                return self.send_error(404)
            mime, data = item
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self'; form-action 'none'; base-uri 'none'; "
                + (
                    "frame-src 'self'; frame-ancestors 'none'"
                    if page and path == page.url
                    else "frame-ancestors 'self'"
                    if page
                    else "frame-ancestors 'none'"
                ),
            )
            self.end_headers()
            self.wfile.write(data)
            if notify and path == prefix + entry:
                print(json.dumps(dict(loaded=True)), flush=True)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        authority = "127.0.0.1:" + str(server.server_port)
        server.timeout = 1
        end = time.monotonic() + 600
        print(
            json.dumps(
                dict(
                    url="http://"
                    + authority
                    + (page.url if page else prefix + quote(entry)),
                    candidate=expected,
                    expiresSeconds=600,
                )
            ),
            flush=True,
        )
        while time.monotonic() < end:
            server.handle_request()


if __name__ == "__main__":
    folder, expected, *names = sys.argv[1:]
    serve(snapshot(Path(folder), expected, names), names[0], expected)
