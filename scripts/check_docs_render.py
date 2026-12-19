"""Browser check for the Documentation tab: edit a description, save the web page with its diagram,
and open the print page, in a real browser.

Why a browser: the page for printing is opened from the app, so it is held to the app's strict
security policy (only this server's own stylesheets). The unit tests cannot see whether its style
and its embedded diagram really load. This starts the real app on a loopback port, drives headless
Edge or Chrome, and checks the files and the print page.

    python scripts/check_docs_render.py [--screenshot out.png]

Exit codes: 0 passed or skipped (no browser installed), 1 failed.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_erd_render import Cdp, find_browser, free_port, make_workspace  # noqa: E402

DESCRIPTION = "A fictional company."


def targets(port: int) -> list[dict]:
    """The browser's open pages."""
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=2) as reply:
        return [t for t in json.load(reply) if t.get("type") == "page"]


def wait_for(cdp: Cdp, expression: str, what: str, seconds: float = 30) -> None:
    """Wait until a JavaScript expression is true in the page."""
    deadline = time.time() + seconds
    while time.time() < deadline:
        if cdp.evaluate(expression):
            return
        time.sleep(0.3)
    raise RuntimeError(f"timed out waiting for {what}")


def click(cdp: Cdp, label: str) -> bool:
    """Click the button or link with this text, as a person would (counts as a user gesture)."""
    script = ("(() => { const b = [...document.querySelectorAll('button, a')]"
              f".find((x) => x.textContent.trim() === {json.dumps(label)}); "
              "if (b) b.click(); return !!b; })()")
    result = cdp.call("Runtime.evaluate", expression=script, returnByValue=True, userGesture=True)
    return bool(result.get("result", {}).get("value"))


def describe_company(cdp: Cdp) -> None:
    """Type a table description, as a person would, and wait until the draft holds it."""
    wait_for(cdp, "document.querySelectorAll('details.docs-table').length > 0", "the dictionary")
    cdp.evaluate("document.querySelectorAll('details.docs-table').forEach((d) => { d.open = true; })")
    box = "[aria-label=\"Description of PB.Company\"]"
    wait_for(cdp, f"!!document.querySelector('{box}')", "the description box")
    cdp.evaluate(f"(() => {{ const i = document.querySelector('{box}'); "
                 f"i.value = {json.dumps(DESCRIPTION)}; i.dispatchEvent(new Event('change')); }})()")
    ask = ("fetch('/api/projects/Sample/docs?config=config.yaml').then((r) => r.json())"
           ".then((d) => d.coverage.tables_described)")
    deadline = time.time() + 20
    while time.time() < deadline:
        done = cdp.call("Runtime.evaluate", expression=ask, awaitPromise=True, returnByValue=True)
        if done.get("result", {}).get("value") == 1:
            return
        time.sleep(0.3)
    raise RuntimeError("the description was not saved to the draft")


def js(cdp: Cdp, expression: str):
    """Run an expression as if a person had acted (a user gesture) and return its value."""
    return cdp.call("Runtime.evaluate", expression=expression, returnByValue=True,
                    userGesture=True).get("result", {}).get("value")


def set_field(cdp: Cdp, selector: str, text: str) -> None:
    """Type ``text`` into a field the way the page hears it (input event)."""
    js(cdp, f"(() => {{ const f = document.querySelector({json.dumps(selector)}); f.value = "
            f"{json.dumps(text)}; f.dispatchEvent(new Event('input', {{bubbles: true}})); }})()")


def press_escape(cdp: Cdp) -> None:
    """Press Esc in the page."""
    for kind in ("rawKeyDown", "keyUp"):
        cdp.call("Input.dispatchKeyEvent", type=kind, key="Escape", code="Escape",
                 windowsVirtualKeyCode=27)


