"""The Android shim's UTF-8 and UTF-16 conversion round-trips emoji and non-BMP text, on every host C compiler."""

import os
import subprocess
from pathlib import Path

import pytest

from tests.harness.toolchains import C_COMPILE_TIMEOUT, HOST_C_COMPILERS, TOOL_TIMEOUT

ROOT = Path(__file__).resolve().parents[3]


@pytest.mark.skipif(not HOST_C_COMPILERS, reason="requires a strict C11 compiler")
@pytest.mark.parametrize("compiler", HOST_C_COMPILERS)
def test_java_text_round_trips_through_utf16(compiler, tmp_path):
    program = tmp_path / "java-text"
    subprocess.run(
        [compiler, "-std=c11", "-pedantic-errors", "-Wall", "-Wextra", "-Werror", "-Wconversion", "-g"]
        + (["-fsanitize=address,undefined", "-fno-omit-frame-pointer"] if os.uname().sysname == "Linux" else [])
        + [ROOT / "tests/native/gui/android/JavaText.c", "-o", program],
        check=True,
        timeout=C_COMPILE_TIMEOUT,
    )
    result = subprocess.run([program], capture_output=True, text=True, timeout=TOOL_TIMEOUT)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "PASS Android Java text conversion\n"
