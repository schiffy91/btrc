"""Both compilers name a local that shadows another the same way.

A shadowing local takes a numbered C name. The number comes from the same
counter as the call temporaries of its initializer, so the two compilers
must take it at the same point, and a deeper shadow must not reuse the C
name of a local it hides.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.harness.toolchains import HOST_C_COMPILERS
from tests.unit.btrc.dual_frontend_harness import REPO

PROGRAM = """
float peak(float a, float b) { return a > b ? a : b; }

float scan(Array<float> input, int frames) {
    float s1 = 0.0f;
    float s2 = 0.0f;
    float best = 0.0f;
    for (int c = 0; c < 2; c++) {
        int base = c * frames;
        float s2 = (base + 1 < frames) ? input[base + 1] : 0.0f;
        float s1 = (base < frames) ? input[base] : 0.0f;
        for (int k = 0; k < 2; k++) {
            float s1 = peak(s2, input[k]);
            best = peak(best, s1);
        }
        best = peak(best, peak(s1, s2));
    }
    for (int c = 0; c < frames; c++) {
        float s2 = input[c];
        best = peak(best, s2);
    }
    return best + s1 + s2;
}

int count(Vector<int> values) {
    int value = 0;
    int total = 0;
    for item in values {
        int total = item + values.length;
        value = value + total;
    }
    try {
        int total = values[99];
        value = total;
    } catch (string total) {
        value = value + total.length;
    }
    var twice = (int total) => {
        int value = total * 2;
        return value;
    };
    return value + total + twice(value);
}

int main() {
    Array<float> input = Array(4);
    input[0] = 1.0f;
    input[1] = 3.0f;
    Vector<int> values = [1, 2];
    if (scan(input, 4) != 3.0f) { return 1; }
    return count(values) > 0 ? 0 : 2;
}
"""


def test_shadowing_locals_and_their_temporaries_get_the_same_c_names(
    semantic_btrcc: Path, tmp_path: Path
) -> None:
    program = tmp_path / "Shadowing.btrc"
    program.write_text(PROGRAM)
    reference_c = tmp_path / "reference.c"
    environment = {**os.environ, "BTRC_CACHE_DIR": str(tmp_path / "cache")}
    reference = subprocess.run(
        [sys.executable, "-m", "src.compiler.python.main", "--no-cache", str(program), "-o", str(reference_c)],
        cwd=REPO,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert reference.returncode == 0, reference.stderr
    selfhost = subprocess.run(
        [str(semantic_btrcc), str(program)],
        cwd=REPO,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert selfhost.returncode == 0, selfhost.stderr
    text = reference_c.read_text()
    assert selfhost.stdout == text
    # The innermost `s1` hides the loop's `s1`, which hides the function's.
    assert text.count("float s1 = ") == 1
    if not HOST_C_COMPILERS:
        pytest.skip("needs a C compiler")
    executable = tmp_path / "shadowing"
    built = subprocess.run(
        [
            HOST_C_COMPILERS[0],
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-Wshadow",
            "-O2",
            str(reference_c),
            "-o",
            str(executable),
            "-lm",
            "-lpthread",
        ],
        cwd=REPO,
        check=False,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert built.returncode == 0, built.stderr
    assert subprocess.run([str(executable)], check=False, timeout=30).returncode == 0