def edit_columns(cdp: Cdp, screenshot: str | None = None) -> list[str]:
    """Use the column dialog: open, save, step, cancel with Esc, and a blocked text."""
    problems = []
    button = "button[aria-label^=\"Edit PB.Company.\"]"
    wait_for(cdp, f"!!document.querySelector('{button}')", "the column Edit buttons")
    js(cdp, f"document.querySelector('{button}').click()")
    wait_for(cdp, "document.querySelector('dialog.docs-dialog').open", "the column dialog")
    first = js(cdp, "document.querySelector('#docs-col-title').textContent")
    set_field(cdp, "#docs-col-label", "Company name")
    set_field(cdp, "#docs-col-desc", "The fictional name.\nSecond line.")
    js(cdp, "[...document.querySelectorAll('dialog button')].find((b) => b.textContent === 'Save').click()")
    wait_for(cdp, "!document.querySelector('dialog.docs-dialog').open", "the dialog to close")
    preview = js(cdp, "document.querySelector('tr.docs-row .docs-preview').textContent")
    if preview != "The fictional name.":
        problems.append(f"the grid preview did not show the saved text (shows {preview!r})")
    reopened = js(cdp, "(() => { document.querySelector('tr.docs-row').click(); "
                       "return document.querySelector('dialog.docs-dialog').open; })()")
    if not reopened:
        problems.append("clicking a row did not open the dialog")
    gap = js(cdp, "(() => { const r = document.querySelector('dialog.docs-dialog').getBoundingClientRect();"
                  " return Math.max(Math.abs(r.left + r.width / 2 - document.documentElement.clientWidth / 2),"
                  " Math.abs(r.top + r.height / 2 - document.documentElement.clientHeight / 2)); })()")
    if gap is None or gap > 2:
        problems.append(f"the column dialog is not centred in the window (off by {gap} pixels)")
    if screenshot:
        shot = cdp.call("Page.captureScreenshot", format="png").get("data", "")
        Path(screenshot).write_bytes(base64.b64decode(shot))
    js(cdp, "[...document.querySelectorAll('dialog button')].find((b) => b.textContent === 'Next').click()")
    wait_for(cdp, f"document.querySelector('#docs-col-title').textContent !== {json.dumps(first)}",
             "Next to move to the following column")
    set_field(cdp, "#docs-col-desc", "jane.doe@realcorp.com")
    js(cdp, "[...document.querySelectorAll('dialog button')].find((b) => b.textContent === 'Save').click()")
    wait_for(cdp, "document.querySelector('.docs-dialog-error').childElementCount > 0",
             "a blocked text to be refused")
    if not js(cdp, "document.querySelector('dialog.docs-dialog').open"):
        problems.append("a blocked description closed the dialog")
    press_escape(cdp)
    time.sleep(0.4)
    if js(cdp, "document.querySelector('dialog.docs-dialog').open"):
        problems.append("Esc did not close the dialog")
    saved = ("fetch('/api/projects/Sample/docs?config=config.yaml').then((r) => r.json())"
             ".then((d) => d.coverage.columns_described)")
    count = cdp.call("Runtime.evaluate", expression=saved, awaitPromise=True,
                     returnByValue=True).get("result", {}).get("value")
    if count != 1:
        problems.append(f"expected exactly one described column after the edits, found {count}")
    return problems


def check_saved_page(folder: Path) -> list[str]:
    """Problems in the web page the button saved."""
    page = folder / "Sample-data-model.html"
    for _ in range(50):
        if page.is_file():
            break
        time.sleep(0.2)
    if not page.is_file():
        return ["the browser did not save the web page"]
    text = page.read_text(encoding="utf-8")
    problems = []
    if DESCRIPTION not in text:
        problems.append("the saved page does not hold the description that was typed")
    image = re.search(r'src="data:image/svg\+xml;base64,([^"]+)"', text)
    if not image:
        return [*problems, "the saved page has no diagram"]
    svg = base64.b64decode(image.group(1)).decode("utf-8")
    width = re.search(r'<svg[^>]* width="(\d+)"', svg)
    if not width or int(width.group(1)) < 200:
        problems.append("the embedded diagram has no sensible pixel size")
    if "<script" in text.lower():
        problems.append("the saved page contains a script")
    return problems


def check_print_page(port: int) -> list[str]:
    """Open the print page's tab over DevTools: style loaded, diagram shown, PDF can be made."""
    deadline = time.time() + 30
    page = None
    while time.time() < deadline and page is None:
        found = [t for t in targets(port) if t["url"].startswith("blob:")]
        page = found[0] if found else None
        time.sleep(0.3)
    if page is None:
        return ["the PDF button did not open the print page"]
    cdp = Cdp(page["webSocketDebuggerUrl"])
    wait_for(cdp, "document.readyState === 'complete'", "the print page")
    problems = []
    size = cdp.evaluate("getComputedStyle(document.querySelector('h1')).fontSize")
    if size != "25.6px":
        problems.append(f"the print page's stylesheet did not load (heading is {size})")
    if not cdp.evaluate("(() => { const i = document.querySelector('.diagram img'); "
                        "return !!i && i.naturalWidth > 0; })()"):
        problems.append("the print page does not show the diagram")
    pdf = base64.b64decode(cdp.call("Page.printToPDF", printBackground=True).get("data", ""))
    if pdf[:5] != b"%PDF-" or len(pdf) < 5000:
        problems.append("the print page could not be made into a PDF")
    return problems


QUERY_DIALOG = "dialog[aria-labelledby=\"docs-q-title\"]"


def fetch_json(cdp: Cdp, path: str):
    """GET ``path`` from the app inside the page and return the JSON."""
    expression = f"fetch({json.dumps(path)}).then((r) => r.json())"
    return cdp.call("Runtime.evaluate", expression=expression,
                    awaitPromise=True, returnByValue=True).get("result", {}).get("value")


def in_query_dialog(cdp: Cdp, label: str) -> None:
    """Click a button of the example-query dialog."""
    js(cdp, f"[...document.querySelectorAll('{QUERY_DIALOG} button')]"
            f".find((b) => b.textContent === {json.dumps(label)}).click()")


