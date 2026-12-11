"""Runs a built Web program in headless Chrome and returns what the page reports.

The harness serves one directory on 127.0.0.1 at a port the system picks,
starts Chrome headless with a profile directory of its own, and waits for the
page to POST its result to ``/result``. Nothing is read from Chrome's output,
so a page that never reports is a timeout and not a parse error. Chrome is
terminated and its profile removed whether the page reported or not.

A page reports with::

    fetch("/result", {method: "POST", body: text})

``WebProgram`` builds a btrc program for ``web-wasm32`` through the compiler
and the link plan and writes the page that runs it, so a test only supplies
the source. The page forwards the program's standard output, its exit status
and any uncaught error.

A Web program that waits on the browser is suspended and resumed by Asyncify,
and Emscripten tells the page nothing when such a ``main`` returns. So a test
source defines ``int webMain()`` and the harness appends the ``main`` that
calls it and prints ``BTRC_WEB_EXIT <status>``, the line the page reports on.
A program that calls ``exit`` is recognised by the runtime's own message.

A test can also drive the page while it runs: ``BrowserRun.driver`` is called
with a ``DevTools`` session on the page, over Chrome's DevTools protocol on a
pipe (``--remote-debugging-pipe``, no port), before the harness waits for the
report. The accessibility test reads Chrome's own accessibility tree and
types through the input method this way.

A program can ask the page a question while it runs: it prints
``BTRC_WEB_PROBE <tag>`` and the page, when the test's ``body`` defines
``window.btrcProbe``, records ``probe <tag>: <answer>`` in the output in
place of that line. The surface test reads the canvas's own configuration
this way.

Tests skip, through ``WebToolchain.require``, when Emscripten or Chrome is
missing. ``python3 -m tests.harness.webgpu_browser <directory> [page]`` serves
a directory the same way and prints the report, for work on the driver.
"""

from __future__ import annotations

import contextlib
import fcntl
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar

import pytest

REPO = Path(__file__).resolve().parents[2]

CHROME_CANDIDATES = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
)
CHROME_NAMES = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser")


@dataclass(frozen=True)
class WebToolchain:
    """The tools a live Web run needs: Emscripten's drivers and a Chrome binary."""

    emcc: str
    chrome: str
    sysroot: Path

    @staticmethod
    def emcc_path() -> str | None:
        """Emscripten's C driver: on PATH, or under EMSCRIPTEN or EMSDK."""
        emcc = shutil.which("emcc")
        if emcc is not None:
            return emcc
        for variable, suffix in (("EMSCRIPTEN", ()), ("EMSDK", ("upstream", "emscripten"))):
            base = os.environ.get(variable, "").strip()
            candidate = Path(base).joinpath(*suffix, "emcc") if base else None
            if candidate is not None and candidate.is_file():
                return str(candidate)
        return None

    @classmethod
    def require_emcc(cls) -> str:
        """emcc with a built sysroot, for a test that compiles but opens no browser."""
        emcc = cls.emcc_path()
        if emcc is None or cls.sysroot_of(emcc) is None:
            pytest.skip("an Emscripten compile needs emcc with a built sysroot (EM_CACHE)")
        return emcc

    @classmethod
    def find(cls) -> WebToolchain | None:
        emcc = cls.emcc_path()
        chrome = os.environ.get("BTRC_CHROME", "").strip() or None
        if chrome is None:
            chrome = next((path for path in CHROME_CANDIDATES if Path(path).is_file()), None)
        if chrome is None:
            chrome = next((found for found in map(shutil.which, CHROME_NAMES) if found), None)
        if emcc is None or chrome is None:
            return None
        sysroot = cls.sysroot_of(emcc)
        return cls(emcc, chrome, sysroot) if sysroot is not None else None

    @staticmethod
    def sysroot_of(emcc: str) -> Path | None:
        """Emscripten's cache sysroot: under EM_CACHE when set, else beside emcc."""
        roots = []
        cache = os.environ.get("EM_CACHE", "").strip()
        if cache:
            roots.append(Path(cache) / "sysroot")
        roots.append(Path(emcc).resolve().parent / "cache" / "sysroot")
        return next((root for root in roots if (root / "include" / "emscripten" / "version.h").is_file()), None)

    @classmethod
    def require(cls) -> WebToolchain:
        found = cls.find()
        if found is None:
            pytest.skip("a live Web run needs emcc with a built sysroot (EM_CACHE) and Chrome (BTRC_CHROME)")
        return found


