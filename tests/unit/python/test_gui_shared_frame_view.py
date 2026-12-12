"""Native shared frame delivery through the Library.GUI control."""

import contextlib
import os
import queue
import re
import shlex
import shutil
import struct
import subprocess
import threading
import time
from pathlib import Path

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.harness.toolchains import C_COMPILE_TIMEOUT, TOOL_TIMEOUT
from tests.unit.python.linux_provider_fixtures import build_provider_program, provider_environment, require_linux_reader
from tests.unit.python.native_import_fixtures import REPO, apple_environment
from tests.unit.python.native_import_fixtures import native_compile as native_compile
from tests.unit.python.native_import_fixtures import native_project as native_project


def wait_file(path, process):
    deadline = time.monotonic() + 12
    while not path.exists():
        if process.poll() is not None:
            pytest.fail(f"viewer exited early: {process.stderr.read()}")
        if time.monotonic() >= deadline:
            pytest.fail(f"viewer did not publish {path.name}")
        time.sleep(0.01)
    return path.read_text()


def read_output(process):
    lines = queue.Queue()

    def collect():
        for line in process.stdout:
            lines.put(line.strip())
        lines.put("<producer exited>")

    threading.Thread(target=collect, daemon=True).start()
    return lines


def send(process, lines, address, width, format_code, *, height=None):
    dimensions = "" if height is None else f" {height}"
    process.stdin.write(f"{address} {width} {format_code}{dimensions}\n")
    process.stdin.flush()
    return lines.get(timeout=10)


@pytest.mark.macos_gui
def test_shared_frame_view_checks_sender_format_and_session(native_project, native_compile, gui_provider_root):
    root = native_project[0].parent.parent / "frame-view"
    shutil.copytree(REPO / "tests/native/gui/shared_frame_view", root)
    plan = root / "Program.link.json"
    compiled = native_compile(root / "Main.btrc", plan_path=plan)
    assert compiled.successful, str(compiled.failure) + "\n" + "\n".join(map(str, compiled.diagnostics))
    generated = root / "Program.c"
    generated.write_text(compiled.c_source)
    env = apple_environment()

    def run(command, **kwargs):
        return subprocess.run(command, env=env, **kwargs)

    viewer = root / "viewer"
    NativePlanBuilder(runner=run).build(
        plan_path=plan, generated_c=generated, output=viewer, cc="/usr/bin/clang", cxx="/usr/bin/clang++"
    )
    sender = root / "sender"
    run(
        [
            "/usr/bin/clang",
            "-Wall",
            "-Wextra",
            "-Werror",
            root / "Producer.m",
            "-framework",
            "Foundation",
            "-framework",
            "CoreFoundation",
            "-framework",
            "IOSurface",
            "-o",
            sender,
        ],
        check=True,
    )
    exercise_viewer(root, env, viewer, [sender], "42475241", "52474241", check_8k=True)


PUSHED_FRAMES = 300


@pytest.mark.macos_gui
def test_shared_frame_view_announces_each_frame_in_order(native_project, native_compile, gui_provider_root):
    """A second process publishes frames as fast as the port takes them. The viewer starts no
    timer and posts no work: it presents from frameAvailable alone, and checks the count and order."""
    root = native_project[0].parent.parent / "frame-push"
    shutil.copytree(REPO / "tests/native/gui/shared_frame_view", root)
    plan = root / "Program.link.json"
    compiled = native_compile(root / "PushMain.btrc", plan_path=plan)
    assert compiled.successful, str(compiled.failure) + "\n" + "\n".join(map(str, compiled.diagnostics))
    generated = root / "Program.c"
    generated.write_text(compiled.c_source)
    env = {**apple_environment(), "BTRC_GUI_BACKGROUND": "1"}

    def run(command, **kwargs):
        return subprocess.run(command, env=env, **kwargs)

    viewer = root / "viewer"
    NativePlanBuilder(runner=run).build(
        plan_path=plan, generated_c=generated, output=viewer, cc="/usr/bin/clang", cxx="/usr/bin/clang++"
    )
    sender = root / "sender"
    run(
        [
            "/usr/bin/clang",
            "-Wall",
            "-Wextra",
            "-Werror",
            root / "PushProducer.m",
            "-framework",
            "Foundation",
            "-framework",
            "CoreFoundation",
            "-framework",
            "IOSurface",
            "-o",
            sender,
        ],
        check=True,
    )
    with contextlib.ExitStack() as stack:
        producer = launch(stack, [sender], env)
        app = launch(stack, [viewer, root, str(producer.pid), str(PUSHED_FRAMES)], env)
        address = wait_file(root / "address", app)
        producer.stdin.write(f"{address} {PUSHED_FRAMES}\n")
        producer.stdin.flush()
        assert app.wait(timeout=30) == 0, app.stderr.read()
        assert (root / "verdict").read_text() == f"ok {PUSHED_FRAMES}"
        assert producer.wait(timeout=10) == 0, producer.stderr.read()
        assert re.fullmatch(rf"published {PUSHED_FRAMES} refused \d+", producer.stdout.read().strip())


