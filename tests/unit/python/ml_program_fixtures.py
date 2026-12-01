"""Build the GPU programs of tests/corpus/ml once and run them per backend.

A program opens its device with `MLChecks.open()`: the backend that
`BTRC_GPU_BACKEND` names, else CUDA when present, else the platform's
default. It exits with 77 when that backend has no device here, which a test
turns into the named skip of docs/design/gpu-native.md 9.7.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.harness.native import NativeCorpusBuild

REPO = Path(__file__).resolve().parents[3]
CORPUS = REPO / "tests" / "corpus" / "ml"
SKIPPED = 77
BUILD_TIMEOUT_SECONDS = 900
RUN_TIMEOUT_SECONDS = 600

# Backends a parity case runs on, with the skip reason when the backend has no device.
BACKENDS = {
    "metal": "requires a Metal device",
    "vulkan": "requires a Vulkan loader and device",
    "cuda": "requires an NVIDIA GPU with libcuda",
}


def _host_gpu_targets() -> str:
    """Shader payload targets the multi-backend ML binary embeds on this host."""

    if sys.platform == "darwin":
        return "msl,spirv"
    if sys.platform.startswith("linux") or sys.platform == "win32":
        return "spirv,ptx"
    return "auto"


def build_program(name: str, directory: Path) -> Path:
    """Compile tests/corpus/ml/<name>.btrc with the reference compiler and link its native plan."""

    directory.mkdir(parents=True, exist_ok=True)
    artifact = NativeCorpusBuild(
        directory / "program.c", directory / "program.json", (sys.executable, "-m", "src.compiler.python.main")
    )
    transpiled = subprocess.run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            str(CORPUS / f"{name}.btrc"),
            "--no-cache",
            "--gpu-target",
            _host_gpu_targets(),
            "-o",
            str(artifact.primary),
            "--emit-link-plan",
            str(artifact.plan),
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        timeout=BUILD_TIMEOUT_SECONDS,
    )
    assert transpiled.returncode == 0, transpiled.stderr
    binary = directory / name
    artifact.build(binary, cc="cc", compile_flags=("-std=c11",))
    assert binary.is_file(), f"{name} did not link"
    return binary


def run_program(binary: Path, backend: str | None) -> subprocess.CompletedProcess:
    """Run a built program on `backend` (None: the program's own choice)."""

    environment = dict(os.environ)
    environment.pop("BTRC_GPU_BACKEND", None)
    if sys.platform == "darwin":
        environment.setdefault("MVK_CONFIG_FAST_MATH_ENABLED", "0")
    if backend is not None:
        environment["BTRC_GPU_BACKEND"] = backend
    return subprocess.run(
        [str(binary)], capture_output=True, text=True, check=False, env=environment, timeout=RUN_TIMEOUT_SECONDS
    )


def expect_passed(ran: subprocess.CompletedProcess, backend: str | None) -> None:
    """Skip with the backend's reason when it had no device; otherwise require every check to pass."""

    if ran.returncode == SKIPPED:
        pytest.skip(BACKENDS[backend] if backend is not None else "requires a GPU device")
    assert ran.returncode == 0, ran.stdout + ran.stderr
    lines = ran.stdout.splitlines()
    assert lines and all(line.startswith("PASS: ") for line in lines), ran.stdout