class _ResultHandler(http.server.SimpleHTTPRequestHandler):
    """Serves the build directory and takes the page's one report."""

    extensions_map: ClassVar[dict[str, str]] = {
        **http.server.SimpleHTTPRequestHandler.extensions_map,
        ".wasm": "application/wasm",
    }

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length).decode("utf-8", errors="replace")
        if self.path == "/result":
            self.server.report = body  # type: ignore[attr-defined]
            self.server.reported.set()  # type: ignore[attr-defined]
        self.send_response(204)
        self.end_headers()

    def log_message(self, format: str, *arguments: object) -> None:
        return


class DevTools:
    """Chrome's DevTools protocol on the pipe Chrome reads on fd 3 and writes on fd 4.

    Messages are JSON objects, each ended by a NUL byte. ``attach`` opens a
    session on the page; ``call`` sends a command to it and returns the
    result, raising on a protocol error.
    """

    def __init__(self, commands: int, replies: int) -> None:
        self._commands = commands
        self._replies = replies
        self._next = 0
        self._buffer = b""
        self._answers: dict[int, dict[str, Any]] = {}
        self._lock = threading.Lock()
        self._arrived = threading.Condition(self._lock)
        self._closed = False
        self.session: str | None = None
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self) -> None:
        while True:
            try:
                chunk = os.read(self._replies, 65536)
            except OSError:
                chunk = b""
            with self._lock:
                if not chunk:
                    self._closed = True
                    self._arrived.notify_all()
                    return
                self._buffer += chunk
                while b"\0" in self._buffer:
                    message, self._buffer = self._buffer.split(b"\0", 1)
                    decoded = json.loads(message)
                    if "id" in decoded:
                        self._answers[decoded["id"]] = decoded
                        self._arrived.notify_all()

    def send(
        self, method: str, params: dict[str, Any] | None = None, session: str | None = None, timeout: float = 30.0
    ) -> dict[str, Any]:
        """One command, to the browser or to `session`: its result."""
        with self._lock:
            self._next += 1
            ident = self._next
        message: dict[str, Any] = {"id": ident, "method": method, "params": params or {}}
        if session is not None:
            message["sessionId"] = session
        os.write(self._commands, json.dumps(message).encode() + b"\0")
        deadline = time.monotonic() + timeout
        with self._lock:
            while ident not in self._answers:
                left = deadline - time.monotonic()
                if self._closed or left <= 0:
                    raise AssertionError(f"DevTools: no answer to {method}")
                self._arrived.wait(left)
            answer = self._answers.pop(ident)
        if "error" in answer:
            raise AssertionError(f"DevTools: {method} failed: {answer['error']}")
        return answer.get("result", {})

    def attach(self, timeout: float = 30.0) -> None:
        """Opens a session on the page."""
        deadline = time.monotonic() + timeout
        while True:
            pages = [target for target in self.send("Target.getTargets")["targetInfos"] if target["type"] == "page"]
            if pages:
                break
            if time.monotonic() > deadline:
                raise AssertionError("DevTools: no page to attach to")
            time.sleep(0.1)
        self.session = self.send("Target.attachToTarget", {"targetId": pages[0]["targetId"], "flatten": True})[
            "sessionId"
        ]

    def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """A command to the page's session."""
        return self.send(method, params, self.session)

    def evaluate(self, expression: str) -> Any:
        """The value of a JavaScript expression in the page."""
        result = self.call("Runtime.evaluate", {"expression": expression, "returnByValue": True})
        if "exceptionDetails" in result:
            raise AssertionError(f"DevTools: {expression} threw {result['exceptionDetails']}")
        return result["result"].get("value")

    def wait_for(self, expression: str, timeout: float = 30.0) -> Any:
        """Polls until the expression is truthy in the page; its value."""
        deadline = time.monotonic() + timeout
        while True:
            value = self.evaluate(expression)
            if value:
                return value
            if time.monotonic() > deadline:
                raise AssertionError(f"timed out waiting for {expression}")
            time.sleep(0.05)