@pytest.mark.linux_gui
@pytest.mark.parametrize("frontend", ["python", "selfhost"])
def test_linux_shared_frame_view_announces_each_frame_in_order(tmp_path, request, frontend):
    require_linux_reader()
    sources = [("/dev/udmabuf", []), ("/dev/dma_heap/system", ["system"])]
    available = [args for device, args in sources if os.access(device, os.R_OK | os.W_OK)]
    if not os.environ.get("WAYLAND_DISPLAY") or not available:
        pytest.skip("requires Wayland and udmabuf or the Linux system DMA heap")
    source = REPO / "tests/native/gui/shared_frame_view"
    viewer = build_provider_program(source / "PushMain.btrc", tmp_path, frontend, False, request)
    sender = tmp_path / "kernel-producer"
    subprocess.run(
        ["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", source / "ProducerLinuxKernel.c", "-o", sender],
        check=True,
        timeout=C_COMPILE_TIMEOUT,
    )
    frames = 24
    for args in available:
        folder = tmp_path / ("system" if args else "udmabuf")
        folder.mkdir()
        with contextlib.ExitStack() as stack:
            env = provider_environment(False)
            producer = launch(stack, [sender, *args], env)
            lines = read_output(producer)
            app = launch(stack, [viewer, folder, str(producer.pid), str(frames)], env)
            address = wait_file(folder / "address", app)
            for index in range(frames):
                assert send(producer, lines, address, 64 + 2 * index, "1") == "sent"
            assert send(producer, lines, address, 32, "1") == "sent"
            assert app.wait(timeout=30) == 0, app.stderr.read()
            assert (folder / "verdict").read_text() == f"ok {frames}"


@pytest.mark.linux_gui
@pytest.mark.parametrize("frontend", ["python", "selfhost"])
def test_linux_shared_frame_view(tmp_path, request, frontend):
    require_linux_reader()
    sources = [("/dev/udmabuf", []), ("/dev/dma_heap/system", ["system"])]
    available = [args for device, args in sources if os.access(device, os.R_OK | os.W_OK)]
    if not os.environ.get("WAYLAND_DISPLAY") or not available:
        pytest.skip("requires Wayland and udmabuf or the Linux system DMA heap")
    source = REPO / "tests/native/gui/shared_frame_view"
    viewer = build_provider_program(source / "Main.btrc", tmp_path, frontend, False, request)
    sender = tmp_path / "kernel-producer"
    subprocess.run(
        ["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", source / "ProducerLinuxKernel.c", "-o", sender],
        check=True,
        timeout=C_COMPILE_TIMEOUT,
    )
    for args in available:
        folder = tmp_path / ("system" if args else "udmabuf")
        folder.mkdir()
        exercise_viewer(folder, provider_environment(False), viewer, [sender, *args], "1", "0")


def compile_gpu_producer(source, sender):
    flags = subprocess.check_output(
        ["pkg-config", "--cflags", "--libs", "egl", "glesv2", "gbm"], text=True, timeout=TOOL_TIMEOUT
    )
    subprocess.run(
        [
            "cc",
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            source / "ProducerLinux.c",
            *shlex.split(flags),
            "-o",
            sender,
        ],
        check=True,
        timeout=C_COMPILE_TIMEOUT,
    )


