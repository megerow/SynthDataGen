"""Browser check for the Diagram tab: draw a sample project in a real browser and fail if the
relationship lines are not painted.

Why a browser: Mermaid colours its drawing through inline style attributes. A security policy that
blocks them still draws the boxes, but the lines and the label colours silently disappear, and no
Python test can see that. This starts the real app on a loopback port, opens the Diagram tab in
headless Edge or Chrome, and reads how many relationship lines the browser painted.

Run it after any change to the security headers, the viewer, or Mermaid itself (see the note in
docs/guide/USER-GUIDE.md for upgrading Mermaid):

    python scripts/check_erd_render.py [--screenshot out.png]

Exit codes: 0 passed or skipped (no browser installed), 1 failed.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

DDL = """
CREATE TABLE PB.Company (CompanyID INT NOT NULL PRIMARY KEY, [VC Name] NVARCHAR(40) NULL);
CREATE TABLE PB.Deal (DealID INT NOT NULL PRIMARY KEY, CompanyID INT NOT NULL,
    CONSTRAINT FK_Deal_Company FOREIGN KEY (CompanyID) REFERENCES PB.Company (CompanyID));
CREATE TABLE PB.Investor (InvestorID INT NOT NULL PRIMARY KEY);
CREATE TABLE PB.DealInvestorRelation (RelationID INT NOT NULL PRIMARY KEY, DealID INT NOT NULL,
    InvestorID INT NULL);
"""
DECLARED = [
    {"table": "PB.DealInvestorRelation", "columns": ["DealID"],
     "references": {"table": "PB.Deal", "columns": ["DealID"]}},
    {"table": "PB.DealInvestorRelation", "columns": ["InvestorID"],
     "references": {"table": "PB.Investor", "columns": ["InvestorID"]}},
]
EXPECTED_LINES = 3          # one from the DDL, two declared
CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
]


def find_browser() -> str | None:
    """Path of an installed Edge or Chrome, or None."""
    for name in ("msedge", "chrome", "google-chrome", "chromium"):
        found = shutil.which(name)
        if found:
            return found
    return next((c for c in CANDIDATES if Path(c).is_file()), None)


def free_port() -> int:
    """A TCP port on the loopback address that nothing is listening on."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def make_workspace(root: Path) -> None:
    """Create a workspace under ``root`` with the sample project and its declared links."""
    from synthgen.ui.configedit import apply_ops
    from synthgen.workspace import Workspace

    ddl = root / "schema.sql"
    ddl.write_text(DDL, encoding="utf-8")
    workspace = Workspace(root / "workspace", create=True)
    project = workspace.create_project("Sample", ddl, description="browser check")
    path = project.config_path("config.yaml")
    ops = [{"op": "set", "path": ["schema", "declared_fks"], "value": DECLARED}]
    path.write_text(apply_ops(path.read_text(encoding="utf-8"), ops), encoding="utf-8")