@dataclass
class BrowserRun:
    """One headless Chrome visit to a page of a served directory."""

    directory: Path
    chrome: str
    page: str = "index.html"
    timeout: float = 90.0
    arguments: tuple[str, ...] = ()
    driver: Callable[[DevTools], None] | None = None
    report: str | None = field(default=None, init=False)

    def run(self) -> str | None:
        """The page's report, or None when it sent none before the timeout."""
        handler = lambda *arguments, **keywords: _ResultHandler(  # noqa: E731
            *arguments, directory=str(self.directory), **keywords
        )
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        server.report = None  # type: ignore[attr-defined]
        server.reported = threading.Event()  # type: ignore[attr-defined]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        profile = tempfile.mkdtemp(prefix="btrc-chrome-")
        url = f"http://127.0.0.1:{server.server_address[1]}/{self.page}"
        command = [
            self.chrome,
            "--headless=new",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
            "--disable-background-networking",
            "--disable-component-update",
            "--disable-sync",
            f"--user-data-dir={profile}",
            *self.arguments,
            url,
        ]
        pipes: list[int] = []
        launch: dict[str, Any] = {}
        if self.driver is not None:
            to_chrome, from_chrome = os.pipe(), os.pipe()
            pipes = [*to_chrome, *from_chrome]
            ends = (to_chrome[0], from_chrome[1])

            def descriptors() -> None:
                # Chrome reads commands on 3 and writes on 4; move the ends
                # above 4 first so neither is overwritten by the other.
                high = [fcntl.fcntl(end, fcntl.F_DUPFD, 10) for end in ends]
                os.dup2(high[0], 3)
                os.dup2(high[1], 4)

            command.insert(1, "--remote-debugging-pipe")
            launch = {"preexec_fn": descriptors, "pass_fds": (3, 4)}
        browser = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **launch)
        try:
            if self.driver is not None:
                os.close(to_chrome[0])
                os.close(from_chrome[1])
                pipes = [to_chrome[1], from_chrome[0]]
                devtools = DevTools(to_chrome[1], from_chrome[0])
                devtools.attach()
                self.driver(devtools)
            server.reported.wait(self.timeout)  # type: ignore[attr-defined]
            self.report = server.report  # type: ignore[attr-defined]
        finally:
            browser.terminate()
            try:
                browser.wait(timeout=10)
            except subprocess.TimeoutExpired:
                browser.kill()
                browser.wait(timeout=10)
            for descriptor in pipes:
                with contextlib.suppress(OSError):
                    os.close(descriptor)
            server.shutdown()
            server.server_close()
            shutil.rmtree(profile, ignore_errors=True)
        return self.report


PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>btrc web test</title></head>
<body>
__BODY__
<script>
var btrcLines = [];
var btrcSent = false;
function btrcReport(status, error) {
  if (btrcSent) return;
  btrcSent = true;
  fetch("/result", {method: "POST", body: JSON.stringify({status: status, error: error, output: btrcLines})});
}
window.addEventListener("error", function (event) { btrcReport(-1, "uncaught: " + event.message); });
window.addEventListener("unhandledrejection", function (event) { btrcReport(-1, "rejected: " + event.reason); });
var Module = {
  print: function (text) {
    var exit = /^BTRC_WEB_EXIT (-?[0-9]+)$/.exec(String(text));
    if (exit) { btrcReport(parseInt(exit[1], 10), null); return; }
    var probe = /^BTRC_WEB_PROBE (.*)$/.exec(String(text));
    if (probe && window.btrcProbe) { btrcLines.push("probe " + probe[1] + ": " + window.btrcProbe(probe[1])); return; }
    btrcLines.push(String(text));
  },
  printErr: function (text) {
    btrcLines.push("stderr: " + String(text));
    var exit = /^program exited [(]with status: (-?[0-9]+)[)]/.exec(String(text));
    if (exit) { btrcReport(parseInt(exit[1], 10), null); }
  },
  onExit: function (status) { btrcReport(status, null); },
  onAbort: function (reason) { btrcReport(-1, "abort: " + reason); }
};
</script>
<script src="__SCRIPT__"></script>
</body></html>
"""


MAIN = """
int main() {
	int status = webMain();
	print(f"BTRC_WEB_EXIT {status}");
	return status;
}
"""


@dataclass(frozen=True)
class WebReport:
    """What a Web program's page reported: exit status, output lines, error."""

    status: int
    output: tuple[str, ...]
    error: str | None

    def line(self, prefix: str) -> str:
        """The first output line that starts with `prefix`, without the prefix."""
        for text in self.output:
            if text.startswith(prefix):
                return text[len(prefix) :].strip()
        raise AssertionError(f"no output line starts with {prefix!r}: {list(self.output)}")