@pytest.mark.linux_gui
@pytest.mark.parametrize("frontend", ["python", "selfhost"])
@pytest.mark.parametrize("case", ["session", "capture", "driver"])
def test_wayland_preview_shared_frame_view(tmp_path, request, frontend, case):
    from tests.unit.python.test_wayland_public_preview import build_app

    # build_app asks for the same reader; asking first names the platform, not a device, off Linux.
    require_linux_reader()
    sources = [("/dev/udmabuf", []), ("/dev/dma_heap/system", ["system"])]
    available = [args for device, args in sources if os.access(device, os.R_OK | os.W_OK)]
    if not os.environ.get("WAYLAND_DISPLAY") or not available:
        pytest.skip("requires Wayland and udmabuf or the Linux system DMA heap")
    if not shutil.which("grim"):
        pytest.skip("requires grim for the independent compositor pixel capture")
    source = REPO / "tests/native/gui/shared_frame_view"
    gpu_producer = tmp_path / "egl-producer"
    if case == "driver":
        nodes = sorted(Path("/dev/dri").glob("renderD*"))
        if (
            not nodes
            or subprocess.run(["pkg-config", "--exists", "egl", "glesv2", "gbm"], timeout=TOOL_TIMEOUT).returncode
        ):
            pytest.skip("the GPU producer requires a render node and EGL/GBM development files")
        compile_gpu_producer(source, gpu_producer)
    fixture = "Main.btrc" if case == "session" else "WaylandSharedFrameCapture.btrc"
    viewer = build_app(frontend, source / fixture, tmp_path, request)
    sender = tmp_path / "sender"
    subprocess.run(
        ["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", source / "ProducerLinuxKernel.c", "-o", sender],
        check=True,
        timeout=C_COMPILE_TIMEOUT,
    )
    for args in available:
        folder = tmp_path / ("system" if args else "udmabuf")
        folder.mkdir()
        if case == "session":
            exercise_viewer(folder, os.environ.copy(), viewer, [sender, *args], "1", "0", observe=observe_shared_pixels)
        else:
            with contextlib.ExitStack() as stack:
                command = [sender, *args]
                if case == "driver":
                    command = [sender, folder.name, gpu_producer, nodes[0]]
                producer = launch(stack, command, os.environ)
                lines = read_output(producer)
                app = launch(stack, [viewer, folder, str(producer.pid)], os.environ)
                address = wait_file(folder / "address", app)
                assert send(producer, lines, address, 640, "1") == "sent"
                (folder / "sent").touch()
                wait_file(folder / "shown", app)
                observe_shared_pixels()
                if case == "driver":
                    assert send(producer, lines, address, 320, "1") == "sent"
                    (folder / "reject").touch()
                (folder / "observe-overlay").touch()
                wait_file(folder / "mixed", app)
                # A compositor that imports the driver's buffers shows the frame on a child
                # surface; the viewer checks its own capture of it and adds no overlay to compare.
                if not (folder / "direct").exists():
                    observe_shared_pixels(mixed=True)
                if case == "capture":
                    assert send(producer, lines, address, 320, "1") == "sent"
                    (folder / "alpha").touch()
                    wait_file(folder / "blended", app)
                    observe_shared_pixels(mixed=True, red=128)
                (folder / "finish").touch()
                assert app.wait(timeout=5) == 0, app.stderr.read()