class Cdp:
    """Just enough of the Chrome DevTools protocol over a websocket (standard library only)."""

    def __init__(self, ws_url: str):
        """Connect to the browser's debugging websocket at ``ws_url`` and complete the handshake."""
        parsed = urllib.parse.urlparse(ws_url)
        self.sock = socket.create_connection((parsed.hostname, parsed.port), timeout=30)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f"GET {parsed.path} HTTP/1.1\r\nHost: {parsed.netloc}\r\n"
                           "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                           f"Sec-WebSocket-Key: {key}\r\n"
                           "Sec-WebSocket-Version: 13\r\n\r\n").encode())
        reply = b""
        while b"\r\n\r\n" not in reply:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise RuntimeError("the browser closed the debugging connection")
            reply += chunk
        if b" 101 " not in reply.split(b"\r\n", 1)[0]:
            raise RuntimeError("the browser refused the debugging connection")
        self.pending = reply.split(b"\r\n\r\n", 1)[1]
        self.next_id = 0

    def _read(self, count: int) -> bytes:
        """Read exactly ``count`` bytes from the socket, keeping any extra for the next read."""
        while len(self.pending) < count:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise RuntimeError("the browser closed the debugging connection")
            self.pending += chunk
        data, self.pending = self.pending[:count], self.pending[count:]
        return data

    def _message(self) -> dict:
        """Read one complete websocket message and return its JSON content."""
        text = b""
        while True:
            first, second = self._read(2)
            length = second & 0x7F
            if length == 126:
                length = int.from_bytes(self._read(2), "big")
            elif length == 127:
                length = int.from_bytes(self._read(8), "big")
            payload = self._read(length)
            if first & 0x0F in (1, 0):          # text or continuation
                text += payload
                if first & 0x80:
                    return json.loads(text)
            elif first & 0x0F == 8:
                raise RuntimeError("the browser closed the debugging connection")

    def call(self, method: str, **params):
        """Send a DevTools command and return its result (events are skipped)."""
        self.next_id += 1
        body = json.dumps({"id": self.next_id, "method": method, "params": params}).encode()
        mask = os.urandom(4)
        head = bytes([0x81])
        if len(body) < 126:
            head += bytes([0x80 | len(body)])
        elif len(body) < 65536:
            head += bytes([0x80 | 126]) + len(body).to_bytes(2, "big")
        else:
            head += bytes([0x80 | 127]) + len(body).to_bytes(8, "big")
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(body))
        self.sock.sendall(head + mask + masked)
        while True:
            message = self._message()
            if message.get("id") == self.next_id:
                if "error" in message:
                    raise RuntimeError(f"{method}: {message['error']}")
                return message.get("result", {})

    def evaluate(self, expression: str):
        """Run a JavaScript expression in the page and return its value."""
        result = self.call("Runtime.evaluate", expression=expression, returnByValue=True)
        return result.get("result", {}).get("value")


READ_PAGE = """JSON.stringify((() => { const f = document.querySelector('iframe.erd-frame');
  return { lines: f && f.dataset.lines, painted: f && f.dataset.painted,
           text: document.body.innerText }; })())"""


CLICK = """(() => { const b = [...document.querySelectorAll('button')]
  .find((x) => x.textContent.trim() === %s); if (b) b.click(); return !!b; })()"""
EXPORTS = {"Download .mmd": "Sample-erd.mmd", "Download SVG": "Sample-erd.svg",
           "Download PNG": "Sample-erd.png"}


def save_downloads(cdp: Cdp, folder: Path) -> dict:
    """Click each download button and collect the files the browser saved."""
    folder.mkdir()
    cdp.call("Browser.setDownloadBehavior", behavior="allow", downloadPath=str(folder))
    for label in EXPORTS:
        if not cdp.evaluate(CLICK % json.dumps(label)):
            return {"error": f"there is no {label!r} button"}
        time.sleep(0.4)
    for _ in range(50):
        if all((folder / name).is_file() for name in EXPORTS.values()):
            break
        time.sleep(0.2)
    return {}


def check_downloads(folder: Path) -> list[str]:
    """Problems found in the three files the download buttons saved to ``folder``."""
    problems = [f"the browser did not save {name}" for name in EXPORTS.values()
                if not (folder / name).is_file()]
    if problems:
        return problems
    if not (folder / "Sample-erd.mmd").read_text(encoding="utf-8").startswith("erDiagram"):
        problems.append("the .mmd file does not start with erDiagram")
    svg = ElementTree.fromstring((folder / "Sample-erd.svg").read_text(encoding="utf-8"))
    width, height = svg.get("width", ""), svg.get("height", "")
    if not (width.isdigit() and height.isdigit() and int(width) >= 200 and int(height) >= 200):
        problems.append(f"the SVG has no sensible pixel size (width={width!r}, height={height!r})")
    png = (folder / "Sample-erd.png").read_bytes()
    if png[:8] != b"\x89PNG\r\n\x1a\n":
        return [*problems, "the PNG file is not a PNG"]
    wide, high = int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")
    if wide < 200 or high < 200:
        problems.append(f"the PNG is thumbnail-sized ({wide} x {high})")
    if len(png) < 3000:
        problems.append("the PNG is almost empty")
    return problems


