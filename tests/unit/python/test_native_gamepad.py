"""Library.Hardware.Gamepad through both frontends.

The evdev mapping replays the constructed recordings in tests/fixtures/gamepad.
The Linux provider's own BTRC runs against a scripted stand-in for the input
layer. The GameController provider is driven with snapshot controllers through
its own notification path. The web unit runs under Node against a stand-in
Gamepad API. No test needs a controller attached, and none injects input into
the system.
"""

import json
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder, NativePlanError, TargetToolchain
from tests.harness.runner import TargetEnvironment, TargetRows
from tests.unit.python.native_import_fixtures import apple_environment, apple_native_target
from tests.unit.python.test_network_runtime import _transpile
from tests.unit.python.test_usb_runtime import _compile

ROOT = Path(__file__).resolve().parents[3]
PACKAGE = ROOT / "src" / "stdlib" / "Hardware" / "Gamepad"
NATIVE = ROOT / "tests" / "native" / "gamepad"
FIXTURES = ROOT / "tests" / "fixtures" / "gamepad"
RUN_TIMEOUT = 60
COMPILE_TIMEOUT = 240
BACKENDS = {"linux": "evdev", "darwin": "GameController"}
# The unit each target's link plan must carry, and one it must not.
PROVIDER_UNITS = {
    "linux-x86_64": ("Linux/Evdev.c", "Native/Slots.c"),
    "linux-aarch64": ("Linux/Evdev.c", "Native/Slots.c"),
    "windows-x86_64": ("Windows/XInput.c", "Linux/Evdev.c"),
    "windows-aarch64": ("Windows/XInput.c", "Linux/Evdev.c"),
    "android-aarch64": ("Android/Gamepads.c", "Linux/Evdev.c"),
    "ios-aarch64": ("Apple/GameController.m", "Linux/Evdev.c"),
    "macos-x86_64": ("Apple/GameController.m", "Linux/Evdev.c"),
}


def _build(compiler, source, tmp_path, request, *, sanitized=False):
    generated = tmp_path / f"{source.stem}-{compiler}.c"
    executable = tmp_path / f"{source.stem}-{compiler}"
    _transpile(compiler, source, generated, request)
    c_compiler = "/usr/bin/clang" if sanitized and sys.platform == "darwin" else "clang"
    _compile(c_compiler, generated, executable, sanitized=sanitized)
    return executable


def _run(command, *, sanitized=False):
    # A sanitized Apple binary deadlocks in dyld under the dev shell's SDK variables.
    environment = apple_environment() if sanitized and sys.platform == "darwin" else dict(os.environ)
    for name in ("NIX_CFLAGS_COMPILE", "NIX_LDFLAGS", "MACOSX_DEPLOYMENT_TARGET") if sanitized else ():
        environment.pop(name, None)
    environment["BTRC_GUI_BACKGROUND"] = "1"
    return subprocess.run(command, env=environment, capture_output=True, text=True, timeout=RUN_TIMEOUT)


@pytest.mark.parametrize("sanitized", [False, True])
def test_the_evdev_mapping_replays_every_constructed_recording(compiler, sanitized, tmp_path, request):
    if sys.platform not in BACKENDS:
        pytest.skip("requires macOS and the explicitly built native header reader")
    fixtures = sorted(FIXTURES.glob("*.evdev"))
    assert len(fixtures) >= 18
    for fixture in fixtures:
        header = fixture.read_text().split("\n\n")[0]
        assert "Constructed" in header, f"{fixture.name} must say it was constructed, not captured"
    replay = _build(compiler, NATIVE / "EvdevFixtures.btrc", tmp_path, request, sanitized=sanitized)
    ran = _run([str(replay), *map(str, fixtures)], sanitized=sanitized)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert ran.stdout.splitlines() == [f"ok {fixture}" for fixture in fixtures]
    assert ran.stderr == ""

    # A recording whose expectation is wrong is refused at its line.
    source = (FIXTURES / "xbox-series-xpad.evdev").read_text().splitlines()
    wrong = source.index("want button south 1")
    source[wrong] = "want button east 1"
    mutated = tmp_path / "mutated.evdev"
    mutated.write_text("\n".join(source) + "\n")
    refused = _run([str(replay), str(mutated)], sanitized=sanitized)
    assert refused.returncode == 1, refused.stdout + refused.stderr
    assert f"{mutated}:{wrong + 1}:" in refused.stdout + refused.stderr


def test_the_hub_opens_on_this_host_with_or_without_a_pad(compiler, tmp_path, request):
    if sys.platform not in BACKENDS:
        pytest.skip("requires macOS and the explicitly built native header reader")
    smoke = _build(compiler, NATIVE / "HubSmoke.btrc", tmp_path, request)
    ran = _run([str(smoke)])
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert ran.stdout == f"gamepad hub ok {BACKENDS[sys.platform]}\n"


