"""The GUI conformance suite's Android rows: built on a Linux host, run on an emulator.

The suite (tests/native/gui/conformance) is compiled for the device's
ABI through both compilers and linked, through its native plan, into the
shared library of an app: the shim provider's activity
(src/stdlib/GUI/Android/Java), the probe's Java
(conformance/probes/android/java) and the native Vulkan driver. Each case then runs as its own process of the
installed app, started under instrumentation, which is how the system lets
the probe send the app real input.

It needs what the JNI round trip needs (test_native_jni_android.py): an
Android SDK and a device, named the same way. host-android.yml runs it on
its API 29 and 36 x86_64 emulators. BTRC_ANDROID_UI_EVIDENCE names a
directory that receives each compiler's APK and every case's output.
"""

import os
import shlex
import struct
import subprocess
import sys
import time
import tomllib
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.harness.native import NativeBindingPackage
from tests.targets.android.gui import GUIAppBuilder, GUIAppRunner
from tests.unit.python import test_native_ui_shell_windows as shell
from tests.unit.python.native_ui_shell_fixtures import transpile
from tests.unit.python.test_native_jni_android import AndroidBuildTools, android_device  # noqa: F401

REPO = Path(__file__).resolve().parents[3]
SUITE = REPO / "tests/native/gui/conformance"
CASES = tomllib.loads((SUITE / "cases.toml").read_text(encoding="utf-8"))["case"]
NAMES = [case["name"] for case in CASES]
NEEDS = {case["name"]: case["needs"] for case in CASES if "needs" in case}
# What the Android provider has of what a case may need: a web view, and no
# FreeType (a font face from a file is FreeType's, which the NDK does not carry).
HAS = {"web", "modal", "wheel"}
PROBE_JAVA = SUITE / "probes/android/java"
RUNNER = "dev.btrc.probe.Runner"
FRONTENDS = sorted(shell.FRONTENDS)
BUILT = {}


def suite_app(frontend, device, request, tmp_path_factory):
    """Build, package and install the suite through one compiler, once a session; its runner."""
    if frontend in BUILT:
        if isinstance(BUILT[frontend], BaseException):
            # One failure to build or install is every case's: say it once each, without building again.
            raise BUILT[frontend]
        return BUILT[frontend]
    try:
        BUILT[frontend] = build_suite_app(frontend, device, request, tmp_path_factory)
    except BaseException as error:
        BUILT[frontend] = error
        raise
    return BUILT[frontend]


def build_gui_library(source, frontend, request, tools, work):
    with pytest.MonkeyPatch.context() as environment:
        environment.setenv("ANDROID_NDK_HOME", str(tools.ndk))
        environment.setenv("BTRC_NATIVE_TARGET", tools.triple)
        environment.setenv("BTRC_NATIVE_SYSROOT", str(tools.sysroot))
        environment.delenv("BASH_ENV", raising=False)
        generated, plan = work / "Suite.c", work / "Suite.json"
        result = transpile(source, generated, plan, frontend, request, tools.label)
        assert result.returncode == 0, result.stderr
        assert "warning:" not in result.stderr.lower(), result.stderr
        library = work / "libbtrcprogram.so"
        NativePlanBuilder().build(
            plan_path=plan,
            generated_c=generated,
            output=library,
            optimization=2,
            compile_flags=["-fPIC"],
            link_flags=["-shared", "-Wl,-z,max-page-size=16384", "-Wl,--no-undefined"],
        )
    tools.check_alignment(library)
    return library


def build_suite_app(frontend, device, request, tmp_path_factory):
    NativeBindingPackage.require_reader()
    abi = device.property("ro.product.cpu.abi")
    tools = AndroidBuildTools(device.sdk, abi)
    work = tmp_path_factory.mktemp(f"android-conformance-{frontend}")
    library = build_gui_library(SUITE / "Main.btrc", frontend, request, tools, work)
    package = f"dev.btrc.testhost.conformance.{shell.FRONTENDS[frontend]}"
    apk = GUIAppBuilder(device.sdk, abi=abi).package(
        program=library,
        libraries=[],
        package=package,
        label=f"BTRC conformance ({shell.FRONTENDS[frontend]})",
        output=work / f"gui-conformance-{shell.FRONTENDS[frontend]}-{tools.label}.apk",
        work=work / "apk",
        java=[PROBE_JAVA],
        instrumentation=RUNNER,
    )
    evidence = os.environ.get("BTRC_ANDROID_UI_EVIDENCE")
    if evidence:
        Path(evidence).mkdir(parents=True, exist_ok=True)
        (Path(evidence) / apk.name).write_bytes(apk.read_bytes())
    runner = GUIAppRunner(device.sdk, device.serial, package, instrumentation=RUNNER)
    runner.install(apk)
    web = runner.put(SUITE / "web", "web")
    request.session.addfinalizer(runner.uninstall)
    return runner, web