def use_queries(cdp: Cdp) -> list[str]:
    """Add an example query (Check, then Save), see a refusal, and delete one."""
    problems = []
    if not click(cdp, "Add an example query"):
        return ["there is no 'Add an example query' button"]
    wait_for(cdp, f"document.querySelector('{QUERY_DIALOG}').open", "the example-query dialog")
    set_field(cdp, "#docs-q-name", "deals_per_company")
    set_field(cdp, "#docs-q-question", "How many deals does each company have?")
    set_field(cdp, "#docs-q-sql",
              "SELECT CompanyID, COUNT(*) AS deals FROM PB.Deal GROUP BY CompanyID")
    in_query_dialog(cdp, "Check")
    wait_for(cdp, "/passes every check/.test("
                  f"document.querySelector('{QUERY_DIALOG}').textContent)",
             "the pair to pass Check")
    in_query_dialog(cdp, "Save")                     # the fictional box is not ticked yet
    wait_for(cdp, f"/fictional/.test(document.querySelector('{QUERY_DIALOG} .docs-dialog-error')"
                  ".textContent)", "a save without the fictional box to be refused")
    js(cdp, "document.querySelector('#docs-q-fictional').click()")
    in_query_dialog(cdp, "Save")
    wait_for(cdp, f"!document.querySelector('{QUERY_DIALOG}').open", "the pair to be saved")
    pairs = (fetch_json(cdp, "/api/projects/Sample/queries") or {}).get("pairs", [])
    if [p["name"] for p in pairs] != ["deals_per_company"] or pairs[0]["problem"]:
        problems.append(f"the saved pair is not listed as used ({pairs})")
    wait_for(cdp, "!!document.querySelector('button[aria-label=\"Delete deals_per_company\"]')",
             "the pair in the table")
    js(cdp, "window.confirm = () => true")
    js(cdp, "document.querySelector('button[aria-label=\"Delete deals_per_company\"]').click()")
    wait_for(cdp, "/No example queries yet/.test(document.body.textContent)",
             "the pair to be deleted")
    return problems


def mark_and_download(cdp: Cdp, folder: Path) -> list[str]:
    """Mark a table reviewed (it waits for adoption), then save the export for MCP."""
    import zipfile

    problems = []
    if not click(cdp, "Mark reviewed"):
        return ["there is no 'Mark reviewed' button"]
    wait_for(cdp, "/marked reviewed, not yet adopted/.test(document.body.textContent)",
             "the table to show its reviewed mark")
    if not click(cdp, "Download for MCP"):
        return [*problems, "there is no 'Download for MCP' button"]
    for _ in range(100):
        found = sorted(folder.glob("*.sdgdocs.zip"))
        if found and not list(folder.glob("*.crdownload")):
            break
        time.sleep(0.2)
    else:
        return [*problems, "the browser did not save the .sdgdocs.zip"]
    if found[0].name != "sample.sdgdocs.zip":
        problems.append(f"the zip is named {found[0].name}, not sample.sdgdocs.zip")
    with zipfile.ZipFile(found[0]) as zf:
        manifest = json.loads(zf.read("manifest.json"))
        if manifest.get("kind") != "synthgen-docs-export" or \
                "pack/schema-context.json" not in zf.namelist():
            problems.append("the zip is not a documentation export")
        pack = json.loads(zf.read("pack/schema-context.json"))
        company = next((x for x in pack["tables"] if x["name"] == "PB.Company"), {})
        if company.get("status") != "draft":
            problems.append("a reviewed mark not yet adopted shows as reviewed in the export")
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
            folder = root / "downloads"
            folder.mkdir()
            cdp.call("Browser.setDownloadBehavior", behavior="allow", downloadPath=str(folder))
            cdp.call("Emulation.setDeviceMetricsOverride", width=1300, height=1000,
                     deviceScaleFactor=1, mobile=False)
            cdp.call("Page.navigate", url=f"http://127.0.0.1:{port}/#/p/Sample/docs")
            describe_company(cdp)
            problems = edit_columns(cdp, screenshot)
            problems += use_queries(cdp)
            problems += mark_and_download(cdp, folder)
            if not click(cdp, "Web page"):
                return ["there is no 'Web page' button"]
            problems += check_saved_page(folder)
            if not click(cdp, "PDF"):
                return [*problems, "there is no 'PDF' button"]
            return problems + check_print_page(debug)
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
    parser.add_argument("--screenshot", help="also save a screenshot of the Documentation tab")
    args = parser.parse_args()
    browser = find_browser()
    if not browser:
        print("skipped: no Edge or Chrome found")
        return 0
    problems = run(browser, args.screenshot)
    for problem in problems:
        print(f"FAILED: {problem}")
    if not problems:
        print("passed: description saved, example query added and deleted, review mark, export for "
              f"MCP, web page and print page checked ({Path(browser).name})")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
