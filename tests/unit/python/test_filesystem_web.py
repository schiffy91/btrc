"""The Web's FileSystem across two visits of a page: tests/native/filesystem/web/WebPersistence.btrc.

The program is built for web-wasm32 through the reference compiler and the
link plan (tests/harness/webgpu_browser.py). The test opens its page twice in
one headless Chrome profile over the DevTools protocol. A script it adds to
every document keeps the first visit's report in sessionStorage instead of
sending it, so the run's one report is the second visit's. Run once with the
origin private file system and once with ``StorageManager.getDirectory``
removed, which leaves IndexedDB.

Skips when emcc with a built sysroot or Chrome is missing.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest

from tests.harness.webgpu_browser import DevTools, WebProgram, WebToolchain

REPO = Path(__file__).resolve().parents[3]
PROGRAM = REPO / "tests/native/filesystem/web/WebPersistence.btrc"
VISIT_TIMEOUT = 60.0

# Keeps the first visit's report in sessionStorage; later visits report.
FIRST_VISIT = """
if (!sessionStorage.getItem("btrcFirstVisit")) {
  var btrcFetch = window.fetch;
  window.fetch = function (url, options) {
    if (url === "/result") {
      sessionStorage.setItem("btrcFirstVisit", options.body);
      return Promise.resolve(new Response(null, {status: 204}));
    }
    return btrcFetch.apply(this, arguments);
  };
}
"""
HIDE_OPFS = "delete StorageManager.prototype.getDirectory;"


class TwoVisits:
    """Opens the page, waits for the first visit's report, and opens it again."""

    def __init__(self, hide_opfs: bool) -> None:
        self.hide_opfs = hide_opfs
        self.first: dict[str, Any] = {}
        self.backend: str | None = None

    def drive(self, tools: DevTools, url: str) -> None:
        tools.attach()
        tools.send("Page.enable")
        source = FIRST_VISIT + (HIDE_OPFS if self.hide_opfs else "")
        tools.send("Page.addScriptToEvaluateOnNewDocument", {"source": source})
        tools.navigate(url)
        deadline = time.monotonic() + VISIT_TIMEOUT
        while time.monotonic() < deadline:
            kept = tools.evaluate("sessionStorage.getItem('btrcFirstVisit')")
            if kept:
                self.first = json.loads(kept)
                self.backend = tools.evaluate("Module.btrcStore ? Module.btrcStore.backend : ''")
                break
            time.sleep(0.1)
        else:
            raise TimeoutError("the first visit sent no report")
        tools.navigate(url)


@pytest.mark.parametrize(("hide_opfs", "backend"), [(False, "opfs"), (True, "indexeddb")])
def test_web_files_under_application_directories_outlive_the_page(
    tmp_path: Path, hide_opfs: bool, backend: str
) -> None:
    toolchain = WebToolchain.require()
    program = WebProgram(toolchain, tmp_path / "persistence", timeout=150.0)
    generated, plan = program.compile(PROGRAM.read_text(encoding="utf-8"), "persistence")
    program.link(generated, plan, "persistence")
    visits = TwoVisits(hide_opfs)

    second = program.run(devtools=visits.drive)

    first_output = visits.first.get("output", [])
    assert visits.first.get("status") == 0, visits.first
    assert "visit 1: saved" in first_output
    assert "lock: unsupported true" in first_output
    assert visits.backend == backend
    assert second.status == 0, (second.error, list(second.output))
    assert second.line("state root:") == "/home/web_user/.local/state"
    assert second.line("visit 2: notes") == "kept by the browser"
    assert second.line("visit 2: nested") == "00ff10ef"
    assert second.line("visit 2: scratch exists") == "false"
    assert second.line("visit 2: notes mode") == "384"
