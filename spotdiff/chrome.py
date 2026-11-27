"""Drive an installed Chrome over the DevTools protocol, using --remote-debugging-pipe.

The pipe transport is two file descriptors (3 = commands in, 4 = responses out) carrying
NUL-terminated JSON messages, so no websocket client is needed.
"""
from __future__ import annotations

import base64
import json
import os
import select
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

CANDIDATES = [
    os.environ.get("SPOTDIFF_CHROME", ""),
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "google-chrome",
    "google-chrome-stable",
    "chromium",
    "chromium-browser",
]

# Flags every launch must carry. The keychain flags stop macOS from prompting for the
# login keychain when Chrome starts.
BASE_FLAGS = [
    "--use-mock-keychain",
    "--password-store=basic",
    "--headless=new",
    "--remote-debugging-pipe",
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-extensions",
    "--disable-background-networking",
    "--disable-component-update",
    "--disable-sync",
    "--hide-scrollbars",
    "--mute-audio",
    "--force-device-scale-factor=1",
    "--font-render-hinting=none",
]


def find_chrome() -> str:
    for c in CANDIDATES:
        if not c:
            continue
        p = shutil.which(c) or (c if os.path.exists(c) else None)
        if p:
            return p
    raise FileNotFoundError("Chrome not found; set SPOTDIFF_CHROME")


class CDPError(RuntimeError):
    pass


class Pipe:
    """NUL-delimited JSON framing over a pair of pipes. Separated out so it can be unit tested."""

    def __init__(self, write_fd: int, read_fd: int):
        self.w = os.fdopen(write_fd, "wb", buffering=0)
        self.r = os.fdopen(read_fd, "rb", buffering=0)
        self._buf = b""

    def send(self, msg: dict) -> None:
        self.w.write(json.dumps(msg).encode() + b"\0")

    def recv(self, timeout: float | None = None) -> dict | None:
        """Next message; None if Chrome closed the pipe. Raises TimeoutError after `timeout` s."""
        deadline = None if timeout is None else time.monotonic() + timeout
        while b"\0" not in self._buf:
            if deadline is not None:
                left = deadline - time.monotonic()
                if left <= 0 or not select.select([self.r], [], [], left)[0]:
                    raise TimeoutError("no message from Chrome")
            chunk = self.r.read(1 << 16)
            if not chunk:
                return None
            self._buf += chunk
        raw, self._buf = self._buf.split(b"\0", 1)
        return json.loads(raw)

    def close(self) -> None:
        for f in (self.w, self.r):
            try:
                f.close()
            except OSError:
                pass


class Chrome:
    """One headless Chrome process with one page target attached (flattened session)."""

    def __init__(self, width: int = 1280, height: int = 800, extra_flags: list[str] | None = None):
        self.width, self.height = width, height
        self.profile = tempfile.mkdtemp(prefix="spotdiff-chrome-")
        cmd_r, cmd_w = os.pipe()  # we write commands to cmd_w, chrome reads fd 3
        res_r, res_w = os.pipe()  # chrome writes fd 4, we read res_r
        flags = BASE_FLAGS + [f"--user-data-dir={self.profile}", f"--window-size={width},{height}"]
        flags += extra_flags or []
        # e.g. "--no-sandbox" on CI hosts whose kernel forbids Chrome's user-namespace sandbox
        flags += os.environ.get("SPOTDIFF_CHROME_FLAGS", "").split()

        def child_setup():
            # Move both ends out of the way first: either may already sit on fd 3 or 4.
            os.dup2(cmd_r, 20)
            os.dup2(res_w, 21)
            os.dup2(20, 3)
            os.dup2(21, 4)

        self.proc = subprocess.Popen(
            [find_chrome(), *flags, "about:blank"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            preexec_fn=child_setup,
            close_fds=False,
        )
        os.close(cmd_r)
        os.close(res_w)
        self.pipe = Pipe(cmd_w, res_r)
        self._id = 0
        self._lock = threading.Lock()
        self._pending: dict[int, dict] = {}
        self.events: list[dict] = []
        self.session = None
        tid = self.call("Target.createTarget", url="about:blank")["targetId"]
        self.session = self.call("Target.attachToTarget", targetId=tid, flatten=True)["sessionId"]
        self.target_id = tid
        self.call("Page.enable")
        self.call("Runtime.enable")
        self.call(
            "Emulation.setDeviceMetricsOverride",
            width=width, height=height, deviceScaleFactor=1, mobile=False,
            screenWidth=width, screenHeight=height,  # headless default is 800x600 (device-width queries)
        )

    # -- protocol -----------------------------------------------------------------------
    def call(self, method: str, timeout: float = 60.0, session: bool = True, **params):
        with self._lock:
            self._id += 1
            mid = self._id
            msg = {"id": mid, "method": method, "params": params}
            if session and self.session:
                msg["sessionId"] = self.session
            self.pipe.send(msg)
            deadline = time.monotonic() + timeout
            while True:
                if time.monotonic() > deadline:
                    raise CDPError(f"timeout waiting for {method}")
                try:
                    m = self.pipe.recv(timeout=max(0.0, deadline - time.monotonic()))
                except TimeoutError:
                    raise CDPError(f"timeout waiting for {method}") from None
                if m is None:
                    raise CDPError("chrome exited")
                if m.get("id") == mid:
                    if "error" in m:
                        raise CDPError(f"{method}: {m['error'].get('message')}")
                    return m.get("result", {})
                if "method" in m:
                    self.events.append(m)
                    del self.events[:-2000]

    def wait_event(self, name: str, timeout: float = 30.0) -> dict | None:
        """Wait for an event by pumping the pipe with a cheap no-op call."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for i, e in enumerate(self.events):
                if e["method"] == name:
                    return self.events.pop(i)
            self.call("Runtime.evaluate", expression="0")
            time.sleep(0.05)
        return None

    # -- helpers ------------------------------------------------------------------------
    def navigate(self, url: str, timeout: float = 30.0, settle: float = 0.0) -> None:
        self.events.clear()
        self.call("Page.navigate", url=url, timeout=timeout)
        self.wait_event("Page.loadEventFired", timeout=timeout)
        if settle:
            time.sleep(settle)

    def evaluate(self, expression: str, timeout: float = 30.0):
        r = self.call(
            "Runtime.evaluate", expression=expression, returnByValue=True,
            awaitPromise=True, timeout=timeout,
        )
        if "exceptionDetails" in r:
            raise CDPError("script error: " + json.dumps(r["exceptionDetails"])[:500])
        return r["result"].get("value")

    def screenshot(self, path: str | Path, full: bool = False) -> None:
        params = {"format": "png"}
        if full:
            params["captureBeyondViewport"] = True
        data = self.call("Page.captureScreenshot", **params)["data"]
        Path(path).write_bytes(base64.b64decode(data))

    def mhtml(self) -> str:
        return self.call("Page.captureSnapshot", format="mhtml", timeout=120)["data"]

    def close(self) -> None:
        try:
            self.call("Browser.close", session=False, timeout=5)
        except Exception:
            pass
        self.pipe.close()
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        shutil.rmtree(self.profile, ignore_errors=True)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
