"""Bounds-check versioning, accessor pin elision and proven ``restrict``.

Stage 5 gives a counted innermost loop whose checked element accesses
provably stay in range a copy with direct accesses, selected by one test
before the loop, and keeps the original loop for when the test fails. Both
compilers must emit the same C, and the program must behave exactly as it
did with every access checked: an out-of-range index raises the same error
at the same iteration. Each refused shape (a call that may reassign or grow
the collection, a receiver or bound the loop changes, a global bound, a
handler in the body, an index that is not the induction plus invariants)
keeps only the checked loop.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from tests.harness.toolchains import (
    configured_c_compiler,
    host_c_compiler,
    sanitizer_clang,
)

REPO = Path(__file__).resolve().parents[3]
CC = configured_c_compiler()
STRICT = ["-std=c11", "-pedantic-errors", "-Wall", "-Wextra", "-Werror", "-O2"]

pytestmark = pytest.mark.skipif(host_c_compiler() is None, reason="needs a C compiler")

PROGRAM = """\
class Ring {
	public Vector<float> data = [];

	public Ring(int n) {
		for (int i = 0; i < n; i++) { self.data.push(0.0f); }
	}

	public void grow() { self.data.push(9.0f); }

	public void swapData(Vector<float> other) { self.data = other; }
}

class Track {
	public Ring ring;
	public int frames;

	public Track(int n) {
		self.ring = Ring(n);
		self.frames = n;
	}

	public void fill(float v) {
		for (int i = 0; i < self.frames; i++) { self.ring.data[i] = v + (float)i; }
	}
}

int written = 0;
int limit = 3;

float half(float v) { return v * 0.5f; }

void fillPast(Array<int> xs, int n) {
	for (int i = 0; i < n; i++) {
		xs[i] = i + 1;
		written = written + 1;
	}
}

void shiftRead(Array<int> src, Array<int> dst, int offset, int n) {
	for (int f = 0; f < n; f++) { dst[f] = src[f + offset] * 2; }
}

void scale(Array<float> output, Array<float> input, float w, int n) {
	for (int i = 0; i < n; i++) { output[i] = input[i] * w; }
}

void growWhileWriting(Ring ring, int n) {
	for (int i = 0; i < n; i++) {
		ring.data[i] = (float)i;
		if (i == 1) { ring.grow(); }
	}
}

void swapWhileWriting(Ring ring, Vector<float> other, int n) {
	for (int i = 0; i < n; i++) {
		ring.data[i] = 1.0f;
		if (i == 0) { ring.swapData(other); }
	}
}

void reassignInside(Ring ring, Ring other, int n) {
	Vector<float> target = ring.data;
	for (int i = 0; i < n; i++) {
		target[i] = 3.0f;
		if (i == 0) { target = other.data; }
	}
}

int sumBefore(Array<int> xs, int n) {
	int total = 0;
	for (int i = 0; i < n; i++) { total = total + xs[i - 1]; }
	return total;
}

int stride(Array<int> xs, int n) {
	int total = 0;
	for (int i = 0; i < n; i++) { total = total + xs[i * 2]; }
	return total;
}

int shrinkingBound(Array<int> xs, int n) {
	int total = 0;
	int bound = n;
	for (int i = 0; i < bound; i++) {
		total = total + xs[i];
		bound = bound - 1;
	}
	return total;
}

int globalBound(Array<int> xs) {
	int total = 0;
	for (int i = 0; i < limit; i++) { total = total + xs[i]; }
	return total;
}

int caught(Array<int> xs, int n) {
	int total = 0;
	for (int i = 0; i < n; i++) {
		try {
			total = total + xs[i];
		} catch (string e) {
			total = total - 1000;
		}
	}
	return total;
}

int nested(Array<int> xs, int rows, int cols) {
	int total = 0;
	for (int r = 0; r < rows; r++) {
		int base = r * cols;
		for (int c = 0; c < cols; c++) { total = total + xs[base + c]; }
	}
	return total;
}

