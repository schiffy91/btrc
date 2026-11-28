"""Build and run the CUDA backend's native tests, on a device or on its stand-in.

The backend loads libcuda, cuBLAS and NCCL by name at run time. `StandInLibraries`
builds `tests/native/gpu/cuda/fake_cuda.c` under those names in a directory of its
own and puts that directory on the loader's path, so the backend's logic runs on a
machine with no NVIDIA GPU. Without it the same programs find the real libraries,
and end as skipped where there are none.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
BACKEND = ROOT / "src" / "stdlib" / "GPU" / "Cuda"
DRIVER_HEADERS = ROOT / "src" / "runtime" / "gpu"
FIXTURE = ROOT / "tests" / "native" / "gpu" / "cuda"
NVIDIA_REASON = "requires an NVIDIA GPU with libcuda"
COLLECTIVE_REASON = "requires libnccl and two NVIDIA GPUs"
SKIPPED = 77
STRICT_C11 = ("-std=c11", "-pedantic-errors", "-Wall", "-Wextra", "-Werror")
INCLUDES = (f"-I{DRIVER_HEADERS}", f"-I{BACKEND}", f"-I{FIXTURE}")
COMPILE_TIMEOUT_SECONDS = 180
RUN_TIMEOUT_SECONDS = 300


class StandInLibraries:
    """The stand-in for libcuda, and optionally cuBLAS and NCCL, on a loader path."""

    def __init__(self, directory: Path, compiler: str, *, blas: bool = True, nccl: bool = True) -> None:
        self.directory = directory
        directory.mkdir(parents=True, exist_ok=True)
        library = directory / "libcuda.so.1"
        self._link(
            [
                compiler,
                *STRICT_C11,
                "-fPIC",
                "-shared",
                f"-I{BACKEND}",
                str(FIXTURE / "fake_cuda.c"),
                "-o",
                str(library),
                "-lpthread",
            ]
        )
        # cuBLAS and NCCL are the same image: a library with no code of its own
        # that depends on the stand-in, whose symbols a lookup by handle reaches.
        empty = directory / "empty.c"
        empty.write_text("typedef int btrcStandInHasNoCode;\n", encoding="utf-8")
        names = (["libcublas.so.12"] if blas else []) + (["libnccl.so.2"] if nccl else [])
        keep = [] if sys.platform == "darwin" else ["-Wl,--no-as-needed"]
        for name in names:
            self._link([compiler, "-fPIC", "-shared", str(empty), "-o", str(directory / name), *keep, str(library)])

    @staticmethod
    def _link(command: list[str]) -> None:
        linked = subprocess.run(command, capture_output=True, text=True, check=False, timeout=COMPILE_TIMEOUT_SECONDS)
        assert linked.returncode == 0, linked.stderr

    def environment(self, **settings: str) -> dict[str, str]:
        """The process environment that finds the stand-in, with its `FAKE_*` settings."""

        environment = dict(os.environ)
        for variable in ("LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH"):
            inherited = environment.get(variable)
            environment[variable] = f"{self.directory}{os.pathsep}{inherited}" if inherited else str(self.directory)
        environment.update(settings)
        return environment


def compile_strict(
    compiler: str, source: Path, output: Path, *, defines: tuple[str, ...] = ()
) -> subprocess.CompletedProcess:
    """Compile one backend source to an object under the strict C11 flags."""

    return subprocess.run(
        [compiler, *STRICT_C11, *INCLUDES, *(f"-D{name}" for name in defines), "-c", str(source), "-o", str(output)],
        capture_output=True,
        text=True,
        check=False,
        timeout=COMPILE_TIMEOUT_SECONDS,
    )


def build_native_test(compiler: str, program: str, directory: Path, *, collective: bool = False) -> Path:
    """Link one program of `tests/native/gpu/cuda` with the backend, as strict C11."""

    directory.mkdir(parents=True, exist_ok=True)
    executable = directory / program
    sources = [FIXTURE / f"{program}.c", BACKEND / "CudaDriver.c"]
    defines: list[str] = []
    if collective:
        sources.append(BACKEND / "CudaCollective.c")
        # NCCL exists only for Linux; elsewhere the binding is built against the stand-in.
        if not sys.platform.startswith("linux"):
            defines.append("-DBTRC_GPU_CUDA_COLLECTIVE_ENABLED")
    libraries = ["-lpthread", "-lm"] + (["-ldl"] if sys.platform.startswith("linux") else [])
    built = subprocess.run(
        [compiler, *STRICT_C11, *INCLUDES, *defines, *map(str, sources), "-o", str(executable), *libraries],
        capture_output=True,
        text=True,
        check=False,
        timeout=COMPILE_TIMEOUT_SECONDS,
    )
    assert built.returncode == 0, built.stderr
    return executable


def run_native_test(
    executable: Path, *arguments: str, environment: dict[str, str] | None = None, directory: Path | None = None
) -> subprocess.CompletedProcess:
    """Run a built program. Its exit status is 0, SKIPPED, or a failure."""

    return subprocess.run(
        [str(executable), *arguments],
        capture_output=True,
        text=True,
        check=False,
        env=environment,
        cwd=directory or executable.parent,
        timeout=RUN_TIMEOUT_SECONDS,
    )
