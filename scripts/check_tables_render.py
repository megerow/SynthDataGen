"""Browser check for the Settings > Tables panel: leave a table and a column out, see why a key
column cannot go, and include everything again, in a real browser.

    python scripts/check_tables_render.py [--screenshot out.png]

Exit codes: 0 passed or skipped (no browser installed), 1 failed.
"""

from __future__ import annotations

import argparse
import base64
import json
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_docs_render import targets, wait_for  # noqa: E402
from check_erd_render import Cdp, find_browser, free_port, make_workspace  # noqa: E402

STATUS = "document.querySelector('.panel p[aria-live]').textContent"


def js(cdp: Cdp, expression: str):
    """Run an expression as if a person had acted (a user gesture) and return its value."""
    return cdp.call("Runtime.evaluate", expression=expression, returnByValue=True,
                    userGesture=True).get("result", {}).get("value")


def api_json(cdp: Cdp, path: str):
    """GET an API path from inside the page, with the page's own session, and parse it."""
    done = cdp.call("Runtime.evaluate", expression=f"fetch({json.dumps(path)}).then((r) => r.json())",
                    awaitPromise=True, returnByValue=True)
    return done.get("result", {}).get("value")


def use_panel(cdp: Cdp, screenshot: str | None) -> list[str]:
    """Leave out a table and a column, check the reasons shown, then undo; return problems."""
    problems = []
    box = 'input[aria-label="Leave out PB.DealInvestorRelation"]'
    wait_for(cdp, f"!!document.querySelector('{box}')", "the Tables panel")
    if js(cdp, 'document.querySelector(\'input[aria-label="Leave out PB.Company"]\').disabled') is not True:
        problems.append("PB.Company can be left out although PB.Deal points to it")
    js(cdp, f"document.querySelector('{box}').click()")
    wait_for(cdp, f"{STATUS}.includes('1 left out')", "the table to be left out")
    info = api_json(cdp, "/api/projects/Sample/exclusions?config=config.yaml")
    if not any(t["name"] == "PB.DealInvestorRelation" and t["excluded"] for t in info["tables"]):
        problems.append("ticking a table did not save it to the draft")
    js(cdp, "[...document.querySelectorAll('.tables-row')].find((r) => r.textContent.includes("
            "'PB.Company')).querySelector('summary').click()")
    vc = 'input[aria-label="Leave out PB.Company.VC Name"]'
    wait_for(cdp, f"!!document.querySelector('{vc}')", "the column list")
    key = js(cdp, "document.querySelector('input[aria-label=\"Leave out PB.Company.CompanyID\"]').title")
    if not key or "primary key" not in key:
        problems.append("a key column does not say why it cannot be left out")
    js(cdp, f"document.querySelector('{vc}').click()")
    wait_for(cdp, f"{STATUS}.includes('1 column')", "the column to be left out")
    if screenshot:
        shot = cdp.call("Page.captureScreenshot", format="png").get("data", "")
        Path(screenshot).write_bytes(base64.b64decode(shot))
    erd = api_json(cdp, "/api/projects/Sample/erd?config=config.yaml")["mermaid"]
    if "DealInvestorRelation" in erd or "VC Name" in erd:
        problems.append("the diagram still shows what was left out")
    js(cdp, "[...document.querySelectorAll('button')].find((b) => b.textContent === "
            "'Include everything again').click()")
    wait_for(cdp, f"!{STATUS}.includes('left out')", "everything to be included again")
    info = api_json(cdp, "/api/projects/Sample/exclusions?config=config.yaml")
    if any(t["excluded"] or any(c["excluded"] for c in t["columns"]) for t in info["tables"]):
        problems.append("Include everything again did not clear the settings")
    return problems


def run(browser: str, screenshot: str | None = None) -> list[str]:
    """Start the app and the browser; return the problems found (empty when all is well)."""
    import uvicorn

    from synthgen.ui.app import create_app

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        root = Path(scratch)
        make_workspace(root)
        port, debug = free_port(), free_port()
        app = create_app(root / "workspace", port=port, token="check", user="check")
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        proc = subprocess.Popen(
            [browser, "--headless=new", "--disable-gpu", "--no-first-run",
             f"--remote-debugging-port={debug}", f"--user-data-dir={root / 'profile'}",
             "--window-size=1300,1000", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cdp = None
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.1)
            else:
                return ["the app did not start"]
            page = None
            for _ in range(200):
                try:
                    pages = targets(debug)
                    page = pages[0] if pages else None
                except OSError:
                    pass
                if page:
                    break
                time.sleep(0.1)
            if not page:
                return ["the browser did not start"]
            cdp = Cdp(page["webSocketDebuggerUrl"])
            cdp.call("Emulation.setDeviceMetricsOverride", width=1300, height=1000,
                     deviceScaleFactor=1, mobile=False)
            cdp.call("Page.navigate", url=f"http://127.0.0.1:{port}/#/p/Sample/settings/tables")
            return use_panel(cdp, screenshot)
        except RuntimeError as exc:
            return [str(exc)]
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
            server.should_exit = True
            thread.join(timeout=10)


def main() -> int:
    """Command-line entry point. Returns the exit code: 0 passed or skipped, 1 failed."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--screenshot", help="also save a screenshot of the Tables panel")
    args = parser.parse_args()
    browser = find_browser()
    if not browser:
        print("skipped: no Edge or Chrome found")
        return 0
    problems = run(browser, args.screenshot)
    for problem in problems:
        print(f"FAILED: {problem}")
    if not problems:
        print(f"passed: tables and columns left out and included again ({Path(browser).name})")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