float callsInside(Array<float> xs, int n) {
	float total = 0.0f;
	for (int i = 0; i < n; i++) { total = total + half(xs[i]); }
	return total;
}

float flushTiny(float x) {
	uint bits = floatBitsToUint(x);
	return (bits & 2147483647u) < 8388608u ? 0.0f : x;
}

void sanitize(Array<float> xs, int n) {
	for (int i = 0; i < n; i++) { xs[i] = flushTiny(xs[i]); }
}

int main() {
	Array<int> xs = Array(4);
	try {
		fillPast(xs, 6);
	} catch (string e) {
		print(f"fillPast: {e} written={written} last={xs[3]}");
	}
	Array<int> dst = Array(4);
	shiftRead(xs, dst, 0, 4);
	print(f"shift0 {dst[0]} {dst[3]}");
	try {
		shiftRead(xs, dst, 1, 4);
	} catch (string e) {
		print(f"shift1: {e} dst2={dst[2]} dst3={dst[3]}");
	}
	Array<float> a = Array(8);
	for (int i = 0; i < 8; i++) { a[i] = (float)i; }
	scale(a, a, 2.0f, 8);
	Array<float> b = Array(8);
	scale(b, a, 0.5f, 8);
	print(f"scale {a[7]} {b[7]}");
	var ring = Ring(3);
	growWhileWriting(ring, 4);
	print(f"grow {ring.data.length} {ring.data[3]}");
	var spare = Ring(1);
	try {
		swapWhileWriting(ring, spare.data, 3);
	} catch (string e) {
		print(f"swap: {e} {ring.data.length}");
	}
	var other = Ring(1);
	try {
		reassignInside(Ring(3), other, 3);
	} catch (string e) {
		print(f"reassign: {e} {other.data[0]}");
	}
	try {
		print(f"{sumBefore(xs, 2)}");
	} catch (string e) {
		print(f"before: {e}");
	}
	try {
		print(f"{stride(xs, 3)}");
	} catch (string e) {
		print(f"stride: {e}");
	}
	print(f"shrinking {shrinkingBound(xs, 4)} global {globalBound(xs)} caught {caught(xs, 6)}");
	Array<int> grid = Array(6);
	for (int i = 0; i < 6; i++) { grid[i] = i; }
	print(f"nested {nested(grid, 2, 3)} calls {callsInside(a, 8)}");
	Array<float> samples = Array(3);
	samples[0] = 1.0e-40f;
	samples[1] = 2.0f;
	samples[2] = -3.0f;
	sanitize(samples, 3);
	print(f"sanitize {samples[0]} {samples[1]} {samples[2]}");
	var track = Track(5);
	track.fill(1.0f);
	print(f"track {track.ring.data[4]}");
	return 0;
}
"""

# What the program printed with every access checked (before this pass).
EXPECTED = """\
fillPast: Array index out of bounds: 4 (length=4) written=4 last=4
shift0 2 8
shift1: Array index out of bounds: 4 (length=4) dst2=8 dst3=8
scale 14.000000 7.000000
grow 4 3.000000
swap: Vector index out of bounds: 1 (length=1) 1
reassign: Vector index out of bounds: 1 (length=1) 0.000000
before: Array index out of bounds: -1 (length=4)
stride: Array index out of bounds: 4 (length=4)
shrinking 3 global 6 caught -1990
nested 15 calls 28.000000
sanitize 0.000000 2.000000 -3.000000
track 5.000000
"""

# Function -> (versioned, restrict).
VERSIONED = {
    "Track_fill": (True, True),
    "fillPast": (True, True),
    "shiftRead": (True, True),
    "scale": (True, True),
    "sumBefore": (True, True),
    "nested": (True, True),
    # A call the copy keeps can read or write any buffer.
    "callsInside": (True, False),
    # A scalar GPU builtin such as floatBitsToUint writes no field, so the
    # call to `flushTiny` keeps the loop versioned; `flushTiny` itself is a
    # call the restrict proof does not admit.
    "sanitize": (True, False),
    # `grow` reallocates the vector's data; `swapData` replaces the field.
    "growWhileWriting": (False, False),
    "swapWhileWriting": (False, False),
    # The loop rebinds its receiver.
    "reassignInside": (False, False),
    # `i * 2` is not the induction plus invariants.
    "stride": (False, False),
    # The loop changes its bound; a global bound may change in any call.
    "shrinkingBound": (False, False),
    "globalBound": (False, False),
    # A handler in the body.
    "caught": (False, False),
}


def _run(command: list[str], **kwargs) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command, cwd=REPO, capture_output=True, text=True, timeout=600, **kwargs
    )


def _function(c_source: str, name: str) -> str:
    match = re.search(
        rf"^\w[\w* ]* {name}\([^)]*\) \{{\n(.*?)^\}}",
        c_source,
        re.MULTILINE | re.DOTALL,
    )
    assert match is not None, f"{name} is not in the generated C"
    return match.group(1)


@pytest.fixture(scope="module")
def generated(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str]:
    """The reference compiler's C for the program."""

    directory = tmp_path_factory.mktemp("loops")
    program = directory / "Loops.btrc"
    program.write_text(PROGRAM)
    reference_c = directory / "reference.c"
    reference = _run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            "--no-cache",
            str(program),
            "-o",
            str(reference_c),
        ]
    )
    assert reference.returncode == 0, reference.stderr
    return directory, reference_c.read_text()


