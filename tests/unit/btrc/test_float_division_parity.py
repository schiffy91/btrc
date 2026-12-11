"""Floating `/` is plain IEEE division in both compilers.

A zero floating divisor gives an infinity or a NaN, so the quotient needs no
check and realtime code may use it. Integer `/` and every `%` keep the check
that exits on a zero divisor, so realtime code still rejects them.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.harness.toolchains import HOST_C_COMPILERS
from tests.unit.btrc.diagnostic_harness import diagnostic_identity
from tests.unit.btrc.dual_frontend_harness import REPO

PROGRAM = """
@realtime float ratio(float a, float b) { return a / b; }

@realtime double halve(double a, int b) { return a / b; }

@realtime void scale(float* samples, int count, float divisor) {
    for (int index = 0; index < count; index++) {
        samples[index] /= divisor;
    }
}

double mean(double total, int count) { return total / count; }

int main() {
    float zero = 0.0f;
    float block[2] = {1.0f, -1.0f};
    scale(block, 2, zero);
    float up = ratio(1.0f, zero);
    float undefined = ratio(zero, zero);
    if (!(up > 3.0e38f) || undefined == undefined || !(block[1] < -3.0e38f)) { return 1; }
    if (!(halve(1.0, 0) > 1.0e300)) { return 2; }
    double none = mean(0.0, 0);
    return none == none ? 3 : 0;
}
"""

REFUSED = {
    "integer-divide": (
        "@realtime int share(int total, int parts) { return total / parts; }\n"
        "int main() { return share(4, 2) == 2 ? 0 : 1; }\n",
        "checked '/' operator",
    ),
    "integer-divide-assign": (
        "@realtime int share(int total, int parts) { total /= parts; return total; }\n"
        "int main() { return share(4, 2) == 2 ? 0 : 1; }\n",
        "checked '/' operator",
    ),
    "integer-modulo": (
        "@realtime int wrap(int index, int size) { return index % size; }\n"
        "int main() { return wrap(5, 4) == 1 ? 0 : 1; }\n",
        "checked '%' operator",
    ),
    "integer-modulo-assign": (
        "@realtime int wrap(int index, int size) { index %= size; return index; }\n"
        "int main() { return wrap(5, 4) == 1 ? 0 : 1; }\n",
        "checked '%' operator",
    ),
    "float-modulo": (
        "@realtime float wrap(float phase, float size) { return phase % size; }\n"
        "int main() { return wrap(1.5f, 1.0f) > 0.0f ? 0 : 1; }\n",
        "checked '%' operator",
    ),
}


def _compile_pair(
    semantic_btrcc: Path, tmp_path: Path, source: str
) -> tuple[subprocess.CompletedProcess[str], Path, subprocess.CompletedProcess[str]]:
    program = tmp_path / "program.btrc"
    reference_c = tmp_path / "reference.c"
    program.write_text(source)
    environment = {**os.environ, "BTRC_CACHE_DIR": str(tmp_path / "cache")}
    reference = subprocess.run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            "--no-stdlib",
            "--no-cache",
            str(program),
            "-o",
            str(reference_c),
        ],
        cwd=REPO,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )
    selfhost = subprocess.run(
        [str(semantic_btrcc), "--no-stdlib", str(program)],
        cwd=REPO,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    return reference, reference_c, selfhost


def test_float_division_is_plain_c_and_divides_by_zero_to_inf(semantic_btrcc: Path, tmp_path: Path) -> None:
    reference, reference_c, selfhost = _compile_pair(semantic_btrcc, tmp_path, PROGRAM)
    assert reference.returncode == 0, reference.stderr
    assert selfhost.returncode == 0, selfhost.stderr
    text = reference_c.read_text()
    assert selfhost.stdout == text
    assert "__btrc_div" not in text
    assert "return (a / b);" in text
    if not HOST_C_COMPILERS:
        pytest.skip("needs a C compiler")
    for compiler in HOST_C_COMPILERS:
        executable = tmp_path / f"division-{Path(compiler).name}"
        built = subprocess.run(
            [
                compiler,
                "-std=c11",
                "-pedantic-errors",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-O2",
                str(reference_c),
                "-o",
                str(executable),
                "-lm",
            ],
            cwd=REPO,
            check=False,
            capture_output=True,
            text=True,
            timeout=90,
        )
        assert built.returncode == 0, built.stderr
        ran = subprocess.run([str(executable)], check=False, capture_output=True, text=True, timeout=30)
        assert ran.returncode == 0, ran.stderr
        assert ran.stderr == ""


@pytest.mark.parametrize("name", sorted(REFUSED))
def test_checked_division_stays_refused_in_realtime_code(semantic_btrcc: Path, tmp_path: Path, name: str) -> None:
    source, operation = REFUSED[name]
    reference, _reference_c, selfhost = _compile_pair(semantic_btrcc, tmp_path, source)
    assert reference.returncode == 1
    assert selfhost.returncode == 1
    reference_identity = diagnostic_identity(reference.stderr)
    assert operation in reference.stderr
    assert diagnostic_identity(selfhost.stderr) == reference_identity