@pytest.mark.parametrize("frontend", FRONTENDS)
@pytest.mark.parametrize("name", [name for name in NAMES if name not in NEEDS or NEEDS[name] in HAS])
def test_android_conformance_case(name, frontend, android_device, request, tmp_path_factory):  # noqa: F811
    if sys.platform != "linux":
        pytest.skip("requires an Android SDK and device: the app is built with the Linux NDK")
    runner, web = suite_app(frontend, android_device, request, tmp_path_factory)
    # The probe sends real input: the emulator is a session made for tests.
    status, stdout, stderr = runner.run([name], {"BTRC_UI_PRIVATE_SESSION": "1", "BTRC_CONFORMANCE_WEB": web}, 180)
    passed = status == 0 and f"CASE {name} PASS" in stdout
    report = f"{name} on Android API {android_device.property('ro.build.version.sdk')} ({frontend})\n{stdout}{stderr}"
    if not passed:
        report += f"\nexit status: {status}\n"
    evidence = os.environ.get("BTRC_ANDROID_UI_EVIDENCE")
    if evidence:
        stem = f"{shell.FRONTENDS[frontend]}-{name}"
        (Path(evidence) / f"{stem}.txt").write_text(report, encoding="utf-8")
        if not passed:
            # The next case clears logcat. Keep the driver and linker messages
            # preceding a framework abort, even if the program printed nothing.
            logs = android_device.adb("logcat", "-d", "-v", "threadtime", *android_device.BUFFERS, check=False)
            (Path(evidence) / f"{stem}-logcat.txt").write_text(logs.stdout + logs.stderr, encoding="utf-8")
    assert passed, report


def _paeth_predictor(left: int, up: int, up_left: int) -> int:
    estimate = left + up - up_left
    dl = abs(estimate - left)
    du = abs(estimate - up)
    dul = abs(estimate - up_left)
    if dl <= du and dl <= dul:
        return left
    return up if du <= dul else up_left


