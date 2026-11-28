"""A JPEG plane the host cannot allocate is an out-of-memory decode result, not a process abort.

The coefficient and sample planes grow with the image. Each is a fallible owner (JPEGPlane in
src/stdlib/Media/Image/JPEG/Component.btrc) that throws "Could not allocate ...", which
PortableEncodedImageDecoder reports as ENCODED_IMAGE_DECODE_OUT_OF_MEMORY. A header included by the
program fails exactly one calloc of a plane's size; a collection's allocation would abort instead.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.harness.c_toolchains import HOST_C_COMPILERS
from tests.unit.btrc.selfhost_snippet_harness import CC, REPO, compile_reference_source, compile_source, run_in_repo

pytestmark = pytest.mark.skipif(not HOST_C_COMPILERS, reason="requires GCC or Clang")

_FAULT_HEADER = r"""
#include <stddef.h>
#include <stdlib.h>
static size_t planeFaultCount = 0;
static size_t planeFaultSize = 0;
static int planeFaultFired = 0;
static void *planeFaultCalloc(size_t count, size_t size) {
    if (planeFaultSize != 0 && count == planeFaultCount && size == planeFaultSize) {
        planeFaultSize = 0;
        planeFaultFired = 1;
        return NULL;
    }
    return calloc(count, size);
}
void armPlaneFault(int count, int size) { planeFaultCount = (size_t)count; planeFaultSize = (size_t)size; planeFaultFired = 0; }
int planeFaultHappened(void) { return planeFaultFired; }
#define calloc planeFaultCalloc
"""

_PROGRAM = r"""
import Library.Media.Image.EncodedImage;
import Library.Media.Image.PortableEncodedImageDecoder;

extern void armPlaneFault(int count, int size);
extern int planeFaultHappened();

EncodedImageDecodeStatus decodeWithFault(Bytes encoded, int count, int size) {
    armPlaneFault(count, size);
    var result = PortableEncodedImageDecoder().decode(encoded, EncodedImageDecodeLimits(65536, 64, 64, 4096LL));
    if (count > 0 && planeFaultHappened() == 0) { throw "The plane allocation was not attempted"; }
    return result.status();
}

int main() {
    Bytes? encoded = Bytes.fromHex("FIXTURE");
    if (encoded == null) { throw "Bad progressive fixture"; }
    if (decodeWithFault(encoded, 0, 0) != ENCODED_IMAGE_DECODE_OK) { throw "The fixture does not decode"; }
    // A 23x13 grayscale frame holds 3x2 blocks: 384 coefficients, then 384 samples.
    if (decodeWithFault(encoded, 384, 4) != ENCODED_IMAGE_DECODE_OUT_OF_MEMORY) { throw "Coefficient plane failure is not out of memory"; }
    if (decodeWithFault(encoded, 384, 1) != ENCODED_IMAGE_DECODE_OUT_OF_MEMORY) { throw "Sample plane failure is not out of memory"; }
    if (decodeWithFault(encoded, 0, 0) != ENCODED_IMAGE_DECODE_OK) { throw "The decoder did not recover"; }
    print("PASS");
    return 0;
}
"""


def _fixture() -> str:
    """The corpus's progressive grayscale stream (23x13, AC refinement, restart markers)."""
    corpus = (REPO / "tests/corpus/stdlib/JPEG.btrc").read_text(encoding="utf-8")
    (fixture,) = re.findall(r'void progressiveJPEG\(\) \{\n\tvar encoded = Bytes\.fromHex\("([0-9a-f]+)"\);', corpus)
    return fixture


@pytest.mark.parametrize("frontend", ("reference", "selfhost"))
def test_jpeg_plane_allocation_failure_is_out_of_memory(request, tmp_path: Path, frontend: str) -> None:
    header = tmp_path / "PlaneFault.h"
    header.write_text(_FAULT_HEADER, encoding="utf-8")
    source = f'#include "{header}"\n' + _PROGRAM.replace("FIXTURE", _fixture())
    if frontend == "reference":
        compiled, generated = compile_reference_source(tmp_path, source, no_stdlib=False)
    else:
        compiled, generated = compile_source(
            request.getfixturevalue("semantic_btrcc"), tmp_path, source, no_stdlib=False
        )
    assert compiled.returncode == 0, compiled.stderr
    executable = tmp_path / f"jpeg-plane-{frontend}"
    build = run_in_repo(
        [
            *CC,
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            str(generated),
            "-o",
            str(executable),
            "-lm",
        ],
        timeout=120,
    )
    assert build.returncode == 0, build.stderr
    run = run_in_repo([str(executable)], timeout=60)
    assert run.returncode == 0, run.stderr
    assert run.stdout == "PASS\n"