def _scripted_provider_package(root: Path) -> Path:
    """The Linux provider and its header beside the stand-in input layer, as one package.

    The bindings are the package's own, so a symbol added to Linux/Evdev.h and
    not to the stand-in fails here at link time.
    """
    manifest = tomllib.loads((PACKAGE / "btrc.toml").read_text())
    evdev = next(binding for binding in manifest["native"]["bindings"] if binding["module"] == "Linux.GamepadProvider")
    header = (NATIVE / "evdev_provider" / "FakeEvdev.h").read_text()
    controls = sorted({word.split("(")[0] for word in header.split() if word.startswith("fakeEvdev") and "(" in word})
    borrowed = [f"{name}.node" for name in controls if f"{name}(const char *node" in header]
    for name in ("ProviderScenario.btrc", "FakeEvdev.c", "FakeEvdev.h"):
        shutil.copy(NATIVE / "evdev_provider" / name, root / name)
    shutil.copy(PACKAGE / "Linux" / "Evdev.h", root / "Evdev.h")
    shutil.copy(PACKAGE / "Linux" / "GamepadProvider.btrc", root / "GamepadProvider.btrc")
    (root / "btrc.toml").write_text(
        'manifest-version = 1\n[package]\nname = "evdevProviderScenario"\nexports = []\n\n'
        '[[native.bindings]]\nmodule = "GamepadProvider"\nheader = "Evdev.h"\nlanguage = "c"\nstandard = "c11"\n'
        f"symbols = {json.dumps(evdev['symbols'])}\n"
        f"read-only-borrows = {json.dumps(evdev['read-only-borrows'])}\n\n"
        '[[native.bindings]]\nmodule = "ProviderScenario"\nheader = "FakeEvdev.h"\nlanguage = "c"\nstandard = "c11"\n'
        f"symbols = {json.dumps(controls)}\nread-only-borrows = {json.dumps(borrowed)}\n\n"
        '[[native.sources]]\npath = "FakeEvdev.c"\nmodules = ["GamepadProvider"]\nlanguage = "c"\nstandard = "c11"\n'
    )
    return root / "ProviderScenario.btrc"


@pytest.mark.parametrize("sanitized", [False, True])
def test_the_linux_provider_runs_against_a_scripted_input_layer(compiler, sanitized, tmp_path, request, monkeypatch):
    apple_native_target(monkeypatch)
    package = tmp_path / "scenario"
    package.mkdir()
    scenario = _build(compiler, _scripted_provider_package(package), tmp_path, request, sanitized=sanitized)
    ran = _run([str(scenario)], sanitized=sanitized)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert ran.stdout == "evdev provider ok\n"
    assert ran.stderr == ""


@pytest.mark.parametrize("sanitized", [False, True])
def test_gamecontroller_reports_snapshot_controllers(compiler, sanitized, tmp_path, request, monkeypatch):
    apple_native_target(monkeypatch)
    live = _build(compiler, NATIVE / "macos" / "GameControllerLive.btrc", tmp_path, request, sanitized=sanitized)
    ran = _run([str(live)], sanitized=sanitized)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert ran.stdout == "gamepad live ok\n"


@pytest.mark.parametrize("target", sorted(PROVIDER_UNITS))
def test_each_target_selects_and_links_its_own_provider(target, compiler, tmp_path, request):
    row = TargetRows.row(target)
    try:
        toolchain = TargetToolchain(row)
    except NativePlanError as error:
        if row.sysroot_kind == "ndk":
            pytest.skip(f"{row.label} is NDK-bound: {error}")
        if row.sysroot_kind == "xcrun":
            pytest.skip(f"{row.label} is Mac-bound: {error}")
        raise
    generated, plan = tmp_path / "program.c", tmp_path / "plan.json"
    with TargetEnvironment(row, toolchain, tmp_path / "env").applied():
        environment = {**os.environ, "BTRC_CACHE_DIR": str(tmp_path / "cache"), "BTRC_HOME": str(ROOT / "src")}
        options = ["--strict-imports", "--target", target, "--emit-link-plan", str(plan), "--no-cache"]
        source = str(NATIVE / "HubSmoke.btrc")
        if compiler == "python":
            command = [sys.executable, "-m", "src.compiler.python.main", source, *options, "-o", str(generated)]
        else:
            command = [str(request.getfixturevalue("immutable_btrcc")), *options, "-o", str(generated), source]
        transpiled = subprocess.run(
            command, cwd=ROOT, env=environment, capture_output=True, text=True, timeout=COMPILE_TIMEOUT
        )
        assert transpiled.returncode == 0, transpiled.stderr
        selected, foreign = PROVIDER_UNITS[target]
        assert f"Hardware/Gamepad/{selected}" in plan.read_text()
        assert f"Hardware/Gamepad/{foreign}" not in plan.read_text()
        suffix = ".exe" if row.operating_system == "windows" else ""
        NativePlanBuilder().build(plan_path=plan, generated_c=generated, output=tmp_path / f"program{suffix}")
    assert (tmp_path / f"program{suffix}").stat().st_size > 0


def test_the_web_unit_reads_a_stand_in_gamepad_api_under_node(tmp_path):
    row = TargetRows.row("web-wasm32")
    try:
        emcc = TargetToolchain(row).drivers["cc"][0]
    except NativePlanError as error:
        pytest.skip(f"{row.label} is Emscripten-bound: {error}")
    environment = {**os.environ, "EM_CACHE": os.environ.get("EM_CACHE", str(tmp_path / "emscripten-cache"))}

    def run(command):
        ran = subprocess.run(command, env=environment, capture_output=True, text=True, timeout=600)
        assert ran.returncode == 0, ran.stdout + ran.stderr
        return ran.stdout

    strict = ["-std=c11", "-pedantic-errors", "-Wall", "-Wextra", "-Werror", "-O2", "-c"]
    objects = []
    for unit in ("Web/WebGamepad.c", "Native/Slots.c"):
        objects.append(tmp_path / (Path(unit).stem + ".o"))
        run([emcc, *strict, PACKAGE / unit, "-o", objects[-1]])
    harness = tmp_path / "harness.js"
    run(
        [emcc, "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-O1", f"-I{PACKAGE}"]
        + [NATIVE / "web" / "WebGamepadHarness.c", *objects]
        + ["--pre-js", NATIVE / "web" / "FakeNavigator.js", "-o", harness]
    )
    node = shutil.which("node") or run([str(Path(emcc).with_name("em-config")), "NODE_JS"]).strip()
    assert run([node, harness]) == "web gamepad ok\n"
