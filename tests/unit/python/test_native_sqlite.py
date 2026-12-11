"""Library.Data.SQLite through both frontends.

The conformance program in tests/native/sqlite runs on the SQLite its host
uses: the system library on macOS and the bundled amalgamation on Linux. On
macOS it also runs with the bundled amalgamation linked in place of the system
library, so both are held to the same cases. Every other target is transpiled
and linked, never run. The web units are compiled with emcc and run under Node
through a C harness, because the BTRC program cannot be built for the web on a
machine that is not the web runner.
"""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from src.compiler.python.frontend.packages import PackageTarget
from src.runtime.link_plan.native_plan import NativePlanBuilder, NativePlanError, TargetToolchain
from tests.harness.runner import TargetEnvironment, TargetRows

ROOT = Path(__file__).resolve().parents[3]
PACKAGE = ROOT / "src" / "stdlib" / "Data" / "SQLite"
NATIVE = ROOT / "tests" / "native" / "sqlite"
PROGRAM = NATIVE / "SQLiteConformance.btrc"
RUN_TIMEOUT = 120
COMPILE_TIMEOUT = 600
# The version and source id of the vendored amalgamation (src/stdlib/Data/SQLite/README.md).
BUNDLED_VERSION = "3.53.3"
BUNDLED_SOURCE_ID = b"2026-06-26 20:14:12 d4c0e51e4aeb96955b99185ab9cde75c339e2c29c3f3f12428d364a10d782c62"
PASSES = [
    "PASS: every bind and column type",
    "PASS: every error path",
    "PASS: transactions commit and roll back",
    "PASS: a second connection reads on another thread while a writer commits",
    "PASS: a Lightroom catalog written, reopened read-only and joined",
]
STRICT = ("-std=c11", "-pedantic-errors", "-Wall", "-Wextra", "-Werror")
SANITIZE = ("-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-g")
# The dev shell's SDK and linker variables point Apple's clang at Nix's SQLite
# and make a sanitized binary deadlock in dyld.
SHELL_VARIABLES = ("DEVELOPER_DIR", "SDKROOT", "NIX_CFLAGS_COMPILE", "NIX_LDFLAGS", "MACOSX_DEPLOYMENT_TARGET")
UNITS = {
    "system": {"Apple/SystemSQLite.c"},
    "winsqlite3": {"Windows/WinSQLite.c"},
    "bundled": {"Bundled/Amalgamation.c", "Bundled/BundledSQLite.c"},
}
TARGETS = {
    "macos-aarch64": "system",
    "macos-x86_64": "system",
    "ios-aarch64": "system",
    "ios-aarch64-simulator": "system",
    "windows-x86_64": "winsqlite3",
    "windows-aarch64": "winsqlite3",
    "linux-x86_64": "bundled",
    "linux-aarch64": "bundled",
    "android-aarch64": "bundled",
    "android-x86_64": "bundled",
}


def _host() -> str:
    if sys.platform not in ("darwin", "linux") or not os.environ.get("BTRC_NATIVE_HEADER_READER"):
        pytest.skip("requires macOS and the explicitly built native header reader")
    target = PackageTarget.parse(None)
    return f"{target.operating_system}-{target.architecture}"


def _system_environment() -> dict[str, str]:
    return {name: value for name, value in os.environ.items() if name not in SHELL_VARIABLES}


def _system_clang(command, **options):
    """Run a compile or link with Apple's clang against the SDK's own SQLite."""
    options = dict(options)
    options["env"] = _system_environment()
    return subprocess.run(["/usr/bin/clang", *command[1:]], **options)


def _toolchain(target: str):
    row = TargetRows.row(target)
    try:
        return row, TargetToolchain(row)
    except NativePlanError as error:
        if row.sysroot_kind == "ndk":
            pytest.skip(f"{row.label} is NDK-bound: {error}")
        if row.sysroot_kind == "xcrun":
            pytest.skip(f"{row.label} is Mac-bound: {error}")
        raise


def _build(compiler, target, directory, request, *, sanitized=False, compile_flags=(), link_flags=()) -> Path:
    """Transpile the conformance program for `target` and build it through its link plan."""
    row, toolchain = _toolchain(target)
    generated, plan = directory / "program.c", directory / "plan.json"
    executable = directory / ("program.exe" if row.operating_system == "windows" else "program")
    with TargetEnvironment(row, toolchain, directory / "environment").applied():
        environment = {**os.environ, "BTRC_CACHE_DIR": str(directory / "cache"), "BTRC_HOME": str(ROOT / "src")}
        options = ["--strict-imports", "--target", target, "--emit-link-plan", str(plan), "--no-cache"]
        if compiler == "python":
            command = [sys.executable, "-m", "src.compiler.python.main", str(PROGRAM), *options, "-o", str(generated)]
        else:
            command = [str(request.getfixturevalue("immutable_btrcc")), *options, "-o", str(generated), str(PROGRAM)]
        transpiled = subprocess.run(
            command, cwd=ROOT, env=environment, capture_output=True, text=True, timeout=COMPILE_TIMEOUT
        )
        assert transpiled.returncode == 0, transpiled.stderr
        assert transpiled.stderr == "", transpiled.stderr
        units = {
            Path(unit["path"]).relative_to(PACKAGE).as_posix()
            for unit in json.loads(plan.read_text())["units"]
            if Path(unit["path"]).is_relative_to(PACKAGE)
        }
        assert units == UNITS[TARGETS[target]]
        sanitizer = SANITIZE if sanitized else ()
        host_apple = sys.platform == "darwin" and row.operating_system == "macos" and target == _host()
        builder = NativePlanBuilder(runner=_system_clang) if host_apple else NativePlanBuilder()
        builder.build(
            plan_path=plan,
            generated_c=generated,
            output=executable,
            cc="/usr/bin/clang" if host_apple else None,
            compile_flags=(*sanitizer, *compile_flags),
            link_flags=(*sanitizer, *link_flags),
        )
    return executable


