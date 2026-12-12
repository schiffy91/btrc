"""Run the same compute kernels on Vulkan and on Direct3D 12 and compare them.

Direct3D 12 runs only on Windows and the reference Vulkan runs on lavapipe
on Linux, so a parity run has three steps on two machines:

    python3 -m tests.unit.python.gpu_d3d12_parity build <directory>
        writes RunnerKernels.h (every hand-built and corpus compute kernel,
        each with a SPIR-V and, where DXBC can carry it, a DXBC payload),
        builds KernelRunner for this Linux host with the Vulkan driver, and
        cross-builds KernelRunner.exe for x86_64 Windows with the Direct3D 12
        and Vulkan drivers (zig cc).
    <directory>/KernelRunner vulkan > vulkan.txt          (lavapipe)
    KernelRunner.exe d3d12 > d3d12.txt                    (the Windows VM, WARP)
    python3 -m tests.unit.python.gpu_d3d12_parity compare <directory> vulkan.txt d3d12.txt

``compare`` rebuilds the same kernel list, applies the per-operation
tolerances of ``BackendComparison`` to every kernel both backends ran, and
lists the kernels Direct3D 12 skipped. Corpus kernels are renamed
``p<n>_<c_name>`` so every program's descriptors fit one runner.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tests.harness.gpu import (
    DRIVER,
    DRIVER_HEADER_DIRECTORY,
    RUNNER,
    SPIRV_FUSE,
    STRICT_C11,
    BackendComparison,
    EmittedDescriptors,
    GpuIrDump,
    Kernel,
    KernelRunner,
    RunnerHeader,
    ShaderHeader,
)
from tests.harness.runner import language_test_files
from tests.harness.toolchains import C_COMPILE_TIMEOUT, TRANSPILE_TIMEOUT, configured_c_compiler
from tests.unit.python.gpu_spirv_fixtures import fixtures
from tests.unit.python.gpu_vulkan_kernels import kernels

REPO = Path(__file__).resolve().parents[3]
CORPUS = REPO / "tests" / "corpus"
D3D12_DRIVER = REPO / "src" / "stdlib" / "GPU" / "D3D12" / "D3D12Driver.c"
# The hand-built entries test_gpu_vulkan_metal_parity.py compares.
HAND_BUILT = (
    "scaleValues",
    "classify",
    "rotate",
    "histogram",
    "invert",
    "mixTypes",
    "spin",
    "sampleCombined",
    "sampleSeparate",
)


def programs() -> list[str]:
    return [
        f"tests/corpus/{relative}"
        for relative in language_test_files(CORPUS)
        if Path(relative).parts[0] in ("gpu", "ml")
    ]


def _compile(*arguments: str) -> str:
    """The reference compiler's standard output; a failed compile is an AssertionError."""
    ran = subprocess.run(
        [sys.executable, "-m", "src.compiler.python.main", *arguments],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=TRANSPILE_TIMEOUT,
        check=False,
    )
    assert ran.returncode == 0, ran.stderr[:4000]
    return ran.stdout


def _renamed(text: str, old: str, new: str) -> str:
    return re.sub(r"(?<![A-Za-z0-9_])" + re.escape(old) + r"(?![A-Za-z0-9])", new, text)


def _program(directory: Path, number: int, program: str) -> tuple[str, list[Kernel]] | None:
    """One corpus program's descriptors, renamed ``p<number>_``, and its compute kernels."""
    module = GpuIrDump.parse(_compile(program, "--emit-gpu-ir"))
    entries = [entry for entry in module.entries if entry.stage.value == "compute"]
    if not entries:
        return None
    output = directory / "programs" / f"{number}.c"
    output.parent.mkdir(parents=True, exist_ok=True)
    _compile(program, "--gpu-target", "spirv,dxbc", "-o", str(output))
    text = EmittedDescriptors.extract(output.read_text(encoding="utf-8"), [entry.c_name for entry in entries])
    found = []
    for entry in entries:
        renamed = f"p{number}_{entry.c_name}"
        text = _renamed(text, entry.c_name, renamed)
        entry.c_name = renamed
        found.append(Kernel.of(module, entry))
    return text, found


