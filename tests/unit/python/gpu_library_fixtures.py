"""Build and run Library.GPU programs of ``tests/native/gpu/library`` through both frontends.

A program either drives the recording fake driver, which the package installs
as the only backend at run time (``fake = True``), or the machine's own GPU.
The fake needs no GPU: it keeps host memory behind every object and controls
when fences signal. A real-device program exits with ``SKIP_STATUS`` and the
section 9.7 reason when no backend can open a device.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from src.compiler.python.frontend.packages import PackageTarget
from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.harness.toolchains import RUN_TIMEOUT, TRANSPILE_TIMEOUT

ROOT = Path(__file__).resolve().parents[3]
LIBRARY = ROOT / "tests" / "native" / "gpu" / "library"
FAKE = ROOT / "tests" / "native" / "gpu"
GPU_RUNTIME = ROOT / "src" / "runtime" / "gpu"
SKIP_STATUS = 77
NO_DEVICE = "requires a GPU device"
FRONTENDS = ("python", "btrc")

FAKE_MANIFEST = """\
manifest-version = 1

[package]
name = "gpuFakeDriverProgram"

[[native.sources]]
path = "FakeGPU.c"
language = "c"
standard = "c11"

[[native.bindings]]
module = "Fake"
header = "FakeGPU.h"
language = "c"
standard = "c11"
symbols = [
	"fakeGpuInstall", "fakeGpuSetFenceMode", "fakeGpuReleaseFences", "fakeGpuSetLimits", "fakeGpuCallCount",
	"fakeGpuSetColorSpaces", "fakeGpuSurfaceSource", "BtrcGpuSurfaceSource",
]
read-only-borrows = ["fakeGpuCallCount.member"]
"""

PLAIN_MANIFEST = 'manifest-version = 1\n\n[package]\nname = "gpuProgram"\n'


class GpuLibraryProgram:
    """One program of the fixture directory, laid out as a package in a scratch directory."""

    def __init__(self, name: str, root: Path, *, fake: bool) -> None:
        self.name = name
        self.root = root
        self.fake = fake

    @classmethod
    def create(cls, name: str, tmp_path: Path, *, fake: bool, source: Path | None = None) -> GpuLibraryProgram:
        root = tmp_path / name
        (root / "src").mkdir(parents=True)
        shutil.copyfile(source or LIBRARY / f"{name}.btrc", root / "src" / "Main.btrc")
        if fake:
            (root / "btrc.toml").write_text(FAKE_MANIFEST, encoding="utf-8")
            shutil.copyfile(LIBRARY / "Fake.btrc", root / "src" / "Fake.btrc")
            for path in (
                LIBRARY / "FakeGPU.c",
                LIBRARY / "FakeGPU.h",
                FAKE / "fake_driver.c",
                FAKE / "fake_driver.h",
                GPU_RUNTIME / "btrc_gpu_driver.h",
                GPU_RUNTIME / "btrc_gpu_backend_access.h",
            ):
                shutil.copyfile(path, root / path.name)
        else:
            (root / "btrc.toml").write_text(PLAIN_MANIFEST, encoding="utf-8")
        return cls(name, root, fake=fake)

    def transpile(self, frontend: str, request: pytest.FixtureRequest) -> tuple[Path, Path]:
        source = self.root / "src" / "Main.btrc"
        target = PackageTarget.parse(None)
        target_text = f"{target.operating_system}-{target.architecture}"
        generated = self.root / f"{self.name}.{frontend}.c"
        plan = generated.with_suffix(".json")
        environment = {
            **os.environ,
            "BTRC_CACHE_DIR": str(self.root / f"cache-{frontend}"),
            "BTRC_HOME": str(ROOT / "src"),
        }
        common = ["--strict-imports", "--target", target_text, "--emit-link-plan", str(plan)]
        if frontend == "python":
            command = [
                sys.executable,
                "-m",
                "src.compiler.python.main",
                str(source),
                *common,
                "--no-cache",
                "-o",
                str(generated),
            ]
        else:
            command = [str(request.getfixturevalue("immutable_btrcc")), *common, str(source)]
        result = subprocess.run(
            command, cwd=ROOT, env=environment, capture_output=True, text=True, check=False, timeout=TRANSPILE_TIMEOUT
        )
        assert result.returncode == 0, result.stderr
        if frontend != "python":
            generated.write_text(result.stdout, encoding="utf-8")
        assert result.stderr == "", result.stderr
        return generated, plan

    def run(self, frontend: str, request: pytest.FixtureRequest) -> str:
        """Builds the program from its link plan, runs it and returns its output."""
        generated, plan = self.transpile(frontend, request)
        executable = self.root / f"{self.name}-{frontend}"
        NativePlanBuilder().build(
            plan_path=plan, generated_c=generated, output=executable, cc=os.environ.get("CC", "cc")
        )
        ran = subprocess.run([str(executable)], capture_output=True, text=True, check=False, timeout=RUN_TIMEOUT)
        if ran.returncode == SKIP_STATUS and not self.fake:
            assert f"SKIP: {NO_DEVICE}" in ran.stdout, ran.stdout
            pytest.skip(NO_DEVICE)
        assert ran.returncode == 0, ran.stdout + ran.stderr
        return ran.stdout

    @staticmethod
    def values(output: str) -> dict[str, str]:
        """The ``name: value`` lines a program printed."""
        return dict(line.split(": ", 1) for line in output.splitlines() if ": " in line)
