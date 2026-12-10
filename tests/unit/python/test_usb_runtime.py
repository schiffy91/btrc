"""Library.USB with an emulated device, through both frontends.

The emulated device is exported over USB/IP and driven by a user-space host
through a socket pair. The kernel-host program needs vhci_hcd and root, so it
is only built here; the flake's usb-kernel-host check runs it in a VM.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.unit.python.native_import_fixtures import apple_environment
from tests.unit.python.test_network_runtime import _transpile

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / "tests" / "native" / "usb"
RUN_TIMEOUT = 60
COMPILE_TIMEOUT = 240


def _require_host() -> None:
    if sys.platform not in ("linux", "darwin"):
        pytest.skip("Library.USB carries transfers over Library.Network, which has Linux and macOS rows only")


def _compile(c_compiler: str, generated: Path, executable: Path, *, sanitized: bool = False) -> None:
    flags = ("-fsanitize=address,undefined", "-fno-sanitize-recover=all") if sanitized else ()
    if sys.platform != "darwin":
        NativePlanBuilder().build(
            plan_path=generated.with_suffix(".json"),
            generated_c=generated,
            output=executable,
            cc=c_compiler,
            compile_flags=flags,
            link_flags=flags,
        )
        return

    def run(command, **options):
        # The SDK's Objective-C headers and blocks runtime require Apple clang.
        # Compile the generated C with the compiler requested by the test.
        driver = "/usr/bin/clang" if "objective-c" in command or "-c" not in command else c_compiler
        options = dict(options)
        options["env"] = apple_environment() if driver == "/usr/bin/clang" else options.get("env", os.environ)
        return subprocess.run([driver, *command[1:]], **options)

    NativePlanBuilder(runner=run).build(
        plan_path=generated.with_suffix(".json"),
        generated_c=generated,
        output=executable,
        cc=c_compiler,
        compile_flags=flags,
        link_flags=flags,
    )


@pytest.mark.parametrize("c_compiler,sanitized", [("gcc", False), ("clang", False), ("clang", True)])
def test_emulated_usb_device_over_usbip_on_both_frontends(
    compiler: str, c_compiler: str, sanitized: bool, tmp_path: Path, request: pytest.FixtureRequest
) -> None:
    _require_host()
    if not shutil.which(c_compiler):
        pytest.skip(f"{c_compiler} is unavailable")
    if sanitized and sys.platform == "darwin":
        c_compiler = "/usr/bin/clang"
    generated = tmp_path / f"usb-{compiler}.c"
    executable = tmp_path / f"usb-{compiler}"
    _transpile(compiler, FIXTURE / "USBEmulatedDevice.btrc", generated, request)
    _compile(c_compiler, generated, executable, sanitized=sanitized)
    ran = subprocess.run([str(executable)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "PASS: emulated USB device over USB/IP\n"
    assert ran.stderr == ""


def test_kernel_host_program_builds_and_plans_alike(
    compiler: str, tmp_path: Path, request: pytest.FixtureRequest
) -> None:
    """Both frontends build the vhci_hcd and usbfs program and plan it identically."""
    _require_host()
    generated = tmp_path / f"kernel-host-{compiler}.c"
    plan = _transpile(compiler, FIXTURE / "USBKernelHost.btrc", generated, request)
    _compile("clang", generated, tmp_path / f"kernel-host-{compiler}")
    if compiler == "btrc":
        reference_plan = _transpile(
            "python", FIXTURE / "USBKernelHost.btrc", tmp_path / "kernel-host-reference.c", request
        )
        assert plan.read_bytes() == reference_plan.read_bytes()


def test_gadget_program_builds_and_plans_alike(compiler: str, tmp_path: Path, request: pytest.FixtureRequest) -> None:
    """Both frontends build the configfs and FunctionFS program and plan it identically."""
    _require_host()
    if sys.platform != "linux":
        pytest.skip("requires Linux: the gadget loopback program drives the Linux gadget stack")
    generated = tmp_path / f"gadget-{compiler}.c"
    plan = _transpile(compiler, FIXTURE / "USBGadgetLoopback.btrc", generated, request)
    _compile("clang", generated, tmp_path / f"gadget-{compiler}")
    if compiler == "btrc":
        reference_plan = _transpile(
            "python", FIXTURE / "USBGadgetLoopback.btrc", tmp_path / "gadget-reference.c", request
        )
        assert plan.read_bytes() == reference_plan.read_bytes()


def test_a_machine_without_a_device_controller_refuses_a_gadget(
    compiler: str, tmp_path: Path, request: pytest.FixtureRequest
) -> None:
    """Where no port can act as a device, opening a gadget says so and leaves nothing behind."""
    _require_host()
    source = tmp_path / "NoController.btrc"
    source.write_text(
        "import Library.Hardware.USB;\n\nimport ./EchoPad.btrc;\n\n"
        "int main() {\n"
        '\tif (USBGadget.controllers().length > 0) { print("SKIP"); return 0; }\n'
        '\ttry { USBGadget.open(USBVirtualDevice(EchoPad.description(), EchoPad()), "btrc-none"); } catch (string error) {\n'
        "\t\tprint(error);\n\t\treturn 0;\n\t}\n"
        "\treturn 1;\n}\n"
    )
    shutil.copy(FIXTURE / "EchoPad.btrc", tmp_path / "EchoPad.btrc")
    generated = tmp_path / f"no-controller-{compiler}.c"
    _transpile(compiler, source, generated, request)
    _compile("clang", generated, tmp_path / f"no-controller-{compiler}")
    ran = subprocess.run(
        [str(tmp_path / f"no-controller-{compiler}")], capture_output=True, text=True, timeout=RUN_TIMEOUT
    )
    assert ran.returncode == 0, ran.stderr
    if sys.platform == "linux" and ran.stdout != "SKIP\n":
        assert ran.stdout == "This machine has no USB device controller (is the port in device mode?)\n"
    assert ran.stderr == ""


def test_macos_usb_host_and_gadget_capabilities(compiler: str, tmp_path: Path, request: pytest.FixtureRequest) -> None:
    """macOS offers host access and refuses gadget configuration. iOS exercises the same fixture."""
    _require_host()
    if sys.platform != "darwin":
        pytest.skip("requires macOS: the Apple USB providers are selected there")
    generated = tmp_path / f"apple-refusals-{compiler}.c"
    executable = tmp_path / f"apple-refusals-{compiler}"
    _transpile(compiler, FIXTURE / "USBPlatformAccess.btrc", generated, request)
    _compile("clang", generated, executable)
    ran = subprocess.run([str(executable)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "PASS: USB host capabilities and unavailable gadget controller\n"
    assert ran.stderr == ""


@pytest.mark.parametrize("target", ["windows-x86_64", "android-aarch64"])
def test_usb_mobile_and_windows_provider_selection(
    target: str, compiler: str, tmp_path: Path, request: pytest.FixtureRequest
) -> None:
    """Both frontends select the OS host shim and allow runtime gadget capability queries."""
    from src.runtime.link_plan.native_plan import NativePlanError, TargetToolchain
    from tests.harness.runner import TargetEnvironment, TargetRows

    values = tmp_path / "Values.btrc"
    values.write_text(
        "import Library.Hardware.USB.USBDescriptors;\nimport Library.Hardware.USB.USBHID;\n"
        "import Library.Hardware.USB.USBVirtualDevice;\nimport Library.Hardware.USB.USBIP;\n\n"
        "int main() { return USBSetup(0x80, 6, 0x0100, 0, 18).deviceToHost() ? 0 : 1; }\n"
    )
    row = TargetRows.row(target)
    try:
        toolchain = TargetToolchain(row)
    except NativePlanError as error:
        if row.sysroot_kind == "ndk":
            pytest.skip(f"{row.label} is NDK-bound: {error}")
        if row.sysroot_kind == "xcrun":
            pytest.skip(f"{row.label} is Mac-bound: {error}")
        raise
    with TargetEnvironment(row, toolchain, tmp_path / "env").applied():
        environment = {**os.environ, "BTRC_CACHE_DIR": str(tmp_path / "cache"), "BTRC_HOME": str(ROOT / "src")}

        def transpile(source: Path) -> subprocess.CompletedProcess[str]:
            if compiler == "python":
                command = [sys.executable, "-m", "src.compiler.python.main", str(source), "--strict-imports"]
                command += [
                    "--target",
                    target,
                    "--emit-link-plan",
                    str(tmp_path / "plan.json"),
                    "--no-cache",
                    "-o",
                    str(tmp_path / "program.c"),
                ]
            else:
                btrcc = request.getfixturevalue("immutable_btrcc")
                command = [
                    str(btrcc),
                    "--strict-imports",
                    "--target",
                    target,
                    "--emit-link-plan",
                    str(tmp_path / "plan.json"),
                    str(source),
                ]
            return subprocess.run(
                command, cwd=ROOT, env=environment, capture_output=True, text=True, timeout=COMPILE_TIMEOUT
            )

        portable = transpile(values)
        assert portable.returncode == 0, portable.stderr
        selected = transpile(FIXTURE / "USBPlatformAccess.btrc")
        assert selected.returncode == 0, selected.stderr
        plan = (tmp_path / "plan.json").read_text()
        platform = "Windows" if target.startswith("windows") else "Android"
        assert f"{platform}/USBHost.c" in plan
