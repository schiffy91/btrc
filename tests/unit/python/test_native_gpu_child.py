"""A macOS GPU child view on the native driver: it presents, captures, draws through
@gpu pipelines and tears down (tests/native/gui/gpu_child)."""

import shutil
import subprocess
from pathlib import Path

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.unit.python.native_import_fixtures import REPO, apple_environment
from tests.unit.python.native_import_fixtures import native_compile as native_compile
from tests.unit.python.native_import_fixtures import native_project as native_project


@pytest.mark.parametrize("sanitize", [False, True])
@pytest.mark.parametrize("consumer", ["Main", "Portable"])
@pytest.mark.macos_gui
def test_native_gpu_child_renders_and_reads_pixels(
    native_project, native_compile, gui_provider_root, sanitize, consumer
):
    source, _sdk, _triple = native_project
    root = source.parent.parent / "render"
    shutil.copytree(REPO / "tests/native/gui/gpu_child", root)
    plan = root / "Program.link.json"
    # Main drives the provider's GPU surface; Portable is the product path.
    data_root = gui_provider_root if consumer == "Main" else None
    compiled = native_compile(root / f"{consumer}.btrc", data_root=data_root, plan_path=plan)
    assert compiled.successful, str(compiled.failure) + "\n" + "\n".join(str(item) for item in compiled.diagnostics)
    assert not compiled.failure and not compiled.diagnostics, "native GPU consumer must compile without warnings"
    # The view's shaders are @gpu functions: the C carries their descriptors and no shader text.
    assert "BtrcGpuShaderDescriptor" in compiled.c_source
    assert "wgpuDeviceCreateShaderModule" not in compiled.c_source
    generated = root / "Program.c"
    generated.write_text(compiled.c_source)
    executable = root / "Program"

    def runner(command, **kwargs):
        flags = ["-O2"] if Path(command[0]).name in {"clang", "clang++"} else []
        if flags and sanitize:
            flags += ["-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
        return subprocess.run([command[0], *flags, *command[1:]], env=apple_environment(), **kwargs)

    NativePlanBuilder(runner=runner).build(
        plan_path=plan, generated_c=generated, output=executable, cc="/usr/bin/clang", cxx="/usr/bin/clang++"
    )
    completed = subprocess.run(
        [str(executable)], cwd=root, env=apple_environment(), capture_output=True, text=True, timeout=30
    )
    assert completed.returncode == 0, completed.stderr
    if consumer == "Main":
        assert "clear, present and pixel readback" in completed.stdout
        assert completed.stdout.count("headerInk=") == 3
    else:
        assert (
            "portable GPU view renders, resizes, draws and drains through native application shutdown"
            in completed.stdout
        )


@pytest.mark.parametrize("sanitize", [False, True], ids=["plain", "sanitized"])
def test_closed_gpu_aliases_release_native_claims(native_project, native_compile, gui_provider_root, sanitize):
    source, _sdk, _triple = native_project
    root = source.parent.parent / "ownership"
    shutil.copytree(REPO / "tests/native/gui/gpu_child", root)
    plan = root / "Ownership.link.json"
    compiled = native_compile(root / "Ownership.btrc", data_root=gui_provider_root, plan_path=plan)
    assert compiled.successful, str(compiled.failure) + "\n" + "\n".join(str(item) for item in compiled.diagnostics)
    generated = root / "Ownership.c"
    generated.write_text(compiled.c_source)
    executable = root / "Ownership"

    def runner(command, **kwargs):
        flags = ["-O1"] if Path(command[0]).name in {"clang", "clang++"} else []
        if flags and sanitize:
            flags += ["-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-fno-omit-frame-pointer"]
        return subprocess.run([command[0], *flags, *command[1:]], env=apple_environment(), **kwargs)

    NativePlanBuilder(runner=runner).build(
        plan_path=plan, generated_c=generated, output=executable, cc="/usr/bin/clang", cxx="/usr/bin/clang++"
    )
    completed = subprocess.run(
        [str(executable)], cwd=root, env=apple_environment(), capture_output=True, text=True, timeout=30
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "PASS: closed GPU aliases release native claims after completion drain" in completed.stdout
