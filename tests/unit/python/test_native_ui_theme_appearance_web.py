"""Library.UI.Theme's Web appearance monitor, run live in headless Chrome.

The test changes only the page's emulated media features, through the
DevTools Protocol's Emulation.setEmulatedMedia, and never the system's
settings. Each change reaches the program as a media query `change` event
that the monitor's poll delivers. The program waits with emscripten_sleep,
so the page links with Asyncify.
"""

import subprocess
import sys
import time
from pathlib import Path

from tests.harness.webgpu_browser import DevTools, WebProgram, WebToolchain

ROOT = Path(__file__).resolve().parents[3]
PROBE = ROOT / "tests/native/gui/theme/web"
COMPILE_TIMEOUT = 600

MANIFEST = """manifest-version = 1
[package]
name = "themeWebProbe"
[[native.bindings]]
module = "Probe"
header = "ThemeWebProbe.h"
language = "c"
standard = "c11"
os = ["web"]
symbols = ["themeProbeWait"]
[[native.sources]]
path = "ThemeWebProbe.c"
language = "c"
standard = "c11"
os = ["web"]
"""

# Asks the test for an emulation by tag; the driver reads window.btrcAsked.
PAGE_BODY = '<script>window.btrcProbe = function (tag) { window.btrcAsked = tag; return "asked"; };</script>'

EMULATIONS = {
    "dark": [
        {"name": "prefers-color-scheme", "value": "dark"},
        {"name": "prefers-contrast", "value": "more"},
        {"name": "prefers-reduced-transparency", "value": "reduce"},
    ],
    "light": [{"name": "prefers-color-scheme", "value": "light"}],
}


def _drive(devtools: DevTools, url: str) -> None:
    """Opens the page emulating light, then applies each emulation the program asks for, once.

    Headless Chrome otherwise reports the host's own scheme, so the first
    reading would depend on the machine.
    """
    devtools.attach()
    devtools.send("Emulation.setEmulatedMedia", {"features": EMULATIONS["light"]})
    devtools.navigate(url)
    applied: set[str] = set()
    deadline = time.monotonic() + 120
    while len(applied) < len(EMULATIONS) and time.monotonic() < deadline:
        asked = devtools.evaluate("window.btrcAsked || ''")
        if asked in EMULATIONS and asked not in applied:
            devtools.send("Emulation.setEmulatedMedia", {"features": EMULATIONS[asked]})
            applied.add(asked)
        time.sleep(0.05)


def _transpile(compiler, program: WebProgram, source: str, request) -> tuple[Path, Path]:
    """The C file and link plan for web-wasm32 from the reference compiler or btrcc."""
    if compiler == "python":
        return program.compile(source, "appearance")
    generated, _ = program.compile(source, "reference")
    btrcc_c = program.directory / "appearance.c"
    btrcc_plan = program.directory / "appearance.plan.json"
    environment = {**program.environment(), "BTRC_HOME": str(ROOT / "src")}
    command = [str(request.getfixturevalue("immutable_btrcc")), "--no-cache", "--target", "web-wasm32"]
    command += ["--emit-link-plan", str(btrcc_plan), "-o", str(btrcc_c), str(program.directory / "reference.btrc")]
    compiled = subprocess.run(
        command, cwd=ROOT, env=environment, capture_output=True, text=True, timeout=COMPILE_TIMEOUT, check=False
    )
    assert compiled.returncode == 0, compiled.stdout + compiled.stderr
    assert btrcc_c.read_text() == generated.read_text(), "btrcc and the reference compiler emit different C"
    return btrcc_c, btrcc_plan


def test_web_appearance_monitor_follows_emulated_media_changes(compiler, tmp_path, request):
    toolchain = WebToolchain.require()
    (tmp_path / "btrc.toml").write_text(MANIFEST)
    for name in ("ThemeWebProbe.h", "ThemeWebProbe.c"):
        (tmp_path / name).write_text((PROBE / name).read_text())
    directory = tmp_path / "src"
    directory.mkdir()
    (directory / "Probe.btrc").write_text("")
    program = WebProgram(
        toolchain,
        directory,
        body=PAGE_BODY,
        link_arguments=("--link-flag", "-sASYNCIFY", "--link-flag", "-sASYNCIFY_STACK_SIZE=262144"),
    )
    generated, plan = _transpile(compiler, program, (PROBE / "ThemeAppearanceWeb.btrc").read_text(), request)
    program.link(generated, plan, "appearance")
    report = program.run(devtools=_drive)
    assert report.status == 0, report
    assert report.line("source") == "CSS media features"
    assert report.line("first").startswith("light"), report
    assert report.line("quiet") == "0", "a poll with no change event delivered a reading"
    dark = report.line("dark ")
    assert dark.startswith("1 dark"), report
    assert "high-contrast" in dark and "reduced-transparency" in dark, report
    assert dark.endswith("theme-dark true"), report
    light = report.line("light ")
    assert light.startswith("2 light"), report
    assert "high-contrast" not in light and "reduced-transparency" not in light, report
    assert light.endswith("theme-dark false"), report
    print(*report.output, sep="\n", file=sys.stderr)
