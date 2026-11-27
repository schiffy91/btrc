"""The error-return runtime, driven by a hand-written C fixture built with BTRC_ERROR_RETURN.

Step 5 of docs/design/error-return-exceptions.md adds this runtime beside the
setjmp one: lowering does not use it yet, so the fixture calls the helpers the
way generated code will.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from src.compiler.python.runtime.catalog import RuntimeHelperCatalog
from tests.harness.c_toolchains import HOST_C_COMPILERS

ROOTS = {
    "__btrc_safe_calloc",
    "__btrc_error_raise",
    "__btrc_error_caught",
    "__btrc_error_unhandled",
    "__btrc_error_guard",
    "__btrc_arc_hook_guard",
    "__btrc_error_reraise",
    "__btrc_arc_retain",
    "__btrc_arc_try_retain",
    "__btrc_arc_try_retain_edge",
    "__btrc_arc_try_adopt_edge",
    "__btrc_arc_try_replace_edge",
    "__btrc_arc_unlink_edge",
    "__btrc_arc_release",
    "__btrc_arc_release_edge",
    "__btrc_arc_destroy_slot",
    "__btrc_flush_cycles",
    "__btrc_thread_spawn",
    "__btrc_thread_join",
    "__btrc_thread_free",
    "__btrc_native_thread_invoke",
}
FIXTURE = Path(__file__).with_name("fixtures") / "error_return_runtime.c"
MARKER = "/* BTRC_RUNTIME_HELPERS */"
FATAL = "Unhandled exception: "

# mode: (exit status, stdout, stderr)
EXPECTED = {
    "state": (0, "PASS\n", ""),
    "retains": (0, "PASS\n", ""),
    "plain": (1, "", f"{FATAL}cannot retain destroying managed object\n"),
    "hook": (1, "", f"{FATAL}hook failure\n"),
    "destroy": (1, "", f"{FATAL}destroy failure\n"),
    "delete": (0, "PASS\n", ""),
    "parked": (0, "PASS\n", ""),
    "thread": (0, "PASS\n", ""),
    "foreign": (0, "PASS\n", ""),
    "unhandled": (1, "", f"{FATAL}nobody caught this\n"),
}

NO_C11_RUNTIME = not HOST_C_COMPILERS or sys.platform == "win32"


def source() -> str:
    runtime = "\n\n".join(helper.c_source for helper in RuntimeHelperCatalog().definitions_for(ROOTS))
    fixture = FIXTURE.read_text()
    assert fixture.count(MARKER) == 1
    return fixture.replace(MARKER, runtime)


@pytest.fixture(scope="module", params=HOST_C_COMPILERS)
def runtime_binary(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("error-return-runtime")
    path = directory / "error_return_runtime.c"
    path.write_text(source())
    binary = directory / "error_return_runtime"
    built = subprocess.run(
        [
            request.param,
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-O2",
            str(path),
            "-pthread",
            "-o",
            str(binary),
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert built.returncode == 0, built.stderr
    return binary


@pytest.mark.skipif(NO_C11_RUNTIME, reason="requires POSIX C11 runtime")
@pytest.mark.parametrize("mode", sorted(EXPECTED))
def test_error_return_runtime_contract(runtime_binary: Path, mode: str) -> None:
    result = subprocess.run([str(runtime_binary), mode], capture_output=True, text=True, timeout=60)

    assert (result.returncode, result.stdout, result.stderr) == EXPECTED[mode]
