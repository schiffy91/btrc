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

from tests.unit.python.test_network_runtime import _compile, _transpile

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / "tests" / "native" / "usb"
RUN_TIMEOUT = 60
COMPILE_TIMEOUT = 240


def _require_host() -> None:
    if sys.platform not in ("linux", "darwin"):
        pytest.skip("Library.USB carries transfers over Library.Network, which has Linux and macOS rows only")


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


def test_apple_providers_refuse_the_host_and_the_gadget(
    compiler: str, tmp_path: Path, request: pytest.FixtureRequest
) -> None:
    """macOS has no USB host a program may drive and no device controller; the simulators run the same program."""
    _require_host()
    if sys.platform != "darwin":
        pytest.skip("requires macOS: the Apple USB providers are selected there")
    generated = tmp_path / f"apple-refusals-{compiler}.c"
    executable = tmp_path / f"apple-refusals-{compiler}"
    _transpile(compiler, FIXTURE / "USBAppleRefusals.btrc", generated, request)
    _compile("clang", generated, executable)
    ran = subprocess.run([str(executable)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "PASS: no USB host or device controller for a program on this system\n"
    assert ran.stderr == ""


def test_windows_builds_usb_values_but_no_transport(
    compiler: str, tmp_path: Path, request: pytest.FixtureRequest
) -> None:
    """Descriptors, emulated devices, and socket-backed USB/IP build for Windows; kernel host/gadget need a provider."""
    from src.runtime.link_plan.native_plan import TargetToolchain
    from tests.harness.target_runner import TargetEnvironment, TargetRows

    values = tmp_path / "Values.btrc"
    values.write_text(
        "import Library.Hardware.USB.USBDescriptors;\nimport Library.Hardware.USB.USBHID;\n"
        "import Library.Hardware.USB.USBVirtualDevice;\nimport Library.Hardware.USB.USBIP;\n\n"
        "int main() { return USBSetup(0x80, 6, 0x0100, 0, 18).deviceToHost() ? 0 : 1; }\n"
    )
    row = TargetRows.row("windows-x86_64")
    with TargetEnvironment(row, TargetToolchain(row), tmp_path / "env").applied():
        environment = {**os.environ, "BTRC_CACHE_DIR": str(tmp_path / "cache"), "BTRC_HOME": str(ROOT / "src")}

        def transpile(source: Path) -> subprocess.CompletedProcess[str]:
            if compiler == "python":
                command = [sys.executable, "-m", "src.compiler.python.main", str(source), "--strict-imports"]
                command += ["--target", "windows-x86_64", "--no-cache", "-o", str(source.with_suffix(".c"))]
            else:
                btrcc = request.getfixturevalue("immutable_btrcc")
                command = [str(btrcc), "--strict-imports", "--target", "windows-x86_64", str(source)]
            return subprocess.run(
                command, cwd=ROOT, env=environment, capture_output=True, text=True, timeout=COMPILE_TIMEOUT
            )

        portable = transpile(values)
        assert portable.returncode == 0, portable.stderr
        for module in ("USBHost", "USBGadget"):
            source = tmp_path / f"{module}.btrc"
            source.write_text(f"import Library.Hardware.USB.{module};\n\nint main() {{ return 0; }}\n")
            refused = transpile(source)
            assert refused.returncode != 0
            assert "provider" in refused.stderr