def _decode_png(raw: bytes) -> tuple[int, int, int, bytes] | None:
    if len(raw) < 33 or raw[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    offset = 8
    width = height = bpp = 0
    idat = bytearray()
    while offset + 12 <= len(raw):
        length = struct.unpack_from(">I", raw, offset)[0]
        kind = raw[offset + 4 : offset + 8]
        data_start = offset + 8
        data_end = data_start + length
        if data_end + 4 > len(raw):
            return None
        if kind == b"IHDR":
            if length != 13:
                return None
            width, height, depth, color, compression, filter_method, interlace = struct.unpack_from(
                ">IIBBBBB", raw, data_start
            )
            if depth != 8 or color not in (2, 6) or compression != 0 or filter_method != 0 or interlace != 0:
                return None
            if width <= 0 or height <= 0:
                return None
            bpp = 3 if color == 2 else 4
        elif kind == b"IDAT":
            idat.extend(raw[data_start:data_end])
        elif kind == b"IEND":
            break
        offset = data_end + 4
    if not width or not height or not bpp or not idat:
        return None
    try:
        inflated = zlib.decompress(bytes(idat))
    except zlib.error:
        return None
    stride = width * bpp
    if len(inflated) < height * (stride + 1):
        return None
    pixels = bytearray(height * stride)
    prev = bytearray(stride)
    pos = 0
    for y in range(height):
        flt = inflated[pos]
        pos += 1
        row = bytearray(inflated[pos : pos + stride])
        pos += stride
        if flt == 0:
            pass
        elif flt == 1:
            for i in range(bpp, stride):
                row[i] = (row[i] + row[i - bpp]) & 0xFF
        elif flt == 2:
            for i in range(stride):
                row[i] = (row[i] + prev[i]) & 0xFF
        elif flt == 3:
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif flt == 4:
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                up = prev[i]
                up_left = prev[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + _paeth_predictor(left, up, up_left)) & 0xFF
        else:
            return None
        pixels[y * stride : (y + 1) * stride] = row
        prev = row
    return width, height, bpp, bytes(pixels)


def _decode_screen(raw: bytes) -> tuple[int, int, int, memoryview, str] | None:
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        decoded = _decode_png(raw)
        if decoded is None:
            return None
        width, height, bpp, pixels = decoded
        return width, height, bpp, memoryview(pixels), "png"
    # Raw screencap emits a native-endian header and tightly packed RGBA pixels.
    if len(raw) < 16:
        return None
    width, height, format_code = struct.unpack_from("<3I", raw)
    start = len(raw) - width * height * 4
    if width <= 0 or height <= 0 or format_code not in (1, 2) or start not in (12, 16):
        return None
    return width, height, 4, memoryview(raw)[start:], f"raw(fmt={format_code},hdr={start})"


def _scan_shared_frame(raw: bytes) -> tuple[bool, str]:
    decoded = _decode_screen(raw)
    if decoded is None:
        head = raw[:16].hex()
        return False, f"undecodable capture ({len(raw)} bytes, head={head})"
    width, height, bpp, pixels, kind = decoded
    # A column of red above blue must be wide enough to be the frame.
    # Status-bar icons and single-color window backgrounds cannot satisfy this.
    # SurfaceFlinger/SwiftShader bilinear scaling mixes ~8-10px across the seam
    # and slightly tints pure primaries (~16/255), so sample at 4px with margin.
    step = 4
    matching = []
    red_cols = 0
    blue_cols = 0
    for x in range(0, width, step):
        red, blue = [], []
        for y in range(0, height, step):
            i = (y * width + x) * bpp
            r, g, b = pixels[i], pixels[i + 1], pixels[i + 2]
            if r >= 200 and g <= 50 and b <= 50:
                red.append(y)
            if b >= 200 and g <= 50 and r <= 50:
                blue.append(y)
        if len(red) >= 6:
            red_cols += 1
        if len(blue) >= 6:
            blue_cols += 1
        if len(red) >= 6 and len(blue) >= 6 and red[-1] < blue[0] <= red[-1] + 32:
            matching.append(x)
    found = any(matching[i + 14] - x == 56 for i, x in enumerate(matching[:-14]))
    summary = (
        f"{kind} {width}x{height}x{bpp}: red_cols={red_cols}, blue_cols={blue_cols}, "
        f"matching_cols={len(matching)}, found={found}"
    )
    return found, summary


def frame_on_screen(raw: bytes) -> bool:
    return _scan_shared_frame(raw)[0]


def test_frame_on_screen_decodes_png_and_raw() -> None:
    def make_rgba(width: int, height: int, pattern: str) -> bytes:
        buf = bytearray(width * height * 4)
        for y in range(height):
            for x in range(width):
                r, g, b = 30, 30, 30
                if 20 <= x < 120:
                    if pattern == "valid":
                        if 40 <= y < 80:
                            r, g, b = 255, 16, 16
                        elif 80 <= y < 90:
                            r, g, b = 128, 16, 128  # bilinear transition band
                        elif 90 <= y < 130:
                            r, g, b = 16, 16, 255
                    elif pattern == "inverted":
                        if 40 <= y < 80:
                            r, g, b = 16, 16, 255
                        elif 84 <= y < 124:
                            r, g, b = 255, 16, 16
                    elif pattern == "solid-red":
                        if 40 <= y < 130:
                            r, g, b = 255, 0, 0
                i = (y * width + x) * 4
                buf[i : i + 4] = bytes((r, g, b, 255))
        return bytes(buf)

    def encode_png(width: int, height: int, rgba: bytes, flt: int = 1) -> bytes:
        def chunk(tag: bytes, payload: bytes) -> bytes:
            crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
            return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

        stride = width * 4
        scanlines = bytearray()
        prev = bytes(stride)
        for y in range(height):
            row = rgba[y * stride : (y + 1) * stride]
            scanlines.append(flt)
            if flt == 0:
                scanlines.extend(row)
            elif flt == 1:
                scanlines.extend((row[i] - (row[i - 4] if i >= 4 else 0)) & 0xFF for i in range(stride))
            elif flt == 2:
                scanlines.extend((row[i] - prev[i]) & 0xFF for i in range(stride))
            prev = row
        ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
        return (
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(scanlines)))
            + chunk(b"IEND", b"")
        )

    valid_rgba = make_rgba(160, 160, "valid")
    assert frame_on_screen(struct.pack("<3I", 160, 160, 1) + valid_rgba)
    assert frame_on_screen(encode_png(160, 160, valid_rgba, flt=0))
    assert frame_on_screen(encode_png(160, 160, valid_rgba, flt=1))
    assert frame_on_screen(encode_png(160, 160, valid_rgba, flt=2))
    assert not frame_on_screen(encode_png(160, 160, make_rgba(160, 160, "inverted"), flt=1))
    assert not frame_on_screen(encode_png(160, 160, make_rgba(160, 160, "solid-red"), flt=1))