@dataclass
class WebProgram:
    """Builds one btrc source for web-wasm32 and runs it in headless Chrome."""

    toolchain: WebToolchain
    directory: Path
    body: str = ""
    timeout: float = 120.0
    link_arguments: tuple[str, ...] = ()

    def environment(self) -> dict[str, str]:
        environment = dict(os.environ)
        environment["BTRC_NATIVE_TARGET"] = "wasm32-unknown-emscripten"
        environment["BTRC_NATIVE_SYSROOT"] = str(self.toolchain.sysroot)
        environment["PATH"] = str(Path(self.toolchain.emcc).parent) + os.pathsep + environment.get("PATH", "")
        return environment

    def compile(self, source: str, name: str = "program") -> tuple[Path, Path]:
        """Transpiles `source`, which defines `int webMain()`: its C file and link plan."""
        self.directory.mkdir(parents=True, exist_ok=True)
        program = self.directory / f"{name}.btrc"
        program.write_text(source + MAIN, encoding="utf-8")
        generated = self.directory / f"{name}.c"
        plan = self.directory / f"{name}.plan.json"
        command = [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            str(program),
            "--target",
            "web-wasm32",
            "-o",
            str(generated),
            "--emit-link-plan",
            str(plan),
        ]
        completed = subprocess.run(
            command, cwd=REPO, env=self.environment(), capture_output=True, text=True, timeout=600, check=False
        )
        assert completed.returncode == 0, completed.stdout + completed.stderr
        return generated, plan

    def link(self, generated: Path, plan: Path, name: str = "program") -> Path:
        """Builds the plan with emcc into `<name>.js` and `<name>.wasm`, and writes the page."""
        output = self.directory / f"{name}.js"
        command = [
            sys.executable,
            "-m",
            "src.runtime.link_plan.native_plan",
            "--plan",
            str(plan),
            "--generated-c",
            str(generated),
            "--output",
            str(output),
            *self.link_arguments,
        ]
        completed = subprocess.run(
            command, cwd=REPO, env=self.environment(), capture_output=True, text=True, timeout=900, check=False
        )
        assert completed.returncode == 0, completed.stdout + completed.stderr
        page = PAGE.replace("__BODY__", self.body).replace("__SCRIPT__", output.name)
        (self.directory / "index.html").write_text(page, encoding="utf-8")
        return output

    def run(self) -> WebReport:
        """Opens the built page in headless Chrome and returns its report."""
        raw = BrowserRun(self.directory, self.toolchain.chrome, timeout=self.timeout).run()
        assert raw is not None, f"the page sent no report within {self.timeout} seconds"
        decoded = json.loads(raw)
        return WebReport(int(decoded["status"]), tuple(decoded["output"]), decoded["error"])

    def build_and_run(self, source: str, name: str = "program") -> WebReport:
        generated, plan = self.compile(source, name)
        self.link(generated, plan, name)
        return self.run()


def run_script(
    toolchain: WebToolchain,
    directory: Path,
    script: str,
    body: str = "",
    timeout: float = 120.0,
    driver: Callable[[DevTools], None] | None = None,
) -> WebReport:
    """Runs an Emscripten script already built into `directory`, for a C probe.

    The program prints ``BTRC_WEB_EXIT <status>`` itself. `driver`, when
    given, drives the page over DevTools while it runs.
    """
    page = PAGE.replace("__BODY__", body).replace("__SCRIPT__", script)
    (directory / "index.html").write_text(page, encoding="utf-8")
    raw = BrowserRun(directory, toolchain.chrome, timeout=timeout, driver=driver).run()
    assert raw is not None, f"the page sent no report within {timeout} seconds"
    decoded = json.loads(raw)
    return WebReport(int(decoded["status"]), tuple(decoded["output"]), decoded["error"])


def main(arguments: list[str]) -> int:
    if not arguments:
        print("usage: python3 -m tests.harness.webgpu_browser <directory> [page] [timeout-seconds]")
        return 2
    toolchain = WebToolchain.find()
    chrome = (
        toolchain.chrome
        if toolchain is not None
        else next((path for path in CHROME_CANDIDATES if Path(path).is_file()), None)
    )
    if chrome is None:
        print("no Chrome found; set BTRC_CHROME")
        return 2
    page = arguments[1] if len(arguments) > 1 else "index.html"
    timeout = float(arguments[2]) if len(arguments) > 2 else 90.0
    report = BrowserRun(Path(arguments[0]), chrome, page=page, timeout=timeout).run()
    if report is None:
        print("TIMEOUT: the page sent no report")
        return 1
    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
