"""Drive the Ladybird browser through its WebDriver binary (W3C WebDriver over HTTP).

Ladybird is an alpha: it can crash or hang on real pages. Every command carries a timeout, and the
driver can be restarted from scratch; callers classify crashes and timeouts as results.
"""
from __future__ import annotations

import base64
import json
import os
import socket
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

def _default_app() -> str:
    for cand in (os.environ.get("SPOTDIFF_LADYBIRD", ""), "/Applications/Ladybird.app",
                 os.path.expanduser("~/Applications/Ladybird.app"), "/usr/bin/Ladybird",
                 "/usr/local/bin/Ladybird"):
        if cand and os.path.exists(cand):
            return cand
    return os.environ.get("SPOTDIFF_LADYBIRD", "/Applications/Ladybird.app")


DEFAULT_APP = _default_app()


class LadybirdError(RuntimeError):
    kind = "error"


class LadybirdTimeout(LadybirdError):
    kind = "timeout"


class LadybirdCrash(LadybirdError):
    kind = "crash"


def webdriver_binary(app: str = DEFAULT_APP) -> str:
    for cand in (
        Path(app) / "Contents/MacOS/WebDriver",  # macOS bundle
        Path(app) / "bin/WebDriver",
        Path(app),  # a direct path to the binary (Linux packages)
    ):
        if cand.is_file() and os.access(cand, os.X_OK):
            return str(cand)
    raise FileNotFoundError(f"Ladybird WebDriver not found under {app}; set SPOTDIFF_LADYBIRD")


def ladybird_version(app: str = DEFAULT_APP) -> str:
    info = Path(app) / "Contents/Info.plist"
    if info.exists():
        import plistlib

        return plistlib.loads(info.read_bytes()).get("CFBundleShortVersionString", "?")
    return "?"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Ladybird:
    def __init__(self, width: int = 1280, height: int = 800, app: str = DEFAULT_APP,
                 command_timeout: float = 45.0):
        self.width, self.height = width, height
        self.app = app
        self.command_timeout = command_timeout
        self.proc = None
        self.sid = None
        self.start()

    # -- lifecycle ----------------------------------------------------------------------
    def start(self) -> None:
        self.port = _free_port()
        self.proc = subprocess.Popen(
            [webdriver_binary(self.app), "--port", str(self.port), "--headless",
             "--force-cpu-painting"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                self._req("GET", "/status", timeout=2)
                break
            except Exception:
                time.sleep(0.2)
        else:
            self.kill()
            raise LadybirdCrash("WebDriver did not start")
        caps = {"capabilities": {"alwaysMatch": {"pageLoadStrategy": "normal",
                                                  "timeouts": {"pageLoad": 30000, "script": 30000}}}}
        v = self._req("POST", "/session", caps, timeout=60)
        self.sid = v["sessionId"]
        self._s("POST", "/window/rect", {"width": self.width, "height": self.height})

    def kill(self) -> None:
        if self.proc and self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, 9)
            except (ProcessLookupError, PermissionError):
                self.proc.kill()
            self.proc.wait(timeout=5)
        self.proc = None
        self.sid = None

    def restart(self) -> None:
        self.kill()
        self.start()

    def close(self) -> None:
        if self.sid:
            try:
                self._s("DELETE", "", timeout=5)
            except Exception:
                pass
        self.kill()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # -- protocol -----------------------------------------------------------------------
    def _req(self, method: str, path: str, body=None, timeout: float | None = None):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}", data=data, method=method,
            headers={"content-type": "application/json"},
        )
        try:
            with urllib.request.urlopen(r, timeout=timeout or self.command_timeout) as resp:
                return json.load(resp).get("value")
        except urllib.error.HTTPError as e:
            try:
                v = json.load(e).get("value", {})
            except Exception:
                v = {}
            msg = f"{v.get('error')}: {str(v.get('message'))[:300]}"
            if v.get("error") in ("timeout", "script timeout"):
                raise LadybirdTimeout(msg) from None
            if v.get("error") in ("invalid session id", "unknown error") and (
                self.proc is None or self.proc.poll() is not None
            ):
                raise LadybirdCrash(msg) from None
            raise LadybirdError(msg) from None
        except (TimeoutError, socket.timeout):
            raise LadybirdTimeout(f"{method} {path} timed out") from None
        except (ConnectionError, urllib.error.URLError) as e:
            raise LadybirdCrash(f"{method} {path}: {e}") from None

    def _s(self, method: str, path: str, body=None, timeout: float | None = None):
        return self._req(method, f"/session/{self.sid}{path}", body, timeout)

    # -- helpers ------------------------------------------------------------------------
    def navigate(self, url: str, settle: float = 0.0) -> None:
        self._s("POST", "/url", {"url": url})
        if settle:
            time.sleep(settle)

    def evaluate(self, body: str, args: list | None = None):
        """Run a function body (WebDriver semantics: use `return`)."""
        return self._s("POST", "/execute/sync", {"script": body, "args": args or []})

    def screenshot(self, path: str | Path) -> None:
        Path(path).write_bytes(base64.b64decode(self._s("GET", "/screenshot")))

    def window_size(self) -> tuple[int, int]:
        v = self.evaluate("return [innerWidth, innerHeight]")
        return int(v[0]), int(v[1])