@pytest.mark.parametrize("frontend", FRONTENDS)
def test_android_shared_frame_case(frontend, android_device, request, tmp_path, tmp_path_factory):  # noqa: F811
    NativeBindingPackage.require_reader()
    device = android_device
    abi = device.property("ro.product.cpu.abi")
    tools = AndroidBuildTools(device.sdk, abi)
    source = SUITE.parent / "android/shared_frame"
    library = build_gui_library(source / "Main.btrc", frontend, request, tools, tmp_path)
    sender = tmp_path / "libframeproducer.so"
    subprocess.run(
        [
            str(tools.readelf.parent / "clang"),
            f"--target={tools.triple}",
            "-std=c11",
            "-O2",
            "-Wall",
            "-Wextra",
            "-Werror",
            str(source / "Producer.c"),
            "-landroid",
            "-Wl,-z,max-page-size=16384",
            "-o",
            str(sender),
        ],
        check=True,
        timeout=120,
    )
    package = f"dev.btrc.testhost.frame.{shell.FRONTENDS[frontend]}"
    apk = GUIAppBuilder(device.sdk, abi=abi).package(
        program=library,
        libraries=[sender],
        package=package,
        label="Shared frame",
        output=tmp_path / "shared-frame.apk",
        work=tmp_path / "apk",
    )
    runner = GUIAppRunner(device.sdk, device.serial, package)
    runner.install(apk)
    request.addfinalizer(runner.uninstall)
    base = runner.adb("shell", "pm", "path", package).stdout.decode().strip().removeprefix("package:")
    install = base.rsplit("/", 1)[0]
    (peer,) = runner.within(f"find {shlex.quote(install)}/lib -name libframeproducer.so").stdout.decode().splitlines()
    with ThreadPoolExecutor(max_workers=2) as worker:
        result = worker.submit(runner.run, timeout=90)
        producer = None
        deadline = time.monotonic() + 90
        shown = False
        last_capture = b""
        last_summary = "no screen capture taken (frame-ready not observed)"
        while time.monotonic() < deadline and not result.done():
            if producer is None:
                if runner.within("test -S files/frame-peer", check=False).returncode == 0:
                    producer = worker.submit(runner.within, f"cd files && exec {shlex.quote(peer)}", timeout=60)
            elif producer.done():
                producer.result()
                if runner.file("frame-ready"):
                    capture = runner.adb("exec-out", "screencap", "-p").stdout
                    last_capture = capture
                    found, last_summary = _scan_shared_frame(capture)
                    if found:
                        shown = True
                        evidence = os.environ.get("BTRC_ANDROID_UI_EVIDENCE")
                        if evidence:
                            directory = Path(evidence)
                            directory.mkdir(parents=True, exist_ok=True)
                            (directory / f"shared-frame-{frontend}.png").write_bytes(capture)
                        runner.within("touch files/frame-captured")
                        break
            time.sleep(0.2)
        status, stdout, stderr = result.result(timeout=100)
    if not shown:
        evidence = os.environ.get("BTRC_ANDROID_UI_EVIDENCE")
        if evidence and last_capture:
            directory = Path(evidence)
            directory.mkdir(parents=True, exist_ok=True)
            (directory / f"shared-frame-{frontend}-timeout.png").write_bytes(last_capture)
    assert status == 0 and shown and "Shared frame captured after producer exit" in stdout, (
        f"{last_summary}\n{stdout}{stderr}"
    )


def test_android_menu_and_contact_frames(android_device, tmp_path, request):  # noqa: F811
    device = android_device
    abi = device.property("ro.product.cpu.abi")
    tools = AndroidBuildTools(device.sdk, abi)
    provider = REPO / "src/stdlib/UI/Native"
    fixture = REPO / "tests/native/gui/android/menus"
    library = tmp_path / "libbtrcprogram.so"
    subprocess.run(
        [
            tools.readelf.parent / "clang",
            f"--target={tools.triple}",
            "-std=c11",
            "-D_GNU_SOURCE",
            "-fPIC",
            "-shared",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-I",
            provider,
            fixture / "MenuTouches.c",
            provider / "Shim/Menu.c",
            provider / "Android/Menus.c",
            provider / "Android/AndroidShim.c",
            provider / "Android/AndroidDrawn.c",
            provider / "Shim/ShimAccessibility.c",
            provider / "Android/AndroidSurface.c",
            "-landroid",
            "-Wl,-z,max-page-size=16384",
            "-Wl,--no-undefined",
            "-o",
            library,
        ],
        check=True,
        timeout=120,
    )
    package = "dev.btrc.testhost.menus"
    apk = GUIAppBuilder(device.sdk, abi=abi).package(
        program=library,
        libraries=[],
        package=package,
        label="Menus",
        output=tmp_path / "menus.apk",
        work=tmp_path / "apk",
        java=[fixture],
    )
    runner = GUIAppRunner(device.sdk, device.serial, package)
    runner.install(apk)
    request.addfinalizer(runner.uninstall)
    status, stdout, stderr = runner.run(timeout=60)
    assert status == 0 and "PASS Android contact frames and menu choices" in stdout, (status, stdout, stderr)