SLIDER = "document.querySelector('input.erd-zoom')"
FRAME_BOX = """JSON.stringify((() => { const r = document.querySelector('iframe.erd-frame').getBoundingClientRect();
  return { x: r.x, y: r.y, w: r.width, h: r.height, vw: innerWidth, vh: innerHeight }; })())"""


def percent(cdp: Cdp) -> int:
    """The zoom slider's current value, in percent."""
    return int(cdp.evaluate(f"{SLIDER}.value"))


def shot(cdp: Cdp) -> str:
    """A screenshot of the page, as base64 text, to see whether anything moved."""
    return cdp.call("Page.captureScreenshot", format="png").get("data", "")


def interact(cdp: Cdp) -> list[str]:
    """Use the slider, Fit, drag, Ctrl+wheel and full screen like a person would; return problems."""
    problems = []
    box = json.loads(cdp.evaluate(FRAME_BOX))
    cx, cy = box["x"] + box["w"] / 2, box["y"] + box["h"] / 2
    cdp.evaluate(f"{SLIDER}.value = '300'; {SLIDER}.dispatchEvent(new Event('input', {{bubbles: true}}))")
    time.sleep(0.5)
    if percent(cdp) != 300 or "300%" not in cdp.evaluate("document.querySelector('.erd-zoom-value').textContent"):
        problems.append("the zoom slider did not show 300%")
    before = shot(cdp)
    for kind, x, y in (("mousePressed", cx, cy), ("mouseMoved", cx - 120, cy - 80),
                       ("mouseReleased", cx - 120, cy - 80)):
        cdp.call("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left", buttons=1,
                 clickCount=1)
    time.sleep(0.4)
    if shot(cdp) == before:
        problems.append("dragging the diagram did not move it")
    cdp.call("Input.dispatchMouseEvent", type="mouseWheel", x=cx, y=cy, deltaX=0, deltaY=-200,
             modifiers=2)
    time.sleep(0.4)
    if percent(cdp) <= 300:
        problems.append("Ctrl+wheel did not zoom in, or the slider did not follow")
    if not cdp.evaluate(CLICK % json.dumps("Fit")):
        return [*problems, "there is no Fit button"]
    time.sleep(0.5)
    if percent(cdp) >= 300:
        problems.append("Fit did not zoom out to the whole drawing")
    if not cdp.evaluate(CLICK % json.dumps("Full screen")):
        return [*problems, "there is no Full screen button"]
    time.sleep(0.8)
    full = json.loads(cdp.evaluate(FRAME_BOX))
    if full["h"] < full["vh"] * 0.8 or full["w"] < full["vw"] * 0.9:
        problems.append(f"full screen did not fill the window ({full['w']:.0f} x {full['h']:.0f} "
                        f"in {full['vw']} x {full['vh']})")
    for kind in ("rawKeyDown", "keyUp"):
        cdp.call("Input.dispatchKeyEvent", type=kind, key="Escape", code="Escape",
                 windowsVirtualKeyCode=27)
    time.sleep(0.6)
    back = json.loads(cdp.evaluate(FRAME_BOX))
    if back["h"] >= full["h"] and cdp.evaluate(
            "[...document.querySelectorAll('button')].some((b) => b.textContent === 'Exit full screen')"):
        problems.append("Esc did not leave full screen")
    return problems