@pytest.mark.linux_gui
@pytest.mark.parametrize("frontend", ["python", "selfhost"])
def test_wayland_direct_shared_frame_capture(tmp_path, request, frontend):
    """Frames the compositor shows on a child surface appear in GUI.capture and the app driver's screenshot.

    One viewer receives every kind of frame the GPU producer makes (ProducerLinux.c): a
    layout Vulkan imports, the driver's own default layout (compressed on NVIDIA, which only
    EGL imports), a frame sent before it is drawn behind a DRM syncobj acquire point whose
    release point must signal once a later frame replaces it, YUV in BT.709, BT.601 and
    BT.2020 and in limited and full range, and the four 10-bit RGB formats. The view's
    telemetry must name the route each capture took and how the acquire point was waited
    for, and the syncobj render node must be closed once the stream stops using syncobjs.

    The viewer runs in a private labwc session rendering on the machine's GPU, so any Linux
    machine with a render node runs this, display or not."""
    from src.devex.driver.btrc_drive import AppDriverClient, decode_png_rgba

    require_linux_reader()
    nodes = sorted(Path("/dev/dri").glob("renderD*"))
    if not nodes:
        pytest.skip("requires a GPU render node")
    missing = [tool for tool in ("labwc", "dbus-daemon", "wlr-randr") if shutil.which(tool) is None]
    if missing:
        pytest.skip(f"the GPU-rendered session needs the dev shell's {', '.join(missing)}")
    if subprocess.run(["pkg-config", "--exists", "egl", "glesv2", "gbm"], timeout=TOOL_TIMEOUT).returncode:
        pytest.skip("the GPU producer requires EGL/GBM development files")
    source = REPO / "tests/native/gui/shared_frame_view"
    viewer = build_provider_program(source / "DirectFrameCapture.btrc", tmp_path, frontend, False, request)
    sender = tmp_path / "egl-producer"
    compile_gpu_producer(source, sender)
    modes = [
        "1",
        "default",
        "explicit",
        "NV12",
        "NV12-601",
        "NV12-2020",
        "NV12-full",
        "P010",
        "P010-2020",
        "XR30",
        "AR30",
        "XB30",
        "AB30",
    ]
    refused = []
    with contextlib.ExitStack() as stack:
        session = stack.enter_context(gpu_wayland_session(tmp_path / "session"))
        # Pytest's worker path can exceed sun_path. The private session
        # already fits a Wayland socket here and owns the directory.
        socket_path = Path(session["XDG_RUNTIME_DIR"]) / "driver"
        # Only the Wayland toolkit hands the frame to a child surface.
        # With the optional modules installed, automatic selection prefers GTK or Qt.
        env = provider_environment(False, BTRC_UI_TOOLKIT="wayland", BTRC_DRIVER_SOCK=str(socket_path), **session)
        for name, software in (
            ("VK_DRIVER_FILES", "BTRC_LAVAPIPE_ICD"),
            ("__EGL_VENDOR_LIBRARY_FILENAMES", "BTRC_MESA_EGL"),
        ):
            # Software drivers a virtual display put in front would hide the GPU.
            if env.get(name) and env.get(name) == env.get(software):
                env.pop(name)
        producer = launch(stack, [sender, str(nodes[0])], env)
        lines = read_output(producer)
        app = launch(stack, [viewer, tmp_path, str(producer.pid)], env)
        address = wait_file(tmp_path / "address", app)
        for step, mode in enumerate(modes):
            assert send(producer, lines, address, 640, mode) == "sent", mode
            (tmp_path / f"sent-{step}").touch()
            sent = time.monotonic()
            deadline = sent + 30
            while not (tmp_path / f"captured-{step}").exists() and not (tmp_path / f"refused-{step}").exists():
                if app.poll() is not None:
                    pytest.fail(f"viewer exited early at {mode}: {app.stderr.read()}")
                assert time.monotonic() < deadline, f"the viewer did not capture the {mode} frame"
                time.sleep(0.01)
            if (tmp_path / f"refused-{step}").exists():
                if step == 0:
                    (tmp_path / "finish").touch()
                    assert app.wait(timeout=10) == 0, app.stderr.read()
                    pytest.skip("the compositor does not import the GPU producer's buffers")
                refused.append(mode)
                continue
            if mode == "explicit":
                # The producer signals the acquire point half a second after sending.
                assert time.monotonic() - sent >= 0.4, "the explicit-sync frame was shown before its acquire point"
            if modes[step - 1 : step] == ["explicit"] and "explicit" not in refused:
                # A newer frame replaced it, so nothing reads the explicit frame's buffer.
                assert send(producer, lines, "-", 640, "released") == "released", "the release point never signaled"
            if step == 0:
                client = AppDriverClient(socket_path, timeout=30)
                stack.callback(client.close)
                client.wait_ready(proc=app)
                screenshot = tmp_path / "screenshot.png"
                reply = client.call("screenshot", {"path": str(screenshot)})
                assert reply.get("ok"), reply
                width, height, rgba = decode_png_rgba(screenshot)
                scale = width // 640
                assert scale >= 1 and height == 400 * scale, (width, height)
                for x, y, color in (
                    (64, 64, (204, 102, 51)),
                    (560, 64, (204, 102, 51)),
                    (64, 256, (51, 102, 204)),
                    (560, 280, (51, 102, 204)),
                    (560, 360, (0, 255, 0)),
                ):
                    offset = (y * scale * width + x * scale) * 4
                    assert tuple(rgba[offset : offset + 4]) == (*color, 255), (x, y, tuple(rgba[offset : offset + 4]))
        reply = client.call("telemetry", {})
        assert reply.get("ok"), reply
        check_frame_telemetry(reply["telemetry"]["shared_frames"], nodes[0], refused)
        (tmp_path / "finish").touch()
        assert app.wait(timeout=10) == 0, app.stderr.read()
    if os.environ.get("BTRC_WAYLAND_RENDERER") == "vulkan":
        # wlroots' Vulkan renderer imports through Vulkan too, so it refuses the driver's
        # compressed default layout, as the capture's own Vulkan route does.
        refused = [mode for mode in refused if mode != "default"]
    assert not refused, f"the compositor did not show these frames: {refused}"