def collect(directory: Path) -> tuple[str, list[Kernel]]:
    """RunnerKernels.h and the kernels it runs, in runner order."""
    header = ShaderHeader()
    compared: list[Kernel] = []
    for fixture in [*fixtures(), *kernels()]:
        for entry in fixture.module.entries:
            if entry.name in HAND_BUILT:
                header.add(fixture.module, entry, dxbc=True)
                compared.append(Kernel.of(fixture.module, entry))
    descriptors = [header.text()]
    # Compiling is most of the time; the programs compile side by side.
    with ThreadPoolExecutor(max_workers=8) as pool:
        compiled = list(pool.map(lambda job: _program(directory, *job), enumerate(programs())))
    for found in compiled:
        if found is None:
            continue
        text, program_kernels = found
        descriptors.append(text)
        compared.extend(program_kernels)
    runner = RunnerHeader("\n".join(descriptors))
    for kernel in compared:
        runner.add(kernel)
    return runner.text(), compared


def build(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    text, compared = collect(directory)
    (directory / "RunnerKernels.h").write_text(text)
    linux = [
        *configured_c_compiler(),
        *STRICT_C11,
        f"-I{directory}",
        f"-I{DRIVER_HEADER_DIRECTORY}",
        str(RUNNER),
        str(DRIVER),
        str(SPIRV_FUSE),
        "-o",
        str(directory / "KernelRunner"),
        "-lm",
        "-ldl",
        "-lpthread",
    ]
    built = subprocess.run(linux, capture_output=True, text=True, timeout=C_COMPILE_TIMEOUT, check=False)
    assert built.returncode == 0, built.stderr[-4000:]
    zig = shutil.which("zig")
    assert zig is not None, "zig cc cross-builds the Windows runner"
    windows = [
        zig,
        "cc",
        "-target",
        "x86_64-windows-gnu",
        *STRICT_C11,
        "-O2",
        f"-I{directory}",
        f"-I{DRIVER_HEADER_DIRECTORY}",
        str(RUNNER),
        str(D3D12_DRIVER),
        str(DRIVER),
        str(SPIRV_FUSE),
        "-o",
        str(directory / "KernelRunner.exe"),
    ]
    built = subprocess.run(windows, capture_output=True, text=True, timeout=C_COMPILE_TIMEOUT * 4, check=False)
    assert built.returncode == 0, built.stderr[-4000:]
    print(f"{len(compared)} kernels in {directory}")


def compare(directory: Path, vulkan: Path, d3d12: Path) -> int:
    _, compared = collect(directory)
    reference = KernelRunner.parse(vulkan.read_text())
    native = KernelRunner.parse(d3d12.read_text(encoding="utf-8", errors="replace"))
    problems: list[str] = []
    ran = 0
    for kernel in compared:
        name = kernel.entry.c_name
        if name not in native:
            print(f"SKIPPED on d3d12: {name}")
            continue
        if name not in reference:
            print(f"SKIPPED on vulkan: {name}")
            continue
        ran += 1
        found = BackendComparison.problems(kernel, reference[name], native[name])
        if found:
            print(f"DIFFERS {name}: {len(found)} outputs; first: {found[0]}")
        problems.extend(found)
    print(f"{ran} kernels compared, {len(problems)} outputs differ")
    return 1 if problems or ran == 0 else 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m tests.unit.python.gpu_d3d12_parity")
    commands = parser.add_subparsers(dest="command", required=True)
    built = commands.add_parser("build")
    built.add_argument("directory", type=Path)
    compared = commands.add_parser("compare")
    compared.add_argument("directory", type=Path)
    compared.add_argument("vulkan", type=Path)
    compared.add_argument("d3d12", type=Path)
    arguments = parser.parse_args(argv)
    if arguments.command == "build":
        build(arguments.directory)
        return 0
    return compare(arguments.directory, arguments.vulkan, arguments.d3d12)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