def test_the_self_hosted_compiler_emits_the_same_c(
    semantic_btrcc: Path, generated: tuple[Path, str]
) -> None:
    directory, text = generated
    selfhost = _run([str(semantic_btrcc), str(directory / "Loops.btrc")])
    assert selfhost.returncode == 0, selfhost.stderr
    assert selfhost.stdout == text


def test_exactly_the_provable_loops_are_versioned(generated: tuple[Path, str]) -> None:
    _, text = generated
    for name, (versioned, restricted) in VERSIONED.items():
        body = _function(text, name)
        assert ("__btrc_loop_data_" in body) == versioned, name
        assert ("restrict" in body) == restricted, name


def test_a_versioned_loop_keeps_its_checked_copy_and_its_errors(
    generated: tuple[Path, str],
) -> None:
    _, text = generated
    body = _function(text, "fillPast")
    # The test before the loop covers every replaced access.
    assert "((long long)n) <= ((long long)xs->len)" in body
    # The checked loop still calls the accessor, so an index past the end
    # raises there, after the iterations before it ran.
    assert "btrc_Array_int_set(" in body
    scaled = _function(text, "scale")
    assert "(input != output)" in scaled


def test_versioned_program_behaves_as_with_every_access_checked(
    generated: tuple[Path, str],
) -> None:
    directory, text = generated
    source = directory / "strict.c"
    source.write_text(text)
    binary = directory / "strict"
    built = _run([*CC, *STRICT, str(source), "-lm", "-o", str(binary)])
    assert built.returncode == 0, built.stderr
    ran = _run([str(binary)])
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == EXPECTED


def test_versioned_program_is_clean_under_address_and_undefined_sanitizers(
    generated: tuple[Path, str],
) -> None:
    clang = sanitizer_clang()
    if clang is None:
        pytest.skip("needs Clang")
    directory, text = generated
    source = directory / "sanitized.c"
    source.write_text(text)
    binary = directory / "sanitized"
    environment = None
    if sys.platform == "darwin":
        hidden = {
            "DEVELOPER_DIR",
            "SDKROOT",
            "NIX_CFLAGS_COMPILE",
            "NIX_LDFLAGS",
            "LIBRARY_PATH",
            "MACOSX_DEPLOYMENT_TARGET",
        }
        environment = {
            key: value for key, value in os.environ.items() if key not in hidden
        }
        environment["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
    flags = [
        "-std=c11",
        "-O1",
        "-g",
        "-fsanitize=address,undefined",
        "-fno-sanitize-recover=undefined",
    ]
    built = _run(
        [clang, *flags, str(source), "-lm", "-o", str(binary)], env=environment
    )
    assert built.returncode == 0, built.stderr
    ran = _run([str(binary)], env=environment)
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == EXPECTED