def nvidia_compressed(modifier):
    """DRM_FORMAT_MOD_NVIDIA_BLOCK_LINEAR_2D with a nonzero compression field."""
    return modifier >> 56 == 0x03 and (modifier >> 23) & 0x7 != 0


def check_frame_telemetry(shared, node, refused):
    """The direct test's frames as the view's telemetry recorded them."""
    eight_bit = {"XR24", "AR24", "XB24", "AB24"}
    nvidia = Path(f"/sys/class/drm/{node.name}/device/driver").resolve().name == "nvidia"
    routes = shared["capture"]["routes"]
    assert routes, shared
    for entry in routes:
        modifier = int(entry["modifier"], 16)
        if entry["fourcc"] in {"NV12", "P010"}:
            # Converted from the planes' samples where the layout allows: NVIDIA's EGL
            # ignores a full-range hint.
            assert entry["route"] == "egl-planes" if nvidia else entry["route"].startswith("egl"), entry
        elif entry["fourcc"] not in eight_bit or nvidia_compressed(modifier):
            assert entry["route"] == "egl", entry
        elif nvidia:
            assert entry["route"] == "vulkan", entry
    if nvidia and "default" not in refused:
        # The driver's default layout for XRGB8888 is a compressed one Vulkan does not import.
        assert any(e["fourcc"] == "XR24" and nvidia_compressed(int(e["modifier"], 16)) for e in routes), routes
    assert shared["capture"]["failed"] == 0, shared
    if "explicit" not in refused:
        acquire = shared["acquire"]
        assert acquire["unacquired"] == 0, acquire
        # The syncobj eventfd arrived in Linux 6.6; earlier kernels block briefly instead.
        release = tuple(int(part) for part in re.findall(r"\d+", os.uname().release)[:2])
        expected = "eventfd" if release >= (6, 6) else "blocking"
        assert acquire[expected] == 1, acquire
        assert shared["release"]["signaled"] >= 1, shared
    # Every later frame is implicitly synchronized, and the explicit one was released.
    assert shared["sync_device_open"] is False, shared


