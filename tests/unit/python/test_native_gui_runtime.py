import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from src.compiler.python.frontend.packages import PackageTarget
from tests.harness.runner import BTRC_TRANSPILE_TIMEOUT

ROOT = Path(__file__).resolve().parents[3]
GUI = ROOT / "src" / "stdlib" / "GUI"


def _transpile_gui(source, tmp_path, request, frontend):
    generated = tmp_path / "Surface.c"
    environment = {**os.environ, "BTRC_HOME": str(ROOT / "src")}
    target = PackageTarget.parse(None)
    target_flags = ["--target", f"{target.operating_system}-{target.architecture}"]
    command = (
        [
            sys.executable,
            "-B",
            "-m",
            "src.compiler.python.main",
            "--no-cache",
            "--no-stdlib",
            *target_flags,
            str(source),
            "-o",
            str(generated),
        ]
        if frontend == "python"
        else [str(request.getfixturevalue("immutable_btrcc")), "--no-stdlib", *target_flags, str(source)]
    )
    compiled = subprocess.run(
        command, cwd=ROOT, env=environment, capture_output=True, text=True, timeout=BTRC_TRANSPILE_TIMEOUT
    )
    assert compiled.returncode == 0, compiled.stderr
    if frontend == "selfhost":
        generated.write_text(compiled.stdout)
    assert "btrc_gui_surface_create" not in generated.read_text()
    if sys.platform == "darwin":
        environment.pop("DEVELOPER_DIR", None)
        environment.pop("SDKROOT", None)
    return generated, environment


@pytest.mark.parametrize("frontend", ["python", "selfhost"])
@pytest.mark.parametrize("sanitized", [False, True])
def test_owned_font_snapshots_and_surface_selection(tmp_path: Path, request, frontend, sanitized) -> None:
    source = ROOT / "tests/native/gui/FontSnapshotConformance.btrc"
    generated, environment = _transpile_gui(source, tmp_path, request, frontend)
    executable = tmp_path / "font-snapshots"
    flags = ["-fsanitize=address,undefined", "-fno-sanitize-recover=all"] if sanitized else []
    subprocess.run(
        [
            "/usr/bin/clang" if sys.platform == "darwin" else "cc",
            "-O2",
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-pedantic-errors",
            "-pthread",
            *flags,
            f"-I{GUI}",
            f"-I{ROOT / 'src/runtime/core'}",
            str(generated),
            "-lm",
            "-o",
            str(executable),
        ],
        check=True,
        env=environment,
        capture_output=True,
        text=True,
        timeout=120,
    )
    completed = subprocess.run(
        [str(executable)],
        check=True,
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert "PASS: owned signed-pitch font snapshots" in completed.stdout


@pytest.mark.parametrize("frontend", ["python", "selfhost"])
@pytest.mark.parametrize("sanitized", [False, True])
def test_btrc_owns_gui_surface(tmp_path: Path, request, frontend, sanitized) -> None:
    if not all(
        os.environ.get(name) for name in ("BTRC_NATIVE_HEADER_READER", "BTRC_NATIVE_SYSROOT", "BTRC_NATIVE_TARGET")
    ):
        pytest.skip("requires the explicitly built native header reader and its target environment")
    faults = ROOT / "tests/native/gui"
    for name in ["GUISurfaceConformance.btrc", "AllocationFaults.h"]:
        shutil.copyfile(faults / name, tmp_path / name)
    # The allocation-fault control is declared by its header, not by the program.
    (tmp_path / "btrc.toml").write_text(
        'manifest-version = 1\n[package]\nname = "surfaceTest"\n'
        '[[native.bindings]]\nmodule = "GUISurfaceConformance"\nheader = "AllocationFaults.h"\n'
        'language = "c"\nstandard = "c11"\nsymbols = ["guiFailAllocation"]\n'
    )
    source = tmp_path / "GUISurfaceConformance.btrc"
    generated, environment = _transpile_gui(source, tmp_path, request, frontend)
    executable = tmp_path / "surface"
    flags = ["-fsanitize=address,undefined", "-fno-sanitize-recover=all"] if sanitized else []
    compiler = "/usr/bin/clang" if sys.platform == "darwin" else "cc"
    generated_object = tmp_path / "Surface.o"
    result = subprocess.run(
        [
            compiler,
            "-O2",
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-pedantic-errors",
            "-pthread",
            *flags,
            f"-I{GUI}",
            f"-I{ROOT / 'src/runtime/core'}",
            "-include",
            str(faults / "AllocationFaults.h"),
            "-c",
            str(generated),
            "-o",
            str(generated_object),
        ],
        env=environment,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    result = subprocess.run(
        [
            compiler,
            "-O2",
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-pedantic-errors",
            "-pthread",
            *flags,
            f"-I{GUI}",
            str(generated_object),
            str(faults / "AllocationFaults.c"),
            "-o",
            str(executable),
        ],
        env=environment,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    ppm = tmp_path / "surface.ppm"
    # The probe pins one surface with `keep`, a retain the program never
    # balances by design; LeakSanitizer would report that pin at exit.
    run_environment = {**environment, "ASAN_OPTIONS": "detect_leaks=0"}
    result = subprocess.run(
        [str(executable), str(ppm)], env=run_environment, capture_output=True, text=True, timeout=30
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "PASS: BTRC-owned GUI pixels\n"
    pixels = b"\xaa\x00\x55" + b"\x00\x00\xff" * 8
    assert ppm.read_bytes() == b"P6\n3 3\n255\n" + pixels
