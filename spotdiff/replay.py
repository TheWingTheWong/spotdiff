"""Serve a frozen snapshot over local HTTP so both engines load exactly the same bytes."""
from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .snapshot import Snapshot, from_local, page_bytes, resolve, to_local

ASSETS = Path(__file__).parent / "assets"


class ReplayServer:
    """Serves one or more named documents: snapshots (MHTML) or raw HTML strings.

    URLs: /page/<name> serves a document; /o/... serves snapshot subresources; /__spotdiff/
    serves the bundled Ahem font. Unknown URLs are 404s: nothing is fetched from the network.
    """

    def __init__(self, normalise: bool = True):
        self.normalise = normalise
        self.snapshots: dict[str, Snapshot] = {}
        self.docs: dict[str, bytes] = {}
        self.misses: list[str] = []
        self._cache: dict[tuple[str, str], bytes] = {}
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                status, ctype, body = server.lookup(self.path)
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                try:
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def add_snapshot(self, name: str, snap: Snapshot) -> str:
        self.snapshots[name] = snap
        # Serve the main document at its own mapped path so relative URLs resolve as they did live.
        return self.base + to_local(snap.main_url)

    def add_html(self, name: str, html: str | bytes) -> str:
        self.docs[name] = html.encode() if isinstance(html, str) else html
        return f"{self.base}/page/{name}"

    def lookup(self, raw: str) -> tuple[int, str, bytes]:
        u = urlsplit(raw)
        path = u.path
        if path.startswith("/__spotdiff/"):
            f = ASSETS / path.rsplit("/", 1)[1]
            if f.is_file():
                return 200, "font/ttf", f.read_bytes()
            return 404, "text/plain", b""
        if path.startswith("/page/"):
            name = path[6:]
            if name in self.docs:
                return 200, "text/html; charset=utf-8", self.docs[name]
            snap = self.snapshots.get(name)
            if snap:
                return 200, "text/html; charset=utf-8", self._bytes(snap, snap.main)
        url = from_local(path, u.query)
        if url:
            for snap in self.snapshots.values():
                part = resolve(snap, url)
                if part:
                    ctype = part.content_type
                    if ctype.startswith("text/"):
                        ctype += "; charset=utf-8"
                    return 200, ctype, self._bytes(snap, part)
        self.misses.append(raw)
        del self.misses[:-500]
        return 404, "text/plain", b""

    def _bytes(self, snap: Snapshot, part) -> bytes:
        key = (part.url, str(id(snap)))
        if key not in self._cache:
            self._cache[key] = page_bytes(part, self.normalise)
        return self._cache[key]

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


__all__ = ["ReplayServer", "to_local"]
