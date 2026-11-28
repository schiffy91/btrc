"""Library.GPU waits are bounded by monotonic time (docs/design/gpu-native.md, 5.5, 6.2 and 9.2).

``tests/native/gpu/library/Waits.btrc`` drives the recording fake driver,
whose fences stay pending until the program releases them, so no GPU is
needed: a timed-out wait returns PENDING or throws the timeout message only
after the time ran out, cancels nothing, and succeeds once the work signals; a
failed fence throws the failure message.
"""

import sys

import pytest

from tests.unit.python.gpu_library_fixtures import FRONTENDS, GpuLibraryProgram

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake GPU driver waits on POSIX threads")


@pytest.mark.parametrize("frontend", FRONTENDS)
def test_waits_time_out_distinctly_and_recover(frontend: str, tmp_path, request) -> None:
    output = GpuLibraryProgram.create("Waits", tmp_path, fake=True).run(frontend, request)
    assert output.splitlines() == [
        "wait: true after at least 50 ms: true",
        "state while pending: true",
        "submitAndWait: GPU work did not finish within 50 ms after at least 50 ms: true",
        "after the signal: true true true",
        "submitAndWait after the signal: returned",
        "failed fence: true fake fence failure",
        "failed submitAndWait: GPU work failed: fake fence failure",
        "waitIdle: GPU work did not finish within 50 ms",
        "waitIdle after the signal: returned true",
        "PASS: waits",
    ]