@contextlib.contextmanager
def gpu_wayland_session(ready):
    """A private labwc session that renders on the GPU (headless-session.sh --renderer):
    with GLES2, or Vulkan when BTRC_WAYLAND_RENDERER says so. Yields the variables that
    reach it, and ends it on exit."""
    renderer = "vulkan" if os.environ.get("BTRC_WAYLAND_RENDERER") == "vulkan" else "gles2"
    report = 'printf "%s\\n%s\\n%s" "$XDG_RUNTIME_DIR" "$WAYLAND_DISPLAY" "$DBUS_SESSION_BUS_ADDRESS" > "$1.tmp" && mv "$1.tmp" "$1" && exec sleep 3600'
    hidden = (
        "DISPLAY",
        "WAYLAND_DISPLAY",
        "DBUS_SESSION_BUS_ADDRESS",
        "GDK_BACKEND",
        "BTRC_UI_SESSION",
        "BTRC_UI_PRIVATE_SESSION",
    )
    environment = {name: value for name, value in os.environ.items() if name not in hidden}
    log = ready.with_suffix(".log")
    with log.open("w") as diagnostics:
        session = subprocess.Popen(
            [
                REPO / ".github/ci/headless-session.sh",
                "--wayland",
                f"--renderer={renderer}",
                "--",
                "sh",
                "-c",
                report,
                "sh",
                ready,
            ],
            cwd=REPO,
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=diagnostics,
        )
    try:
        deadline = time.monotonic() + 60
        while not ready.exists():
            if session.poll() is not None:
                pytest.fail(f"the GPU-rendered session did not start: {log.read_text()}")
            assert time.monotonic() < deadline, "the GPU-rendered session did not start in time"
            time.sleep(0.05)
        runtime, display, bus = ready.read_text().split("\n")
        yield {
            "XDG_RUNTIME_DIR": runtime,
            "WAYLAND_DISPLAY": display,
            "DBUS_SESSION_BUS_ADDRESS": bus,
            "GDK_BACKEND": "wayland",
            "BTRC_UI_SESSION": "wayland",
            "BTRC_UI_PRIVATE_SESSION": "1",
        }
    finally:
        session.terminate()
        try:
            session.wait(timeout=30)
        except subprocess.TimeoutExpired:
            session.kill()
            session.wait()


def observe_shared_pixels(mixed=False, red=255):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        ppm = subprocess.check_output(["grim", "-t", "ppm", "-"], timeout=5)
        header = re.match(rb"P6\s+(\d+)\s+(\d+)\s+255\s", ppm)
        assert header
        width, height = map(int, header.groups())
        pixels = memoryview(ppm)[header.end() :]
        assert len(pixels) == width * height * 3
        reds = blues = greens = red_y = blue_y = 0
        for i, (r, g, b) in enumerate(struct.iter_unpack("BBB", pixels)):
            if (r, g, b) == (red, 0, 0):
                reds += 1
                red_y += i // width
            elif (r, g, b) == (0, 0, 255):
                blues += 1
                blue_y += i // width
            elif (r, g, b) == (0, 255, 0):
                greens += 1
        if red_y * blues < blue_y * reds:
            if mixed and reds >= 24000 and greens >= 18500 and blues >= 12500:
                return
            if not mixed and min(reds, blues) >= 80000:
                return
        time.sleep(0.05)
    pytest.fail("shared-frame pixels did not show the producer's red upper and blue lower halves")


def launch(stack, argv, env):
    proc = subprocess.Popen(
        argv, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )
    stack.enter_context(proc)
    stack.callback(lambda: proc.kill() if proc.poll() is None else None)
    return proc


def exercise_viewer(root, env, viewer, sender, valid, invalid, *, verify_dxgi=False, observe=None, check_8k=False):
    with contextlib.ExitStack() as stack:
        producer = launch(stack, sender, env)
        stranger = launch(stack, sender, env)
        outputs = {peer: read_output(peer) for peer in (producer, stranger)}
        app = launch(stack, [viewer, root, str(producer.pid)], env)
        first = wait_file(root / "first", app)
        address = first
        for step, (peer, width, fourcc) in enumerate(
            [
                (stranger, 640, valid),
                (producer, 640, invalid),
                (producer, 640, valid),
                (producer, 320, valid),
                (producer, 320, valid),
            ]
        ):
            if step == 4:
                (root / "reconnect").touch()
                address = wait_file(root / "second", app)
                assert address != first
                assert send(producer, outputs[producer], first, width, fourcc) == "closed"
            assert send(peer, outputs[peer], address, width, fourcc) == "sent"
            (root / f"sent-{step}").touch()
            wait_file(root / f"done-{step}", app)
            if verify_dxgi:
                assert outputs[peer].get(timeout=5) == ("accepted" if step >= 2 else "rejected")
                if step >= 2:
                    subprocess.run([*sender, "--pixels", str(app.pid)], check=True, timeout=10, env=env)
            if step == 2 and observe:
                observe()
        if check_8k:
            assert send(producer, outputs[producer], address, 7680, valid, height=4320) == "sent"
            (root / "sent-5").touch()
            wait_file(root / "done-5", app)
        (root / "finish").touch()
        assert app.wait(timeout=5) == 0, app.stderr.read()
        assert send(producer, outputs[producer], address, 320, valid) == "closed"