def _run(program: Path) -> list[str]:
    ran = subprocess.run([str(program)], env=_system_environment(), capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert ran.stderr == "", ran.stderr
    return ran.stdout.splitlines()


@pytest.mark.parametrize("sanitized", [False, True])
def test_every_case_passes_on_the_sqlite_this_host_uses(compiler, sanitized, tmp_path, request):
    host = _host()
    program = _build(compiler, host, tmp_path, request, sanitized=sanitized)
    lines = _run(program)
    assert lines[:-1] == PASSES
    if host.startswith("macos-"):
        assert re.fullmatch(r"library=3\.\d+\.\d+ bundled=false", lines[-1]), lines[-1]
        linked = subprocess.run(
            ["/usr/bin/otool", "-L", str(program)], capture_output=True, text=True, check=True, timeout=RUN_TIMEOUT
        )
        assert "/usr/lib/libsqlite3.dylib" in linked.stdout
    else:
        assert lines[-1] == f"library={BUNDLED_VERSION} bundled=true"


@pytest.fixture(scope="module")
def sanitized_amalgamation(tmp_path_factory) -> Path:
    """The vendored amalgamation as one sanitized object, compiled as the stdlib compiles it."""
    compiled = tmp_path_factory.mktemp("amalgamation") / "amalgamation.o"
    command = ["/usr/bin/clang", *STRICT, "-O1", *SANITIZE, "-c", str(PACKAGE / "Bundled/Amalgamation.c")]
    ran = subprocess.run(
        [*command, "-o", str(compiled)],
        env=_system_environment(),
        capture_output=True,
        text=True,
        timeout=COMPILE_TIMEOUT,
    )
    assert ran.returncode == 0 and ran.stderr == "", ran.stderr
    return compiled


def test_every_case_passes_on_the_bundled_sqlite_in_place_of_the_system_library(compiler, tmp_path, request):
    """macOS can run the amalgamation the Linux, Android and web targets ship.

    The object is named before `-lsqlite3` on the link line, so every SQLite
    symbol resolves to it and the system library is not loaded for them.
    """
    host = _host()
    if not host.startswith("macos-"):
        pytest.skip("requires macOS and the explicitly built native header reader")
    amalgamation = request.getfixturevalue("sanitized_amalgamation")
    program = _build(
        compiler,
        host,
        tmp_path,
        request,
        sanitized=True,
        compile_flags=("-DBTRC_SQLITE_TEST_LINKS_BUNDLED",),
        link_flags=(str(amalgamation),),
    )
    undefined = subprocess.run(
        ["/usr/bin/nm", "-u", str(program)], capture_output=True, text=True, check=True, timeout=RUN_TIMEOUT
    )
    assert "sqlite3" not in undefined.stdout
    assert _run(program) == [*PASSES, f"library={BUNDLED_VERSION} bundled=true"]


@pytest.mark.parametrize("target", sorted(TARGETS))
def test_each_target_links_the_sqlite_its_system_has(target, compiler, tmp_path, request):
    _host()
    program = _build(compiler, target, tmp_path, request)
    image = program.read_bytes()
    if TARGETS[target] == "bundled":
        assert BUNDLED_SOURCE_ID in image
    elif TARGETS[target] == "winsqlite3":
        assert "winsqlite3.dll".encode("utf-16-le") in image
        assert BUNDLED_SOURCE_ID not in image
    else:
        assert b"/usr/lib/libsqlite3.dylib" in image
        assert BUNDLED_SOURCE_ID not in image


def test_the_web_units_pass_under_node(tmp_path):
    row = TargetRows.row("web-wasm32")
    try:
        emcc = TargetToolchain(row).drivers["cc"][0]
    except NativePlanError as error:
        pytest.skip(f"{row.label} is Emscripten-bound: {error}")
    environment = {**os.environ, "EM_CACHE": os.environ.get("EM_CACHE", str(tmp_path / "emscripten-cache"))}

    def run(command):
        ran = subprocess.run(command, env=environment, capture_output=True, text=True, timeout=COMPILE_TIMEOUT)
        assert ran.returncode == 0, ran.stdout + ran.stderr
        return ran

    objects = []
    for unit in sorted(UNITS["bundled"]):
        objects.append(tmp_path / (Path(unit).stem + ".o"))
        compiled = run([emcc, *STRICT, "-O2", "-c", PACKAGE / unit, "-o", objects[-1]])
        assert compiled.stderr == "", compiled.stderr
    harness = tmp_path / "harness.js"
    run([emcc, *STRICT, "-O1", f"-I{PACKAGE}", NATIVE / "web" / "WebSQLiteHarness.c", *objects, "-o", harness])
    node = shutil.which("node") or run([str(Path(emcc).with_name("em-config")), "NODE_JS"]).stdout.strip()
    assert run([node, harness]).stdout == f"web sqlite ok {BUNDLED_VERSION}\n"
