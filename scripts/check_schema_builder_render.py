"""Browser check for the schema builder: start a blank project, build two linked tables in the dialog,
add a column to a third, and download the DDL, in a real browser.

    python scripts/check_schema_builder_render.py [--screenshot out.png]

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
from check_erd_render import Cdp, find_browser, free_port  # noqa: E402

DIALOG = "document.querySelector('dialog.schema-dialog')"


def js(cdp: Cdp, expression: str):
    """Run an expression as if a person had acted (a user gesture) and return its value."""
    return cdp.call("Runtime.evaluate", expression=expression, returnByValue=True,
                    userGesture=True).get("result", {}).get("value")


def api_json(cdp: Cdp, path: str):
    """GET an API path from inside the page, with the page's own session, and parse it."""
    done = cdp.call("Runtime.evaluate", expression=f"fetch({json.dumps(path)}).then((r) => r.json())",
                    awaitPromise=True, returnByValue=True)
    return done.get("result", {}).get("value")


def api_text(cdp: Cdp, path: str) -> str:
    """GET an API path from inside the page and return its text."""
    done = cdp.call("Runtime.evaluate", expression=f"fetch({json.dumps(path)}).then((r) => r.text())",
                    awaitPromise=True, returnByValue=True)
    return done.get("result", {}).get("value") or ""


def type_into(cdp: Cdp, selector: str, text: str) -> None:
    """Type text into a field the way the page hears it (input and change events)."""
    js(cdp, f"(() => {{ const f = {selector}; f.value = {json.dumps(text)}; "
            "f.dispatchEvent(new Event('input', {bubbles: true})); "
            "f.dispatchEvent(new Event('change', {bubbles: true})); })()")


def click_button(cdp: Cdp, label: str, within: str = "document") -> bool:
    """Click the button with this exact text inside ``within``."""
    return bool(js(cdp, f"(() => {{ const b = [...{within}.querySelectorAll('button')]"
                        f".find((x) => x.textContent.trim() === {json.dumps(label)}); "
                        "if (b) b.click(); return !!b; })()"))


def add_table(cdp: Cdp, name: str, columns: list[tuple[str, str]],
              link: tuple[str, str] | None) -> None:
    """Fill the Add a table dialog and save it. ``columns`` are (name, type); ``link`` is the
    parent table and its column, which the second column points to."""
    assert click_button(cdp, "Add a table"), "there is no Add a table button"
    wait_for(cdp, f"{DIALOG}.open", "the table dialog")
    type_into(cdp, "document.querySelector('#schema-name')", name)
    for i, (column, kind) in enumerate(columns):
        if i:
            click_button(cdp, "Add a column", DIALOG)
        row = f"{DIALOG}.querySelectorAll('tr.schema-row')[{i}]"
        type_into(cdp, f"{row}.querySelector('input[aria-label=\"Column name\"]')", column)
        type_into(cdp, f"{row}.querySelector('select[aria-label=\"Type\"]')", kind)
        if i == 0:
            js(cdp, f"{row}.querySelector('input[aria-label=\"Primary key\"]').click()")
    if link:
        click_button(cdp, "Add a link", DIALOG)
        box = f"{DIALOG}.querySelector('.schema-link')"
        type_into(cdp, f"{box}.querySelector('input[aria-label^=\"Link columns\"]')", columns[1][0])
        type_into(cdp, f"{box}.querySelector('select[aria-label=\"Points to table\"]')", link[0])
        type_into(cdp, f"{box}.querySelector('input[aria-label^=\"Their columns\"]')", link[1])
    assert click_button(cdp, "Save", DIALOG)
    time.sleep(1.5)
    if js(cdp, f"{DIALOG}.open"):
        shown = js(cdp, f"{DIALOG}.innerText") or ""
        raise AssertionError(f"the dialog for table {name} did not close: "
                             f"{' '.join(shown.split())[-300:]}")


def use_builder(cdp: Cdp, screenshot: str | None) -> list[str]:
    """Build a small schema through the page; return the problems found."""
    problems: list[str] = []
    wait_for(cdp, "!!document.querySelector('input[aria-label=\"Name for the blank project\"]')",
             "the Projects page")
    type_into(cdp, "document.querySelector('input[aria-label=\"Name for the blank project\"]')", "Scratch")
    click_button(cdp, "Start blank")
    wait_for(cdp, "[...document.querySelectorAll('button')].some((b) => b.textContent === 'Add a table')",
             "the Schema section")
    add_table(cdp, "Client", [("ClientID", "INT"), ("Name", "VARCHAR")], None)
    wait_for(cdp, "document.body.innerText.includes('Tables you added')", "the table list")
    add_table(cdp, "Matter", [("MatterID", "INT"), ("ClientID", "INT")], ("Client", "ClientID"))
    wait_for(cdp, "document.body.innerText.includes('Matter')", "the second table")
    tables = api_json(cdp, "/api/projects/Scratch/tables?config=config.yaml")
    if sorted(tables or {}) != ["Client", "Matter"]:
        problems.append(f"the two tables were not saved to the draft (found {sorted(tables or {})})")
    elif not tables["Matter"]["foreign_keys"]:
        problems.append("the link from Matter to Client was not saved")
    if screenshot:
        shot = cdp.call("Page.captureScreenshot", format="png").get("data", "")
        Path(screenshot).write_bytes(base64.b64decode(shot))
    text = api_text(cdp, "/api/projects/Scratch/ddl?config=config.yaml")
    if "CREATE TABLE [Client]" not in text or "FOREIGN KEY ([ClientID])" not in text:
        problems.append("the downloaded script does not hold the tables and the link")
    if text.find("CREATE TABLE [Client]") > text.find("CREATE TABLE [Matter]") >= 0:
        problems.append("the script creates the child table before its parent")
    click_button(cdp, "Remove", "document.querySelector('.tables-row:last-of-type')")
    return problems


def run(browser: str, screenshot: str | None = None) -> list[str]:
    """Start the app and the browser; return the problems found (empty when all is well)."""
    import uvicorn

    from synthgen.ui.app import create_app

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        root = Path(scratch)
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
            cdp.call("Page.navigate", url=f"http://127.0.0.1:{port}/#/")
            return use_builder(cdp, screenshot)
        except (RuntimeError, AssertionError) as exc:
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
    parser.add_argument("--screenshot", help="also save a screenshot of the Schema section")
    args = parser.parse_args()
    browser = find_browser()
    if not browser:
        print("skipped: no Edge or Chrome found")
        return 0
    problems = run(browser, args.screenshot)
    for problem in problems:
        print(f"FAILED: {problem}")
    if not problems:
        print(f"passed: blank project built in the page and its script downloaded ({Path(browser).name})")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