def drive(browser: str, scratch: Path, target: str, screenshot: str | None,
          height: int = 1000) -> dict:
    """Open the page in a headless browser and wait, in real time, for the drawing report."""
    port = free_port()
    proc = subprocess.Popen(
        [browser, "--headless=new", "--disable-gpu", "--no-first-run",
         f"--remote-debugging-port={port}", f"--user-data-dir={scratch / 'profile'}",
         f"--window-size=1300,{height}", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    cdp = None
    try:
        ws_url = None
        for _ in range(200):
            try:
                listing = f"http://127.0.0.1:{port}/json/list"
                with urllib.request.urlopen(listing, timeout=2) as reply:
                    pages = [t for t in json.load(reply) if t.get("type") == "page"]
                    if pages:
                        ws_url = pages[0]["webSocketDebuggerUrl"]
                        break
            except OSError:
                pass
            time.sleep(0.1)
        if not ws_url:
            return {"error": "the browser did not start"}
        cdp = Cdp(ws_url)
        cdp.call("Page.navigate", url=target)
        report: dict = {}
        deadline = time.time() + 60
        while time.time() < deadline:
            time.sleep(0.5)
            report = json.loads(cdp.evaluate(READ_PAGE) or "{}")
            if report.get("lines") is not None or "did not start" in report.get("text", "") \
                    or "could not be drawn" in report.get("text", ""):
                break
        if report.get("lines") is not None:
            report["interaction"] = interact(cdp)
            report["export_error"] = save_downloads(cdp, scratch / "downloads").get("error")
        if screenshot:
            data = cdp.call("Page.captureScreenshot", format="png").get("data", "")
            Path(screenshot).write_bytes(base64.b64decode(data))
        return report
    finally:
        try:
            if cdp:
                cdp.call("Browser.close")
        except (OSError, RuntimeError):
            pass
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


def run(browser: str, screenshot: str | None, height: int = 1000) -> list[str]:
    """Start the app and the browser, and return the problems found (empty when all is well)."""
    import uvicorn

    from synthgen.ui.app import create_app

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        scratch_path = Path(scratch)
        make_workspace(scratch_path)
        port = free_port()
        app = create_app(scratch_path / "workspace", port=port, token="check", user="check")
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.1)
            else:
                return ["the app did not start"]
            report = drive(browser, scratch_path, f"http://127.0.0.1:{port}/#/p/Sample/erd",
                           screenshot, height)
        finally:
            server.should_exit = True
            thread.join(timeout=10)
        problems = check_report(report)
        problems += report.get("interaction", [])
        if report.get("export_error"):
            problems.append(report["export_error"])
        elif report.get("lines") is not None:
            problems += check_downloads(scratch_path / "downloads")
        return problems


def check_report(report: dict) -> list[str]:
    """Problems in what the page reported about the drawing (empty when it is correct)."""
    if report.get("error"):
        return [report["error"]]
    text = report.get("text", "")
    if "did not start" in text:
        return ["the diagram viewer did not start"]
    if "could not be drawn" in text:
        return ["the page reports that the diagram could not be drawn"]
    if report.get("lines") is None:
        return ["the viewer never reported a drawing"]
    lines, painted = int(report["lines"]), int(report["painted"])
    problems = []
    if lines != EXPECTED_LINES:
        problems.append(f"expected {EXPECTED_LINES} relationship lines, the drawing has {lines}")
    if painted != lines:
        problems.append(f"only {painted} of {lines} relationship lines are painted: the security "
                        "policy is probably blocking Mermaid's inline style attributes")
    return problems


def main() -> int:
    """Command-line entry point. Returns the exit code: 0 passed or skipped, 1 failed."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--screenshot", help="also save a screenshot of the Diagram tab here")
    parser.add_argument("--window-height", type=int, default=1000,
                        help="browser window height in pixels (default 1000)")
    args = parser.parse_args()
    browser = find_browser()
    if not browser:
        print("skipped: no Edge or Chrome found")
        return 0
    problems = run(browser, args.screenshot, args.window_height)
    for problem in problems:
        print(f"FAILED: {problem}")
    if not problems:
        print(f"passed: {EXPECTED_LINES} relationship lines drawn and painted "
              f"({Path(browser).name})")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
