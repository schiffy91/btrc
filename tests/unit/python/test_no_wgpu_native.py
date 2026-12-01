"""Shipping inputs and consumer binaries must depend only on the native GPU drivers."""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.harness.process_limits import TOOL_TIMEOUT
from tests.unit.python.gpu_library_fixtures import LIBRARY, GpuLibraryProgram

ROOT = Path(__file__).resolve().parents[3]
RETIRED = re.compile(rb"wgpu|webgpu\.h|library\.gpu\.webgpu", re.I)


def test_gpu_packages_and_runtime_have_no_compatibility_inputs():
    """Check packaged sources as well as the build, shell and CI package records."""
    tracked = subprocess.check_output(
        [
            "git",
            "ls-files",
            "-z",
            "--",
            "src",
            "nix",
            ".github/workflows",
            "Makefile",
            "flake.nix",
            "tests/stdlib-dependencies.toml",
        ],
        cwd=ROOT,
        timeout=TOOL_TIMEOUT,
    )
    for entry in tracked.split(b"\0"):
        if not entry:
            continue
        path = ROOT / os.fsdecode(entry)
        if path.suffix == ".md" or not path.is_file():
            continue
        if entry == b"src/devex/migrate.py":
            continue
        assert not RETIRED.search(entry), path
        for line in path.read_bytes().splitlines():
            # The locked nixpkgs packages naga in wgpu-utils. It supplies the
            # offline WGSL validator and no application or runtime input.
            if path.name == "flake.nix":
                if line.lstrip().startswith(b"#"):
                    continue
                line = line.replace(b"wgpu-utils", b"")
            assert not RETIRED.search(line), (path, line)


@pytest.mark.skipif(sys.platform not in {"darwin", "linux"}, reason="checks native Mach-O or ELF load commands")
@pytest.mark.parametrize(
    "source", [LIBRARY / "RealLimits.btrc", ROOT / "tests/fixtures/gpu/Triangle.btrc"], ids=["compute", "gui"]
)
def test_gpu_consumers_link_without_a_compatibility_library(source, tmp_path, request):
    program = GpuLibraryProgram.create(source.stem, tmp_path, fake=False, source=source)
    generated, plan = program.transpile("python", request)
    exe = tmp_path / "limits"
    NativePlanBuilder().build(plan_path=plan, generated_c=generated, output=exe, cc=os.environ.get("CC", "cc"))
    command = ["otool", "-L"] if sys.platform == "darwin" else ["readelf", "-d"]
    imports = subprocess.check_output([*command, exe], timeout=TOOL_TIMEOUT)
    assert not RETIRED.search(imports), imports
    assert (b"Metal.framework" if sys.platform == "darwin" else b"NEEDED") in imports, imports


def test_stdlib_dependencies_have_no_wgpu_row():
    """Section 9.6: tests/stdlib-dependencies.toml carries no retired wgpu row."""
    deps = (ROOT / "tests/stdlib-dependencies.toml").read_bytes()
    assert not RETIRED.search(deps)
