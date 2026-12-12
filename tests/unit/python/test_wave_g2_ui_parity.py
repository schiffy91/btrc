"""Wave G2 6-platform UI parity tests: UITelemetry, UIAppDriver, @ui affinity & Clipboard."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import pytest

from src.compiler.python.application.compiler import Compiler, CompilerOptions
from src.compiler.python.frontend import sources as frontend_sources
from src.compiler.python.frontend.packages import (
    PackageManifestReader,
    PackageManifestValidator,
    PackageTarget,
)
from src.devex.driver import btrc_drive
from src.runtime.link_plan.native_plan import NativePlanBuilder, NativePlanError, TargetToolchain
from tests.unit.python.dom_host_fixtures import keep_host_services

REPO = Path(__file__).resolve().parents[3]
UI_NATIVE = REPO / "src/stdlib/UI/Native"

EXPECTED_TELEMETRY_KEYS = {
    "running",
    "pid",
    "uptime_ms",
    "display_refresh_hz",
    "vsync_budget_ms",
    "hitches_16ms",
    "hitches_33ms",
    "hitches_100ms",
    "hitches_500ms",
    "max_hitch_ms",
    "frame_count",
    "frames_presented",
    "present_p50_ms",
    "present_p95_ms",
    "present_p99_ms",
    "present_max_ms",
    "fps_avg",
    "fps_1pct_low",
    "fps_0_1pct_low",
    "dropped_vsyncs",
    "gpu_exec_p95_ms",
    "gpu_exec_max_ms",
    "next_drawable_wait_p95_ms",
    "next_drawable_wait_max_ms",
    "drawable_retries",
    "gpu_errors",
    "input_events_received",
    "coalesce_ratio",
    "phys_footprint_mb",
    "internal_mb",
    "compressed_mb",
    "gpu_allocated_mb",
    "cpu_user_ms",
    "cpu_sys_ms",
    "hitch_samples",
}


def _host_clang() -> str:
    return (
        "/usr/bin/clang"
        if Path("/usr/bin/clang").is_file()
        else (shutil.which("clang") or shutil.which("cc") or "clang")
    )


def test_shim_telemetry_asan_ubsan_hitch_gpu_driver_and_ui_affinity(
    tmp_path: Path,
) -> None:
    """Compile and run ShimTelemetry.c under ASan+UBSan verifying watchdog, GPU rings, Unix+TCP driver, PNG & @ui affinity."""
    cc = _host_clang()
    short_dir = Path(tempfile.mkdtemp(dir="/tmp", prefix="g2s_"))
    sock_path = short_dir / "d.sock"
    unix_shot = tmp_path / "unix_shot.png"
    snap_out = tmp_path / "shim_snap.json"

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        tcp_port = probe.getsockname()[1]
    tcp_endpoint = f"tcp://127.0.0.1:{tcp_port}"

    harness_c = tmp_path / "shim_telemetry_harness.c"
    harness_c.write_text(
        r"""
#define _DARWIN_C_SOURCE 1
#define _POSIX_C_SOURCE 200809L

#include "ShimTelemetry.h"

#include <arpa/inet.h>
#include <assert.h>
#include <netinet/in.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

static void sleepMs(int ms) {
    struct timespec ts;
    ts.tv_sec = ms / 1000;
    ts.tv_nsec = (long)(ms % 1000) * 1000000L;
    nanosleep(&ts, NULL);
}

static atomic_int gWakeCount = 0;
static bool testWakeFn(void) {
    atomic_fetch_add(&gWakeCount, 1);
    return true;
}

static double testRefreshHzFn(void) {
    return 120.0;
}

/* Cross-thread @ui destructor affinity probe */
static pthread_t gUiThread;
static atomic_int gDestroyCalls = 0;
static atomic_int gDestroyedOnUiThread = 0;
static int gDummyUiObj = 42;

static void testUiObjectDestroy(void* obj) {
    assert(obj == &gDummyUiObj);
    if (pthread_equal(pthread_self(), gUiThread)) {
        atomic_fetch_add(&gDestroyedOnUiThread, 1);
    }
    atomic_fetch_add(&gDestroyCalls, 1);
}

static void* workerDropUiObj(void* unused) {
    (void)unused;
    btrcShimUiDestroyDispatch(testUiObjectDestroy, &gDummyUiObj);
    return NULL;
}

/* Live driver round-trip client helper */
typedef struct ClientTask {
    const char* endpoint;
    const char* request;
    char reply[1024];
    bool ok;
} ClientTask;

static void* runDriverClient(void* arg) {
    ClientTask* task = (ClientTask*)arg;
    task->ok = false;
    task->reply[0] = '\0';
    int fd = -1;
    if (strncmp(task->endpoint, "tcp://", 6u) == 0) {
        const char* colon = strrchr(task->endpoint + 6u, ':');
        assert(colon != NULL);
        int port = atoi(colon + 1);
        fd = socket(AF_INET, SOCK_STREAM, 0);
        assert(fd >= 0);
        struct sockaddr_in addr;
        memset(&addr, 0, sizeof(addr));
        addr.sin_family = AF_INET;
        addr.sin_port = htons((uint16_t)port);
        assert(inet_pton(AF_INET, "127.0.0.1", &addr.sin_addr) == 1);
        for (int attempt = 0; attempt < 50; attempt++) {
            if (connect(fd, (struct sockaddr*)&addr, (socklen_t)sizeof(addr)) == 0) {
                break;
            }
            sleepMs(10);
        }
    } else {
        fd = socket(AF_UNIX, SOCK_STREAM, 0);
        assert(fd >= 0);
        struct sockaddr_un addr;
        memset(&addr, 0, sizeof(addr));
        addr.sun_family = AF_UNIX;
        strncpy(addr.sun_path, task->endpoint, sizeof(addr.sun_path) - 1u);
        for (int attempt = 0; attempt < 50; attempt++) {
            if (connect(fd, (struct sockaddr*)&addr, (socklen_t)sizeof(addr)) == 0) {
                break;
            }
            sleepMs(10);
        }
    }
    size_t reqLen = strlen(task->request);
    assert(write(fd, task->request, reqLen) == (ssize_t)reqLen);
    assert(write(fd, "\n", 1u) == 1);
    size_t total = 0u;
    while (total + 1u < sizeof(task->reply)) {
        ssize_t n = read(fd, task->reply + total, sizeof(task->reply) - 1u - total);
        if (n <= 0) {
            break;
        }
        total += (size_t)n;
        task->reply[total] = '\0';
        if (strchr(task->reply, '\n') != NULL) {
            task->ok = true;
            break;
        }
    }
    close(fd);
    return NULL;
}

static atomic_int gDriverWakeCount = 0;
static const char* gShotPath = NULL;
static void testDriverWakeCallback(void) {
    atomic_fetch_add(&gDriverWakeCount, 1);
    BtrcShimTelemetryBuffer* req = btrcShimDriverTakePendingRequest();
    if (req == NULL) {
        return;
    }
    const char* text = btrcShimTelemetryBufferText(req);
    if (strstr(text, "\"screenshot\"") != NULL && gShotPath != NULL) {
        unsigned char rgba[4 * 4 * 4];
        for (int i = 0; i < 16; i++) {
            rgba[i * 4 + 0] = (unsigned char)(10 + i * 12);
            rgba[i * 4 + 1] = 180u;
            rgba[i * 4 + 2] = 90u;
            rgba[i * 4 + 3] = 255u;
        }
        btrcShimDriverCompleteScreenshotResponse(9, true, gShotPath, rgba, 4, 4);
    } else {
        btrcShimDriverCompleteResponse("{\"id\":1,\"ok\":true,\"pong\":true}");
    }
    btrcShimTelemetryBufferRelease(req);
}

static void exerciseDriverEndpoint(const char* endpoint, const char* shotPath) {
    gShotPath = shotPath;
    atomic_store(&gDriverWakeCount, 0);
    assert(btrcShimDriverStart(endpoint, testDriverWakeCallback));
    assert(btrcShimDriverIsRunning());

    /* 1. Ping round-trip */
    ClientTask pingTask;
    pingTask.endpoint = endpoint;
    pingTask.request = "{\"id\":1,\"method\":\"ping\",\"params\":{}}";
    pthread_t c1;
    assert(pthread_create(&c1, NULL, runDriverClient, &pingTask) == 0);
    for (int i = 0; i < 200 && atomic_load(&gDriverWakeCount) < 1; i++) {
        (void)btrcShimDrainPosted(16);
        sleepMs(5);
    }
    assert(pthread_join(c1, NULL) == 0);
    assert(pingTask.ok);
    assert(strstr(pingTask.reply, "\"pong\":true") != NULL);

    /* 2. Off-UI-thread PNG screenshot round-trip */
    ClientTask shotTask;
    shotTask.endpoint = endpoint;
    shotTask.request = "{\"id\":9,\"method\":\"screenshot\",\"params\":{}}";
    pthread_t c2;
    assert(pthread_create(&c2, NULL, runDriverClient, &shotTask) == 0);
    for (int i = 0; i < 200 && atomic_load(&gDriverWakeCount) < 2; i++) {
        (void)btrcShimDrainPosted(16);
        sleepMs(5);
    }
    assert(pthread_join(c2, NULL) == 0);
    assert(shotTask.ok);
    assert(strstr(shotTask.reply, "\"width\":4") != NULL);
    assert(strstr(shotTask.reply, "\"height\":4") != NULL);

    btrcShimDriverStop();
    assert(!btrcShimDriverIsRunning());
}

int main(int argc, char** argv) {
    assert(argc == 5);
    const char* snapPath = argv[1];
    const char* sockPath = argv[2];
    const char* tcpEndpoint = argv[3];
    const char* unixShot = argv[4];

    gUiThread = pthread_self();
    btrcShimTelemetrySetWakeFn(testWakeFn);
    btrcShimTelemetrySetRefreshHzFn(testRefreshHzFn);

    /* 1. Start telemetry watchdog and trigger a deliberate 135 ms UI hitch */
    assert(btrcShimTelemetryStart());
    assert(btrcShimTelemetryIsRunning());
    btrcShimTelemetryReset();

    /* Let watchdog send a ping, then stall the UI thread for 135 ms */
    sleepMs(15);
    sleepMs(135);
    int drained = btrcShimDrainPosted(64);
    assert(drained >= 1);
    assert(atomic_load(&gWakeCount) >= 1);

    /* 2. Exercise 2,100 frames (past 2,048 ring wraparound) across all 5 GPU hooks */
    double baseSec = 100.0;
    for (int i = 0; i < 2100; i++) {
        uint64_t waitNs = (i % 10 == 0) ? 3500000ULL : 400000ULL;
        btrcShimTelemetryRecordGpuAcquire(waitNs, (i % 100) == 0);
        double stepSec = (i % 50 == 0) ? 0.025 : 0.0083333;
        baseSec += stepSec;
        btrcShimTelemetryRecordGpuPresent(baseSec);
        btrcShimTelemetryRecordGpuExecution((i % 20 == 0) ? 4.2 : 1.1, i == 42);
    }
    btrcShimTelemetryRecordGpuError(1ULL);
    btrcShimTelemetryRecordGpuMemory(64ULL * 1024ULL * 1024ULL);
    btrcShimTelemetryRecordInputEvent(4200ULL);

    assert(btrcShimTelemetryHitches16Ms() >= 1ULL);
    assert(btrcShimTelemetryHitches33Ms() >= 1ULL);
    assert(btrcShimTelemetryHitches100Ms() >= 1ULL);
    assert(btrcShimTelemetryMaxHitchMs() >= 100.0);
    assert(btrcShimTelemetryFrameCount() == 2100ULL);
    assert(btrcShimTelemetryGpuErrorCount() == 2ULL);
    assert(btrcShimTelemetryInputEventsReceived() == 4200ULL);
    assert(btrcShimTelemetryDisplayRefreshHz() == 120.0);
    assert(btrcShimTelemetryGpuAllocatedMb() >= 63.9 && btrcShimTelemetryGpuAllocatedMb() <= 64.1);
    assert(btrcShimTelemetryWriteSnapshot(snapPath));

    /* 3. Cross-thread @ui destructor affinity dispatch */
    pthread_t dropWorker;
    assert(pthread_create(&dropWorker, NULL, workerDropUiObj, NULL) == 0);
    assert(pthread_join(dropWorker, NULL) == 0);
    assert(atomic_load(&gDestroyCalls) == 0);
    assert(btrcShimPendingPostedCount() >= 1);
    assert(btrcShimDrainPosted(64) >= 1);
    assert(atomic_load(&gDestroyCalls) == 1);
    assert(atomic_load(&gDestroyedOnUiThread) == 1);

    /* 4. Live Unix domain socket AND TCP loopback UIAppDriver round-trips */
    exerciseDriverEndpoint(sockPath, unixShot);
    char tcpShot[512];
    snprintf(tcpShot, sizeof(tcpShot), "%s.tcp.png", unixShot);
    exerciseDriverEndpoint(tcpEndpoint, tcpShot);

    btrcShimTelemetryStop();
    assert(!btrcShimTelemetryIsRunning());
    printf("SHIM_TELEMETRY_ASAN_OK\n");
    return 0;
}
""",
        encoding="utf-8",
    )

    exe = tmp_path / "shim_telemetry_harness"
    apple_env = {k: v for k, v in os.environ.items() if k not in ("SDKROOT", "DEVELOPER_DIR")}
    compile_res = subprocess.run(
        [
            cc,
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-g",
            "-fsanitize=address,undefined",
            "-I",
            str(UI_NATIVE / "Shim"),
            str(UI_NATIVE / "Shim/ShimTelemetry.c"),
            str(harness_c),
            "-lm",
            "-lpthread",
            "-o",
            str(exe),
        ],
        capture_output=True,
        text=True,
        timeout=60,
        env=apple_env,
    )
    assert compile_res.returncode == 0, compile_res.stdout + compile_res.stderr

    try:
        run_res = subprocess.run(
            [str(exe), str(snap_out), str(sock_path), tcp_endpoint, str(unix_shot)],
            capture_output=True,
            text=True,
            timeout=30,
            env={**apple_env, "ASAN_OPTIONS": "detect_leaks=0"},
        )
    finally:
        shutil.rmtree(short_dir, ignore_errors=True)
    assert run_res.returncode == 0, run_res.stdout + run_res.stderr
    assert "SHIM_TELEMETRY_ASAN_OK" in run_res.stdout

    snap = json.loads(snap_out.read_text(encoding="utf-8"))
    assert EXPECTED_TELEMETRY_KEYS.issubset(snap.keys()), f"Missing keys: {EXPECTED_TELEMETRY_KEYS - set(snap.keys())}"
    assert snap["hitches_16ms"] >= 1
    assert snap["hitches_33ms"] >= 1
    assert snap["hitches_100ms"] >= 1
    assert snap["max_hitch_ms"] >= 100.0
    assert len(snap["hitch_samples"]) >= 1
    assert len(snap["hitch_samples"][0]["stack"]) >= 1
    assert snap["frames_presented"] == 2100
    assert snap["display_refresh_hz"] == pytest.approx(120.0, abs=0.1)
    assert snap["vsync_budget_ms"] == pytest.approx(1000.0 / 120.0, abs=0.05)
    assert snap["dropped_vsyncs"] >= 20
    assert snap["next_drawable_wait_p95_ms"] >= 3.0
    assert snap["drawable_retries"] == 21
    assert snap["gpu_exec_p95_ms"] >= 1.0
    assert snap["gpu_errors"] == 2
    assert snap["gpu_allocated_mb"] == pytest.approx(64.0, abs=0.1)
    assert snap["phys_footprint_mb"] > 0.0
    assert snap["input_events_received"] == 4200
    assert snap["coalesce_ratio"] == pytest.approx(2.0, abs=0.01)

    # Verify both Unix & TCP off-UI-thread PNG captures decode cleanly with exact RGBA pixels.
    for shot in (unix_shot, Path(f"{unix_shot}.tcp.png")):
        assert shot.is_file(), f"Missing screenshot PNG at {shot}"
        w, h, rgba = btrc_drive.decode_png_rgba(shot)
        assert (w, h) == (4, 4)
        assert rgba[:4] == bytes([10, 180, 90, 255])
        assert rgba[4:8] == bytes([22, 180, 90, 255])


def _start_mock_driver_server(
    sock: socket.socket,
) -> tuple[threading.Event, threading.Thread]:
    stop_event = threading.Event()
    sock.settimeout(0.05)

    def serve() -> None:
        while not stop_event.is_set():
            try:
                conn, _ = sock.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            with conn:
                conn.settimeout(2.0)
                buf = b""
                while not stop_event.is_set():
                    try:
                        chunk = conn.recv(4096)
                    except TimeoutError:
                        continue
                    except OSError:
                        break
                    if not chunk:
                        break
                    buf += chunk
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        req = json.loads(line.decode("utf-8"))
                        method = req.get("method")
                        req_id = req.get("id")
                        if method == "ping":
                            reply = {"id": req_id, "ok": True, "pid": os.getpid()}
                        elif method == "inspect":
                            reply = {
                                "id": req_id,
                                "ok": True,
                                "windows": [
                                    {
                                        "index": 0,
                                        "title": "Demo",
                                        "views": [
                                            {
                                                "kind": "button",
                                                "title": "Apply",
                                                "visible": True,
                                                "frame": {
                                                    "x": 20.0,
                                                    "y": 40.0,
                                                    "w": 100.0,
                                                    "h": 30.0,
                                                },
                                            }
                                        ],
                                    }
                                ],
                            }
                        elif method == "click":
                            reply = {
                                "id": req_id,
                                "ok": True,
                                "x": req["params"]["x"],
                                "y": req["params"]["y"],
                            }
                        else:
                            reply = {"id": req_id, "ok": True, "echo": method}
                        conn.sendall((json.dumps(reply) + "\n").encode("utf-8"))

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    return stop_event, thread


def test_btrc_drive_tcp_and_unix_transports_and_mcp(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Verify btrc_drive.py handles both tcp://host:port and AF_UNIX transports cleanly."""
    assert btrc_drive.parse_driver_endpoint("tcp://127.0.0.1:4242") == (
        "tcp",
        ("127.0.0.1", 4242),
    )
    assert btrc_drive.parse_driver_endpoint("tcp://localhost:5000") == (
        "tcp",
        ("localhost", 5000),
    )
    assert btrc_drive.parse_driver_endpoint("tcp://[::1]:6000") == (
        "tcp",
        ("::1", 6000),
    )
    assert btrc_drive.parse_driver_endpoint("127.0.0.1:4242") == (
        "tcp",
        ("127.0.0.1", 4242),
    )
    assert btrc_drive.parse_driver_endpoint("/tmp/app.sock") == (
        "unix",
        "/tmp/app.sock",
    )

    # 1. TCP transport end-to-end
    tcp_srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    tcp_srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    tcp_srv.bind(("127.0.0.1", 0))
    tcp_port = tcp_srv.getsockname()[1]
    tcp_srv.listen(4)
    stop_tcp, tcp_thread = _start_mock_driver_server(tcp_srv)
    try:
        endpoint = f"tcp://127.0.0.1:{tcp_port}"
        client = btrc_drive.AppDriverClient(endpoint, timeout=5.0)
        try:
            assert client.transport == "tcp"
            ping = client.wait_ready(timeout=5.0)
            assert ping["ok"] is True
        finally:
            client.close()

        # Selector click using Shim/Web nested `frame: {x, y, w, h}` format
        mcp = btrc_drive.StdioMcpServer(socket_path=endpoint)
        try:
            mcp_reply = mcp.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "click",
                        "arguments": {"role": "button", "title": "Apply"},
                    },
                }
            )
            assert mcp_reply is not None
            payload = json.loads(mcp_reply["result"]["content"][0]["text"])
            assert payload["ok"] is True, payload
            assert payload["x"] == pytest.approx(70.0)
            assert payload["y"] == pytest.approx(55.0)
        finally:
            if mcp._attached_client is not None:
                mcp._attached_client.close()

        # CLI `cmd` subcommand over TCP
        rc = btrc_drive.main(["cmd", endpoint, "ping"])
        assert rc == 0
        out = json.loads(capsys.readouterr().out)
        assert out["ok"] is True
    finally:
        stop_tcp.set()
        tcp_srv.close()
        tcp_thread.join(timeout=2.0)

    # 2. AF_UNIX transport end-to-end (use short /tmp path for macOS 104-byte sun_path limit)
    unix_dir = Path(tempfile.mkdtemp(dir="/tmp", prefix="g2u_"))
    unix_path = unix_dir / "m.sock"
    unix_srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    unix_srv.bind(str(unix_path))
    unix_srv.listen(4)
    stop_unix, unix_thread = _start_mock_driver_server(unix_srv)
    try:
        client = btrc_drive.AppDriverClient(unix_path, timeout=5.0)
        try:
            assert client.transport == "unix"
            ping = client.wait_ready(timeout=5.0)
            assert ping["ok"] is True
        finally:
            client.close()
    finally:
        stop_unix.set()
        unix_srv.close()
        unix_thread.join(timeout=2.0)
        shutil.rmtree(unix_dir, ignore_errors=True)


def test_web_telemetry_driver_gpu_canvas_and_ui_affinity_e2e(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify WebTelemetry, WebGPUCanvas telemetry, window.__btrcDriver JSON-RPC, and @ui affinity E2E."""
    # Check EM_JS window.__btrcDriver bridge is present in WebDom.c
    webdom_src = (UI_NATIVE / "Web/WebDom.c").read_text(encoding="utf-8")
    assert "window.__btrcDriver" in webdom_src
    assert "_btrcWebDriverHandleJs" in webdom_src

    os.symlink(REPO / "src/runtime", tmp_path / "runtime")
    stdlib = tmp_path / "stdlib"
    shutil.copytree(REPO / "src/stdlib", stdlib)
    ui_native = stdlib / "UI/Native"

    shutil.move(ui_native / "Web", ui_native / "DomHost")
    for btrc_path in (ui_native / "DomHost").glob("*.btrc"):
        btrc_path.write_text(
            btrc_path.read_text(encoding="utf-8").replace("Library.UI.Native.Web.", "Library.UI.Native.DomHost."),
            encoding="utf-8",
        )

    manifest_path = ui_native / "btrc.toml"
    text = manifest_path.read_text(encoding="utf-8")
    text = text.replace(
        'implementation = "MacOS.GUIProvider"',
        'implementation = "DomHost.WebApplication"',
    )
    text = text.replace(
        'implementation = "Shim.GUIProvider"',
        'implementation = "DomHost.WebApplication"',
    )
    text = text.replace('implementation = "MacOS.WebViewProvider"', 'implementation = "DomHost.WebView"')
    text = text.replace('implementation = "Shim.WebViewProvider"', 'implementation = "DomHost.WebView"')
    text = text.replace("Web.Web", "DomHost.Web")
    text = text.replace("Web/WebDom", "DomHost/WebDom")
    text = text.replace(
        '"btrcWebDomDownloadFile",',
        '"btrcWebDomDownloadFile", "btrcWebDomPushDisplayFrame",',
    )
    text = text.replace(
        '"WebView", "ZoomGridInteraction"]',
        '"ApplicationSlot", "DomHost.WebApplication", "DomHost.WebGPUCanvas", "DomHost.WebView", "DomHost.WebWindow", "WebView", "ZoomGridInteraction"]',
    )
    text = text.replace('os = ["web"]', 'os = ["web", "macos", "linux", "windows"]')
    text = keep_host_services(ui_native, text)
    for duplicate in (
        '[[package.providers]]\nmodule = "Native"\nimplementation = "DomHost.WebApplication"\nos = ["web", "macos", "linux", "windows"]\n',
        '[[package.providers]]\nmodule = "WebView"\nimplementation = "DomHost.WebView"\nos = ["web", "macos", "linux", "windows"]\n',
        '[[package.providers]]\nmodule = "SharedFrameView"\nimplementation = "DomHost.WebSharedFrameView"\nos = ["web", "macos", "linux", "windows"]\n',
        '[[package.providers]]\nmodule = "Canvas2DView"\nimplementation = "DomHost.WebCanvas2DView"\nos = ["web", "macos", "linux", "windows"]\n',
    ):
        text = text.replace(duplicate, "", 1)
    manifest_path.write_text(text, encoding="utf-8")
    monkeypatch.setattr(frontend_sources, "_DEFAULT_STDLIB_DIRECTORY", str(stdlib))

    shot_path = tmp_path / "web_driver_shot.png"
    tel_path = tmp_path / "web_telemetry.json"

    program = f"""
import Library.Core.Data.JSON;
import Library.Core.Text.Strings;
import Library.Media.Image;
import Library.System.FileSystem;
import Library.UI.Native;
import Library.UI.Native.App;
import Library.UI.Native.ApplicationSlot;
import Library.UI.Native.DomHost.WebApplication;
import Library.UI.Native.DomHost.WebGPUCanvas;
import Library.UI.Native.DomHost.WebView;
import Library.UI.Native.DomHost.WebWindow;
import Library.UI.Native.IButton;
import Library.UI.Native.IWindow;
import Library.UI.Native.UITelemetry;

class ClickCounter implements IButtonAction {{
	public int clicks = 0;
	public void invoke() {{ self.clicks++; }}
}}

class KeyCounter implements IWindowKeyHandler {{
	public int presses = 0;
	public bool key(AppKeyboardEvent event) {{
		if (event.action == APP_KEY_PRESSED) {{ self.presses++; }}
		return true;
	}}
}}

@ui
class WebUiResource {{
	public int tag;
	public WebUiResource(int tag) {{ self.tag = tag; }}
	public void __del__() {{}}
}}

int main() {{
	var app = WebApplication(128);
	GUIApplicationSlot.active = app;

	// 1. WebTelemetry wired via UITelemetry
	if (!UITelemetry.start()) {{ return 2; }}
	UITelemetry.reset();

	var win = (IWebWindow?)app.createWindow("WaveG2Web", 640.0, 480.0);
	if (win == null) {{ return 1; }}
	var root = WebContainer();
	root.arrange(0.0, 0.0, 640.0, 480.0);
	var btn = WebButton("Launch");
	btn.arrange(40.0, 60.0, 120.0, 40.0);
	var clicks = ClickCounter();
	btn.onAction(clicks, win.scope());
	var gpu = WebGPUCanvas(true);
	gpu.arrange(200.0, 60.0, 64.0, 64.0);
	root.attach(btn);
	root.attach(gpu);
	win.attachRoot(root);
	win.show();

	var keys = KeyCounter();
	win.onKey(keys, win.scope());

	// 2. rAF frames including a 135 ms hitch -> populates hitch buckets & hitch_samples
	btrcWebDomPushDisplayFrame(win.elementId(), 1000000000ULL, 1016666667ULL, 120000, 2.0, 1ULL);
	btrcWebDomPushDisplayFrame(win.elementId(), 1008333333ULL, 1016666667ULL, 120000, 2.0, 2ULL);
	btrcWebDomPushDisplayFrame(win.elementId(), 1143333333ULL, 1151666667ULL, 120000, 2.0, 3ULL);
	app.serviceTurn();

	// 3. WebGPUCanvas telemetry (beginFrame + presentRGBA)
	if (!gpu.poll()) {{ return 3; }}
	var avail = gpu.beginFrame(0.1, 0.2, 0.3, 1.0);
	if (avail != GPU_SURFACE_FRAME_READY) {{ return 4; }}
	var img = Image(16, 16);
	for (int i = 0; i < 16 * 16; i++) {{
		img.data[i * 4 + 0] = 200;
		img.data[i * 4 + 1] = 100;
		img.data[i * 4 + 2] = 50;
		img.data[i * 4 + 3] = 255;
	}}
	if (!gpu.presentRGBA(img)) {{ return 5; }}
	if (!gpu.presentRGBA(img)) {{ return 6; }}

	// 4. WebDriverHost (window.__btrcDriver.send) JSON-RPC full command coverage
	string pingRaw = Strings.copy((char*)btrcWebDriverSendJson("{{\\"id\\":1,\\"method\\":\\"ping\\",\\"params\\":{{}}}}"));
	var pingDoc = JSONValue.parse(pingRaw);
	if (pingDoc.isError() || !pingDoc.get("ok").asBool()) {{ return 7; }}

	string inspectRaw = Strings.copy((char*)btrcWebDriverSendJson("{{\\"id\\":2,\\"method\\":\\"inspect\\",\\"params\\":{{}}}}"));
	var inspectDoc = JSONValue.parse(inspectRaw);
	if (inspectDoc.isError() || !inspectDoc.get("ok").asBool() || inspectDoc.get("windows").length < 1) {{ return 8; }}

	string clickRaw = Strings.copy((char*)btrcWebDriverSendJson("{{\\"id\\":3,\\"method\\":\\"click\\",\\"params\\":{{\\"x\\":100,\\"y\\":80}}}}"));
	var clickDoc = JSONValue.parse(clickRaw);
	if (clickDoc.isError() || !clickDoc.get("ok").asBool() || clicks.clicks != 1) {{ return 9; }}

	string dragRaw = Strings.copy((char*)btrcWebDriverSendJson("{{\\"id\\":4,\\"method\\":\\"drag\\",\\"params\\":{{\\"x1\\":50,\\"y1\\":50,\\"x2\\":150,\\"y2\\":90,\\"steps\\":4}}}}"));
	if (!JSONValue.parse(dragRaw).get("ok").asBool()) {{ return 10; }}

	string scrollRaw = Strings.copy((char*)btrcWebDriverSendJson("{{\\"id\\":5,\\"method\\":\\"trackpad_scroll\\",\\"params\\":{{\\"x\\":100,\\"y\\":80,\\"dx\\":0,\\"dy\\":-24,\\"steps\\":3}}}}"));
	if (!JSONValue.parse(scrollRaw).get("ok").asBool()) {{ return 11; }}

	string swipeRaw = Strings.copy((char*)btrcWebDriverSendJson("{{\\"id\\":6,\\"method\\":\\"trackpad_two_finger_swipe\\",\\"params\\":{{\\"x\\":100,\\"y\\":80,\\"dx\\":30,\\"dy\\":0,\\"steps\\":3}}}}"));
	if (!JSONValue.parse(swipeRaw).get("ok").asBool()) {{ return 12; }}

	string pinchRaw = Strings.copy((char*)btrcWebDriverSendJson("{{\\"id\\":7,\\"method\\":\\"trackpad_pinch\\",\\"params\\":{{\\"x\\":100,\\"y\\":80,\\"magnification\\":0.25,\\"steps\\":3}}}}"));
	if (!JSONValue.parse(pinchRaw).get("ok").asBool()) {{ return 13; }}

	string keyRaw = Strings.copy((char*)btrcWebDriverSendJson("{{\\"id\\":8,\\"method\\":\\"key\\",\\"params\\":{{\\"key\\":\\"enter\\"}}}}"));
	if (!JSONValue.parse(keyRaw).get("ok").asBool() || keys.presses < 1) {{ return 14; }}

	string resizeRaw = Strings.copy((char*)btrcWebDriverSendJson("{{\\"id\\":9,\\"method\\":\\"resize_sweep\\",\\"params\\":{{\\"startW\\":640,\\"startH\\":480,\\"endW\\":720,\\"endH\\":520,\\"steps\\":3}}}}"));
	if (!JSONValue.parse(resizeRaw).get("ok").asBool()) {{ return 15; }}

	string shotRaw = Strings.copy((char*)btrcWebDriverSendJson("{{\\"id\\":10,\\"method\\":\\"screenshot\\",\\"params\\":{{\\"path\\":\\"{shot_path}\\"}}}}"));
	var shotDoc = JSONValue.parse(shotRaw);
	if (shotDoc.isError() || !shotDoc.get("ok").asBool()) {{ return 16; }}

	string telRaw = Strings.copy((char*)btrcWebDriverSendJson("{{\\"id\\":11,\\"method\\":\\"telemetry\\",\\"params\\":{{}}}}"));
	var telDoc = JSONValue.parse(telRaw);
	if (telDoc.isError() || !telDoc.get("ok").asBool()) {{ return 17; }}
	if (!FileSystem.writeText("{tel_path}", telDoc.get("telemetry").stringify())) {{ return 18; }}

	// 5. @ui class instance clean destruction under WebApplication's registered dispatcher
	{{
		var uiObj = WebUiResource(7);
		if (uiObj.tag != 7) {{ return 19; }}
	}}

	string quitRaw = Strings.copy((char*)btrcWebDriverSendJson("{{\\"id\\":12,\\"method\\":\\"quit\\",\\"params\\":{{}}}}"));
	if (!JSONValue.parse(quitRaw).get("ok").asBool()) {{ return 20; }}

	UITelemetry.stop();
	win.close();
	app.serviceTurn();
	GUIApplicationSlot.active = null;
	app.close();
	return 0;
}}
"""
    main_btrc = tmp_path / "WaveG2WebE2E.btrc"
    main_btrc.write_text(program, encoding="utf-8")
    result = Compiler().compile(
        program,
        str(main_btrc),
        CompilerOptions(strict_imports=True, use_cache=False, use_ast_cache=False),
    )
    assert result.successful, f"failure={result.failure}, diagnostics={result.diagnostics}"
    assert result.c_source is not None
    assert result.native_plan is not None

    gen_c = tmp_path / "WaveG2WebE2E.c"
    gen_c.write_text(result.c_source, encoding="utf-8")
    plan_path = tmp_path / "WaveG2WebE2E.plan.json"
    plan_path.write_text(
        json.dumps(
            result.native_plan.as_dict(),
            allow_nan=False,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    exe = tmp_path / "WaveG2WebE2E"
    cc = _host_clang()
    cxx = "/usr/bin/clang++" if Path("/usr/bin/clang++").is_file() else (shutil.which("clang++") or "c++")
    NativePlanBuilder().build(plan_path=plan_path, generated_c=gen_c, output=exe, cc=cc, cxx=cxx)

    proc = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, f"exit={proc.returncode} stdout={proc.stdout} stderr={proc.stderr}"

    # Verify screenshot PNG written by WebDriverHost decodes cleanly
    assert shot_path.is_file()
    sw, sh, _ = btrc_drive.decode_png_rgba(shot_path)
    assert sw > 0 and sh > 0

    # Verify Web telemetry snapshot matches full 6-platform JSON schema
    tel = json.loads(tel_path.read_text(encoding="utf-8"))
    assert EXPECTED_TELEMETRY_KEYS.issubset(tel.keys()), f"Missing keys: {EXPECTED_TELEMETRY_KEYS - set(tel.keys())}"
    assert tel["hitches_16ms"] >= 1
    assert tel["hitches_33ms"] >= 1
    assert tel["hitches_100ms"] >= 1
    assert tel["max_hitch_ms"] >= 100.0
    assert len(tel["hitch_samples"]) >= 1
    assert tel["display_refresh_hz"] == pytest.approx(120.0, abs=0.5)
    assert tel["frames_presented"] >= 2
    assert tel["input_events_received"] >= 1
    assert tel["phys_footprint_mb"] >= 0.0


def test_cross_compile_all_six_platforms_strict_c11_and_objc(tmp_path: Path) -> None:
    """Verify strict -Wall -Wextra -Werror compilation across macOS, Linux, Windows, iOS Simulator, Android, and Web."""
    cc = _host_clang()

    # 1. macOS ObjC AppKitTelemetry.m and AppKitSharedFrame.m (both MRC and ARC)
    if sys.platform == "darwin":
        apple_env = {k: v for k, v in os.environ.items() if k not in ("SDKROOT", "DEVELOPER_DIR")}
        for src_rel, extra, out_name in (
            ("MacOS/AppKitTelemetry.m", [], "appkit_tel.o"),
            ("MacOS/AppKitSharedFrame.m", [], "appkit_shared_frame_mrc.o"),
            ("MacOS/AppKitSharedFrame.m", ["-fobjc-arc"], "appkit_shared_frame_arc.o"),
        ):
            mac_res = subprocess.run(
                [
                    cc,
                    "-x",
                    "objective-c",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    *extra,
                    "-c",
                    str(UI_NATIVE / src_rel),
                    "-o",
                    str(tmp_path / out_name),
                ],
                capture_output=True,
                text=True,
                timeout=60,
                env=apple_env,
            )
            assert mac_res.returncode == 0, f"{src_rel} {extra}: {mac_res.stderr}"

    # 2. WebDom.c (both host strict C11 -pedantic-errors AND -D__EMSCRIPTEN__)
    em_stub = tmp_path / "em_stub"
    (em_stub / "emscripten").mkdir(parents=True)
    (em_stub / "emscripten.h").write_text(
        "#define EMSCRIPTEN_KEEPALIVE\n"
        "#define EM_JS(ret, name, params, ...) static const char* const name##__js = #__VA_ARGS__; extern ret name params\n"
        "#define EM_ASYNC_JS(ret, name, params, ...) static const char* const name##__js = #__VA_ARGS__; extern ret name params\n"
        "double emscripten_get_now(void);\n",
        encoding="utf-8",
    )
    (em_stub / "emscripten/html5.h").write_text("/* stub */\n", encoding="utf-8")
    for extra_flags, out_name in (
        ([], "webdom_host.o"),
        (
            ["-Wno-unused-const-variable", "-D__EMSCRIPTEN__", "-I", str(em_stub)],
            "webdom_em.o",
        ),
    ):
        web_res = subprocess.run(
            [
                cc,
                "-std=c11",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-pedantic-errors",
                *extra_flags,
                "-c",
                str(UI_NATIVE / "Web/WebDom.c"),
                "-o",
                str(tmp_path / out_name),
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert web_res.returncode == 0, web_res.stderr

    # 3. iOS Simulator (arm64-apple-ios17.0-simulator): ShimTelemetry.c + UIKitShim.m
    xcrun = shutil.which("xcrun")
    if xcrun is not None:
        sdk_probe = subprocess.run(
            [xcrun, "--sdk", "iphonesimulator", "--show-sdk-path"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if sdk_probe.returncode == 0 and sdk_probe.stdout.strip():
            ios_sdk = sdk_probe.stdout.strip()
            for src_rel, extra, out_name in (
                ("Shim/ShimTelemetry.c", ["-std=c11"], "ios_shim_tel.o"),
                (
                    "IOS/UIKitShim.m",
                    ["-x", "objective-c", "-fno-objc-arc"],
                    "ios_uikit_shim.o",
                ),
            ):
                res = subprocess.run(
                    [
                        xcrun,
                        "--sdk",
                        "iphonesimulator",
                        "clang",
                        "-target",
                        "arm64-apple-ios17.0-simulator",
                        "-isysroot",
                        ios_sdk,
                        "-Wall",
                        "-Wextra",
                        "-Werror",
                        *extra,
                        "-c",
                        str(UI_NATIVE / src_rel),
                        "-o",
                        str(tmp_path / out_name),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=60,
                )
                assert res.returncode == 0, f"{src_rel}: {res.stderr}"

    # 4. Linux (x86_64-linux-gnu & aarch64-linux-gnu), Windows (x86_64-windows-gnu), Android (-D__ANDROID__) via zig cc
    zig = shutil.which("zig")
    assert zig is not None, "zig toolchain required in devShell for Linux/Windows/Android cross-compile checks"
    android_inc = tmp_path / "android_stub"
    (android_inc / "android").mkdir(parents=True)
    (android_inc / "android/log.h").write_text(
        "#define ANDROID_LOG_ERROR 6\nint __android_log_print(int, const char*, const char*, ...);\n",
        encoding="utf-8",
    )
    (android_inc / "jni.h").write_text(
        """#ifndef JNI_H_STUB
#define JNI_H_STUB
#include <stdint.h>
#define JNIEXPORT
#define JNICALL
#define JNI_FALSE 0
#define JNI_TRUE 1
#define JNI_OK 0
#define JNI_ERR (-1)
#define JNI_ABORT 2
#define JNI_VERSION_1_6 0x00010006
typedef unsigned char jboolean;
typedef signed char jbyte;
typedef uint16_t jchar;
typedef int16_t jshort;
typedef int32_t jint;
typedef int64_t jlong;
typedef float jfloat;
typedef double jdouble;
typedef jint jsize;
typedef void* jobject;
typedef jobject jclass;
typedef jobject jstring;
typedef jobject jarray;
typedef jarray jobjectArray;
typedef jarray jbooleanArray;
typedef jarray jbyteArray;
typedef jarray jintArray;
typedef jarray jfloatArray;
typedef jarray jdoubleArray;
typedef jobject jthrowable;
typedef struct _jmethodID* jmethodID;
typedef struct _jfieldID* jfieldID;
struct JNINativeInterface_;
typedef const struct JNINativeInterface_* JNIEnv;
struct JNIInvokeInterface_;
typedef const struct JNIInvokeInterface_* JavaVM;
struct JNINativeInterface_ {
    jclass (*FindClass)(JNIEnv*, const char*);
    jobject (*NewGlobalRef)(JNIEnv*, jobject);
    void (*DeleteGlobalRef)(JNIEnv*, jobject);
    void (*DeleteLocalRef)(JNIEnv*, jobject);
    jint (*PushLocalFrame)(JNIEnv*, jint);
    jobject (*PopLocalFrame)(JNIEnv*, jobject);
    jboolean (*ExceptionCheck)(JNIEnv*);
    jthrowable (*ExceptionOccurred)(JNIEnv*);
    void (*ExceptionDescribe)(JNIEnv*);
    void (*ExceptionClear)(JNIEnv*);
    jclass (*GetObjectClass)(JNIEnv*, jobject);
    jmethodID (*GetMethodID)(JNIEnv*, jclass, const char*, const char*);
    jmethodID (*GetStaticMethodID)(JNIEnv*, jclass, const char*, const char*);
    jobject (*CallObjectMethod)(JNIEnv*, jobject, jmethodID, ...);
    jobject (*CallStaticObjectMethod)(JNIEnv*, jclass, jmethodID, ...);
    jboolean (*CallStaticBooleanMethod)(JNIEnv*, jclass, jmethodID, ...);
    jint (*CallStaticIntMethod)(JNIEnv*, jclass, jmethodID, ...);
    jlong (*CallStaticLongMethod)(JNIEnv*, jclass, jmethodID, ...);
    jfloat (*CallStaticFloatMethod)(JNIEnv*, jclass, jmethodID, ...);
    jdouble (*CallStaticDoubleMethod)(JNIEnv*, jclass, jmethodID, ...);
    void (*CallStaticVoidMethod)(JNIEnv*, jclass, jmethodID, ...);
    jstring (*NewStringUTF)(JNIEnv*, const char*);
    const char* (*GetStringUTFChars)(JNIEnv*, jstring, jboolean*);
    void (*ReleaseStringUTFChars)(JNIEnv*, jstring, const char*);
    jstring (*NewString)(JNIEnv*, const jchar*, jsize);
    jsize (*GetStringLength)(JNIEnv*, jstring);
    const jchar* (*GetStringChars)(JNIEnv*, jstring, jboolean*);
    void (*ReleaseStringChars)(JNIEnv*, jstring, const jchar*);
    jsize (*GetArrayLength)(JNIEnv*, jarray);
    jobject (*GetObjectArrayElement)(JNIEnv*, jobjectArray, jsize);
    jobjectArray (*NewObjectArray)(JNIEnv*, jsize, jclass, jobject);
    void (*SetObjectArrayElement)(JNIEnv*, jobjectArray, jsize, jobject);
    jbooleanArray (*NewBooleanArray)(JNIEnv*, jsize);
    jbyteArray (*NewByteArray)(JNIEnv*, jsize);
    jintArray (*NewIntArray)(JNIEnv*, jsize);
    jfloatArray (*NewFloatArray)(JNIEnv*, jsize);
    jdoubleArray (*NewDoubleArray)(JNIEnv*, jsize);
    jbyte* (*GetByteArrayElements)(JNIEnv*, jbyteArray, jboolean*);
    void (*ReleaseByteArrayElements)(JNIEnv*, jbyteArray, jbyte*, jint);
    void (*GetIntArrayRegion)(JNIEnv*, jintArray, jsize, jsize, jint*);
    void (*GetFloatArrayRegion)(JNIEnv*, jfloatArray, jsize, jsize, jfloat*);
    void (*SetBooleanArrayRegion)(JNIEnv*, jbooleanArray, jsize, jsize, const jboolean*);
    void (*SetByteArrayRegion)(JNIEnv*, jbyteArray, jsize, jsize, const jbyte*);
    void (*SetIntArrayRegion)(JNIEnv*, jintArray, jsize, jsize, const jint*);
    void (*SetFloatArrayRegion)(JNIEnv*, jfloatArray, jsize, jsize, const jfloat*);
    void (*SetDoubleArrayRegion)(JNIEnv*, jdoubleArray, jsize, jsize, const jdouble*);
};
struct JNIInvokeInterface_ {
    jint (*GetEnv)(JavaVM*, void**, jint);
    jint (*AttachCurrentThread)(JavaVM*, JNIEnv**, void*);
};
#endif
""",
        encoding="utf-8",
    )
    cross_jobs = [
        ("x86_64-linux-gnu", "Shim/ShimTelemetry.c", [], "linux_x64_tel.o"),
        ("aarch64-linux-gnu", "Shim/ShimTelemetry.c", [], "linux_arm64_tel.o"),
        (
            "aarch64-linux-gnu",
            "Shim/ShimTelemetry.c",
            ["-D__ANDROID__"],
            "android_arm64_tel.o",
        ),
        ("x86_64-windows-gnu", "Shim/ShimTelemetry.c", [], "win_x64_tel.o"),
        ("x86_64-linux-gnu", "Linux/Wayland/Platform.c", [], "wayland_platform.o"),
        ("x86_64-windows-gnu", "Windows/Win32Shim.c", [], "win32_shim.o"),
        (
            "aarch64-linux-gnu",
            "Android/AndroidShim.c",
            ["-D__ANDROID__", "-D_POSIX_C_SOURCE=200809L", "-I", str(android_inc)],
            "android_shim.o",
        ),
    ]
    for target, src_rel, extra, out_name in cross_jobs:
        res = subprocess.run(
            [
                zig,
                "cc",
                "-target",
                target,
                "-std=c11",
                "-Wall",
                "-Wextra",
                "-Werror",
                *extra,
                "-c",
                str(UI_NATIVE / src_rel),
                "-o",
                str(tmp_path / out_name),
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert res.returncode == 0, f"{target} {src_rel}: {res.stdout}\n{res.stderr}"


def test_shim_clipboard_and_manifest_parity_across_all_platforms() -> None:
    """Verify non-stub clipboard parity across all 4 Shim backends and 6-platform btrc.toml wiring."""
    # 1. Wayland: real wl_data_device clipboard
    wl_clip = (UI_NATIVE / "Linux/Wayland/Clipboard.c").read_text(encoding="utf-8")
    assert "wl_data_device" in wl_clip and "wl_data_source" in wl_clip
    wl_plat = (UI_NATIVE / "Linux/Wayland/Platform.c").read_text(encoding="utf-8")
    assert "btrcWaylandClipboardSet" in wl_plat
    assert "btrcShimInjectClick" in wl_plat and "btrcShimCaptureWindowRgba" in wl_plat

    # 2. Win32: OpenClipboard with owner window + retry + CF_UNICODETEXT + NULL guard
    win_shim = (UI_NATIVE / "Windows/Win32Shim.c").read_text(encoding="utf-8")
    assert "btrcWinOpenClipboardWithRetry" in win_shim
    assert "CF_UNICODETEXT" in win_shim and "EmptyClipboard()" in win_shim
    assert "btrcShimInjectClick" in win_shim and "btrcShimCaptureWindowRgba" in win_shim

    # 3. iOS: UIPasteboard.generalPasteboard + NULL guard
    ios_shim = (UI_NATIVE / "IOS/UIKitShim.m").read_text(encoding="utf-8")
    assert "UIPasteboard.generalPasteboard" in ios_shim
    assert "if (text == NULL) { return false; }" in ios_shim
    assert "btrcShimInjectClick" in ios_shim and "btrcShimCaptureWindowRgba" in ios_shim

    # 4. Android: ClipboardManager + clipboardHasText() (avoids spurious getPrimaryClip paste toast)
    android_c = (UI_NATIVE / "Android/AndroidShim.c").read_text(encoding="utf-8")
    android_java = (UI_NATIVE / "Android/Java/Shim.java").read_text(encoding="utf-8")
    assert '"clipboardHasText"' in android_c
    assert "static boolean clipboardHasText()" in android_java
    assert "hasPrimaryClip()" in android_java and "getPrimaryClipDescription()" in android_java
    assert "btrcShimInjectClick" in android_c and "btrcShimCaptureWindowRgba" in android_c

    # 5. btrc.toml 6-platform telemetry & driver manifest bindings
    manifest, _ = PackageManifestReader().read_document(str(UI_NATIVE / "btrc.toml"))
    validator = PackageManifestValidator()
    for triple, expected_header in (
        ("macos-aarch64", "MacOS/AppKitTelemetry.h"),
        ("linux-x86_64", "Shim/ShimTelemetry.h"),
        ("windows-x86_64", "Shim/ShimTelemetry.h"),
        ("ios-aarch64-simulator", "Shim/ShimTelemetry.h"),
        ("android-aarch64", "Shim/ShimTelemetry.h"),
    ):
        target = PackageTarget.parse(triple)
        bindings = {
            Path(b.module).relative_to(UI_NATIVE).as_posix(): Path(b.header).relative_to(UI_NATIVE).as_posix()
            for b in validator.bindings(
                manifest,
                str(UI_NATIVE),
                "btrc_stdlib_ui_native",
                str(UI_NATIVE / "btrc.toml"),
            )
            if not b.operating_systems or target.operating_system in b.operating_systems
        }
        assert bindings.get("UITelemetry.btrc") == expected_header, f"{triple}: {bindings.get('UITelemetry.btrc')}"
        assert bindings.get("UIAppDriver.btrc") == expected_header, f"{triple}: {bindings.get('UIAppDriver.btrc')}"

    # 6. Check Shim & Web @ui destructor affinity registration
    shim_app = (UI_NATIVE / "Shim/ShimApplication.btrc").read_text(encoding="utf-8")
    web_app = (UI_NATIVE / "Web/WebApplication.btrc").read_text(encoding="utf-8")
    assert "btrc_register_ui_destructor_dispatcher(ShimApplication.dispatchUiDestroy" in shim_app
    assert "btrc_clear_ui_destructor_dispatcher()" in shim_app
    assert "btrc_register_ui_destructor_dispatcher(WebApplication.dispatchUiDestroy" in web_app
    assert "btrc_clear_ui_destructor_dispatcher()" in web_app

    # 7. Zero third-party Python imports in btrc_drive.py and the driver modules it imports
    driver_package = "src.devex.driver"
    pending = ["btrc_drive"]
    seen: set[str] = set()
    while pending:
        name = pending.pop()
        if name in seen:
            continue
        seen.add(name)
        source = (REPO / "src/devex/driver" / f"{name}.py").read_text(encoding="utf-8")
        for line in source.splitlines():
            stripped = line.strip()
            if stripped.startswith(("import ", "from ")):
                module = stripped.split()[1]
                if module.startswith(f"{driver_package}."):
                    pending.append(module.removeprefix(f"{driver_package}.").split(".")[0])
                    continue
                top = module.split(".")[0]
                assert top in sys.stdlib_module_names or top == "__future__", (
                    f"Non-stdlib import in {name}.py: {module}"
                )


def test_gpu_telemetry_bridge_end_to_end_shim_and_appkit_asan(tmp_path: Path) -> None:
    """Verify Wave G1 gpu_telemetry_bridge.h drives both ShimTelemetry.c and AppKitTelemetry.m with zero double-counting."""
    cc = _host_clang()
    apple_env = {k: v for k, v in os.environ.items() if k not in ("SDKROOT", "DEVELOPER_DIR")}
    gpu_runtime = REPO / "src/runtime/gpu"

    # Separate driver translation unit emitting solely through the portable C11 bridge.
    driver_tu = tmp_path / "fake_gpu_driver_tu.c"
    driver_tu.write_text(
        r"""
#include "gpu_telemetry_bridge.h"

bool driver_tu_bridge_active(void) {
    return btrcGpuTelemetryIsActive();
}

void driver_tu_emit_stream(int frames, uint64_t mem_bytes) {
    uint64_t ts_ns = 10000000000ULL;
    for (int i = 0; i < frames; i++) {
        uint64_t wait_ns = (i % 5 == 0) ? 4000000ULL : 500000ULL;
        bool retried = (i < 3);
        btrcGpuTelemetryEmitAcquire(wait_ns, retried);

        uint64_t interval_ns = (i == 0) ? 0ULL : ((i % 7 == 0) ? 30000000ULL : 16666667ULL);
        ts_ns += (interval_ns > 0ULL) ? interval_ns : 16666667ULL;
        btrcGpuTelemetryEmitPresent(ts_ns, interval_ns);

        uint64_t exec_ns = (i % 4 == 0) ? 5000000ULL : 1200000ULL;
        btrcGpuTelemetryEmitExecution(exec_ns, i == 2);
    }
    btrcGpuTelemetryEmitError(6);
    btrcGpuTelemetryEmitMemory(mem_bytes);
}
""",
        encoding="utf-8",
    )

    # 1. ShimTelemetry.c + driver_tu under ASan+UBSan
    shim_snap = tmp_path / "shim_bridge_snap.json"
    shim_main = tmp_path / "shim_bridge_main.c"
    shim_main.write_text(
        r"""
#include "ShimTelemetry.h"
#include "gpu_telemetry_bridge.h"

#include <assert.h>
#include <stdio.h>

extern bool driver_tu_bridge_active(void);
extern void driver_tu_emit_stream(int frames, uint64_t mem_bytes);

int main(int argc, char** argv) {
    assert(argc == 2);
    const char* snap_path = argv[1];

    /* Unregistered fast path before Start. */
    assert(!btrcGpuTelemetryIsActive());
    assert(!driver_tu_bridge_active());
    driver_tu_emit_stream(5, 16ULL * 1024ULL * 1024ULL);
    assert(btrcShimTelemetryFrameCount() == 0ULL);
    assert(btrcShimTelemetryGpuErrorCount() == 0ULL);

    /* Start registers kShimGpuTelemetryHooks across translation units. */
    assert(btrcShimTelemetryStart());
    assert(btrcGpuTelemetryIsActive());
    assert(driver_tu_bridge_active());
    btrcShimTelemetryReset();

    driver_tu_emit_stream(20, 96ULL * 1024ULL * 1024ULL);
    assert(btrcShimTelemetryFrameCount() == 20ULL);
    assert(btrcShimTelemetryGpuErrorCount() == 2ULL);
    assert(btrcShimTelemetryWriteSnapshot(snap_path));

    /* Stop clears the C11 bridge so subsequent emissions are ignored. */
    btrcShimTelemetryStop();
    assert(!btrcGpuTelemetryIsActive());
    assert(!driver_tu_bridge_active());
    driver_tu_emit_stream(10, 128ULL * 1024ULL * 1024ULL);
    assert(btrcShimTelemetryFrameCount() == 20ULL);
    assert(btrcShimTelemetryGpuErrorCount() == 2ULL);

    printf("SHIM_GPU_BRIDGE_E2E_OK\n");
    return 0;
}
""",
        encoding="utf-8",
    )

    shim_exe = tmp_path / "shim_gpu_bridge_e2e"
    shim_build = subprocess.run(
        [
            cc,
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-g",
            "-fsanitize=address,undefined",
            "-I",
            str(UI_NATIVE / "Shim"),
            "-I",
            str(gpu_runtime),
            str(UI_NATIVE / "Shim/ShimTelemetry.c"),
            str(driver_tu),
            str(shim_main),
            "-lm",
            "-lpthread",
            "-o",
            str(shim_exe),
        ],
        capture_output=True,
        text=True,
        timeout=60,
        env=apple_env,
    )
    assert shim_build.returncode == 0, shim_build.stdout + shim_build.stderr

    shim_run = subprocess.run(
        [str(shim_exe), str(shim_snap)],
        capture_output=True,
        text=True,
        timeout=30,
        env={**apple_env, "ASAN_OPTIONS": "detect_leaks=0:halt_on_error=1", "UBSAN_OPTIONS": "halt_on_error=1"},
    )
    assert shim_run.returncode == 0, shim_run.stdout + shim_run.stderr
    assert "SHIM_GPU_BRIDGE_E2E_OK" in shim_run.stdout

    snap = json.loads(shim_snap.read_text(encoding="utf-8"))
    assert EXPECTED_TELEMETRY_KEYS.issubset(snap.keys())
    assert snap["frames_presented"] == 20
    assert snap["frame_count"] == 20
    assert snap["next_drawable_wait_p95_ms"] >= 3.5
    assert snap["drawable_retries"] == 3
    assert snap["dropped_vsyncs"] >= 2
    assert snap["gpu_exec_p95_ms"] >= 4.5
    assert snap["gpu_errors"] == 2
    assert snap["gpu_allocated_mb"] == pytest.approx(96.0, abs=0.1)

    # 2. macOS AppKitTelemetry.m + real MetalDriver.m + driver_tu under ASan+UBSan
    if sys.platform == "darwin":
        appkit_snap = tmp_path / "appkit_bridge_snap.json"
        appkit_metal_snap = tmp_path / "appkit_metal_snap.json"
        appkit_main = tmp_path / "appkit_bridge_main.m"
        appkit_main.write_text(
            r"""
#import "AppKitTelemetry.h"
#include "btrc_gpu_driver.h"
#include "gpu_telemetry_bridge.h"

#include <assert.h>
#include <stdio.h>

extern bool driver_tu_bridge_active(void);
extern void driver_tu_emit_stream(int frames, uint64_t mem_bytes);
extern const BtrcGpuDriver* btrc_gpu_metal_driver(void);

int main(int argc, char** argv) {
    assert(argc == 3);
    const char* bridge_snap_path = argv[1];
    const char* metal_snap_path = argv[2];

    assert(!btrcGpuTelemetryIsActive());
    assert(!driver_tu_bridge_active());

    assert(btrcTelemetryStart());
    assert(btrcGpuTelemetryIsActive());
    assert(driver_tu_bridge_active());
    btrcTelemetryReset();

    /* Exercise portable C11 bridge across TUs (Vulkan/CUDA/Metal unified path). */
    driver_tu_emit_stream(12, 48ULL * 1024ULL * 1024ULL);
    assert(btrcTelemetryFrameCount() == 12ULL);
    assert(btrcTelemetryGpuErrorCount() == 2ULL);
    assert(btrcTelemetryWriteSnapshot(bridge_snap_path));

    /* Exercise live MetalDriver.m batch submission with BOTH bridges linked:
     * MetalDriver.m must prefer the C11 bridge and skip legacy ObjC hooks. */
    btrcTelemetryReset();
    const BtrcGpuDriver* metal = btrc_gpu_metal_driver();
    if (metal != NULL && metal->available()) {
        BtrcGpuDeviceDescriptor devDesc = {0};
        devDesc.backend = BTRC_GPU_BACKEND_METAL;
        devDesc.deviceIndex = -1;
        BtrcGpuError err = {0};
        BtrcGpuDevice* dev = metal->device_open(&devDesc, &err);
        assert(dev != NULL);

        BtrcGpuBufferDescriptor bufDesc = {0};
        bufDesc.size = 4096u;
        bufDesc.storage = BTRC_GPU_STORAGE_SHARED;
        BtrcGpuBuffer* src = metal->buffer_create(dev, &bufDesc, &err);
        BtrcGpuBuffer* dst = metal->buffer_create(dev, &bufDesc, &err);
        assert(src != NULL && dst != NULL);

        BtrcGpuBatch* batch = metal->batch_begin(dev, &err);
        assert(batch != NULL);
        assert(metal->batch_copy_buffer(batch, src, 0u, dst, 0u, 4096u, &err));
        BtrcGpuFence* fence = metal->batch_submit(batch, &err);
        assert(fence != NULL);
        assert(metal->fence_wait(fence, 5000000000ULL, &err) == BTRC_GPU_FENCE_SIGNALED);
        assert(btrcTelemetryGpuAllocatedMb() > 0.0);
        assert(btrcTelemetryWriteSnapshot(metal_snap_path));
        metal->fence_destroy(fence);
        metal->buffer_destroy(dst);
        metal->buffer_destroy(src);
        metal->device_close(dev);
    } else {
        assert(btrcTelemetryWriteSnapshot(metal_snap_path));
    }

    btrcTelemetryStop();
    assert(!btrcGpuTelemetryIsActive());
    assert(!driver_tu_bridge_active());

    printf("APPKIT_GPU_BRIDGE_E2E_OK\n");
    return 0;
}
""",
            encoding="utf-8",
        )

        appkit_exe = tmp_path / "appkit_gpu_bridge_e2e"
        appkit_build = subprocess.run(
            [
                cc,
                "-Wall",
                "-Wextra",
                "-Werror",
                "-g",
                "-fsanitize=address,undefined",
                "-I",
                str(UI_NATIVE / "MacOS"),
                "-I",
                str(gpu_runtime),
                str(UI_NATIVE / "MacOS/AppKitTelemetry.m"),
                str(REPO / "src/stdlib/GPU/Metal/MetalDriver.m"),
                str(driver_tu),
                str(appkit_main),
                "-framework",
                "AppKit",
                "-framework",
                "Foundation",
                "-framework",
                "QuartzCore",
                "-framework",
                "Metal",
                "-framework",
                "MetalPerformanceShaders",
                "-lm",
                "-lpthread",
                "-o",
                str(appkit_exe),
            ],
            capture_output=True,
            text=True,
            timeout=60,
            env=apple_env,
        )
        assert appkit_build.returncode == 0, appkit_build.stdout + appkit_build.stderr

        appkit_run = subprocess.run(
            [str(appkit_exe), str(appkit_snap), str(appkit_metal_snap)],
            capture_output=True,
            text=True,
            timeout=30,
            env={**apple_env, "ASAN_OPTIONS": "detect_leaks=0:halt_on_error=1", "UBSAN_OPTIONS": "halt_on_error=1"},
        )
        assert appkit_run.returncode == 0, appkit_run.stdout + appkit_run.stderr
        assert "APPKIT_GPU_BRIDGE_E2E_OK" in appkit_run.stdout

        a_snap = json.loads(appkit_snap.read_text(encoding="utf-8"))
        assert EXPECTED_TELEMETRY_KEYS.issubset(a_snap.keys())
        assert a_snap["frames_presented"] == 12
        assert a_snap["frame_count"] == 12
        assert a_snap["next_drawable_wait_p95_ms"] >= 3.5
        assert a_snap["drawable_retries"] == 3
        assert a_snap["gpu_exec_p95_ms"] >= 4.5
        assert a_snap["gpu_errors"] == 2
        assert a_snap["gpu_allocated_mb"] == pytest.approx(48.0, abs=0.1)

        m_snap = json.loads(appkit_metal_snap.read_text(encoding="utf-8"))
        assert EXPECTED_TELEMETRY_KEYS.issubset(m_snap.keys())
        assert m_snap["gpu_errors"] == 0
        assert m_snap["frames_presented"] == 0
        assert m_snap["gpu_exec_max_ms"] >= 0.0


def _build_zig_linux_like_sysroot(zig_libc: Path, root: Path, arch_dirs: tuple[str, ...], *, android: bool) -> Path:
    """Assemble a sysroot from zig's bundled glibc/kernel headers for cross-target native header reading."""
    zig_inc = zig_libc / "include"
    inc = root / "usr" / "include"
    inc.mkdir(parents=True, exist_ok=True)
    for src_name in (*arch_dirs, "any-linux-any", "generic-glibc"):
        src = zig_inc / src_name
        if not src.is_dir():
            continue
        for dirpath, _, filenames in os.walk(src):
            rel = Path(dirpath).relative_to(src)
            dst_dir = inc / rel
            dst_dir.mkdir(parents=True, exist_ok=True)
            for filename in filenames:
                dst = dst_dir / filename
                if not dst.exists():
                    os.symlink(Path(dirpath) / filename, dst)
    if android:
        (inc / "android").mkdir(parents=True, exist_ok=True)
        (inc / "android" / "api-level.h").write_text("#define __ANDROID_API__ 29\n", encoding="utf-8")
        (root / "usr" / "lib" / "aarch64-linux-android" / "29").mkdir(parents=True, exist_ok=True)
    return root


def test_cross_target_ui_native_and_image_compile_all_six_platforms(
    tmp_path: Path,
    immutable_btrcc: Path,
) -> None:
    """Compile UI.Native, UITelemetry, UIAppDriver and PortableEncodedImageDecoder across all 6 targets on both compilers."""
    probe = tmp_path / "CrossTargetUIProbe.btrc"
    probe.write_text(
        """import Library.UI.Native.Native;
import Library.UI.Native.UITelemetry;
import Library.UI.Native.UIAppDriver;
import Library.Media.Image.PortableEncodedImageDecoder;

int main() {
	var dec = PortableEncodedImageDecoder();
	bool running = UITelemetry.isRunning();
	string reply = UIAppDriver.executeJsonCommand("{\\"id\\":1,\\"method\\":\\"ping\\",\\"params\\":{}}");
	bool ok = dec != null && reply.length > 0 && (!running || running);
	if (false) {
		GUI.initialize();
		GUI.close();
	}
	return ok ? 0 : 1;
}
""",
        encoding="utf-8",
    )

    zig_libc = TargetToolchain(PackageTarget.parse("windows-x86_64").row).sysroot()
    target_sysroots: list[tuple[str, Path]] = [
        (
            "linux-x86_64",
            _build_zig_linux_like_sysroot(
                zig_libc,
                tmp_path / "sysroot_linux",
                ("x86-linux-gnu", "x86-linux-any"),
                android=False,
            ),
        ),
        ("windows-x86_64", zig_libc),
        (
            "android-arm64",
            _build_zig_linux_like_sysroot(
                zig_libc,
                tmp_path / "sysroot_android",
                ("aarch64-linux-gnu", "aarch64-linux-any"),
                android=True,
            ),
        ),
    ]
    if sys.platform == "darwin":
        target_sysroots.insert(0, ("macos-arm64", TargetToolchain(PackageTarget.parse("macos-arm64").row).sysroot()))
        try:
            ios_sdk = TargetToolchain(PackageTarget.parse("ios-arm64").row).sysroot()
        except NativePlanError:
            ios_sdk = None
        if ios_sdk is not None:
            target_sysroots.append(("ios-arm64", ios_sdk))

    for target, sysroot in target_sysroots:
        row = PackageTarget.parse(target).row
        env = {
            **os.environ,
            "BTRC_HOME": str(REPO / "src"),
            "BTRC_NATIVE_TARGET": row.triple,
            "BTRC_NATIVE_SYSROOT": str(sysroot),
        }
        for compiler_name, cmd in (
            (
                "btrcpy",
                [
                    sys.executable,
                    "-m",
                    "src.compiler.python.main",
                    "--strict-imports",
                    "--no-cache",
                    "--target",
                    target,
                    str(probe),
                    "-o",
                    str(tmp_path / f"py_{target}.c"),
                ],
            ),
            (
                "btrcc",
                [
                    str(immutable_btrcc),
                    "--strict-imports",
                    "--no-cache",
                    "--target",
                    target,
                    str(probe),
                    "-o",
                    str(tmp_path / f"cc_{target}.c"),
                ],
            ),
        ):
            transpile_timeout = max(300, int(os.environ.get("BTRC_TEST_TRANSPILE_TIMEOUT", "300")))
            res = subprocess.run(cmd, cwd=REPO, env=env, capture_output=True, text=True, timeout=transpile_timeout)
            assert res.returncode == 0, f"{compiler_name} failed for {target}:\n{res.stdout}\n{res.stderr}"

    # 6. Web platform: verify Web provider modules (WebApplication/WebWindow/WebView/WebGPUCanvas) + UITelemetry +
    # UIAppDriver + PortableEncodedImageDecoder on BOTH compilers, plus --target web-wasm32 transpilation.
    web_home = tmp_path / "web_home"
    web_home.mkdir()
    os.symlink(REPO / "src/runtime", web_home / "runtime")
    os.symlink(REPO / "src/language", web_home / "language")
    web_stdlib = web_home / "stdlib"
    shutil.copytree(REPO / "src/stdlib", web_stdlib)
    ui_native = web_stdlib / "UI/Native"
    shutil.move(ui_native / "Web", ui_native / "DomHost")
    for btrc_path in (ui_native / "DomHost").glob("*.btrc"):
        btrc_path.write_text(
            btrc_path.read_text(encoding="utf-8").replace("Library.UI.Native.Web.", "Library.UI.Native.DomHost."),
            encoding="utf-8",
        )
    manifest_path = ui_native / "btrc.toml"
    text = manifest_path.read_text(encoding="utf-8")
    text = text.replace('implementation = "MacOS.GUIProvider"', 'implementation = "DomHost.WebApplication"')
    text = text.replace('implementation = "Shim.GUIProvider"', 'implementation = "DomHost.WebApplication"')
    text = text.replace('implementation = "MacOS.WebViewProvider"', 'implementation = "DomHost.WebView"')
    text = text.replace('implementation = "Shim.WebViewProvider"', 'implementation = "DomHost.WebView"')
    text = text.replace("Web.Web", "DomHost.Web")
    text = text.replace("Web/WebDom", "DomHost/WebDom")
    text = text.replace('os = ["web"]', 'os = ["web", "macos", "linux", "windows"]')
    text = keep_host_services(ui_native, text)
    for duplicate in (
        '[[package.providers]]\nmodule = "Native"\nimplementation = "DomHost.WebApplication"\nos = ["web", "macos", "linux", "windows"]\n',
        '[[package.providers]]\nmodule = "WebView"\nimplementation = "DomHost.WebView"\nos = ["web", "macos", "linux", "windows"]\n',
        '[[package.providers]]\nmodule = "SharedFrameView"\nimplementation = "DomHost.WebSharedFrameView"\nos = ["web", "macos", "linux", "windows"]\n',
        '[[package.providers]]\nmodule = "Canvas2DView"\nimplementation = "DomHost.WebCanvas2DView"\nos = ["web", "macos", "linux", "windows"]\n',
    ):
        text = text.replace(duplicate, "", 1)
    manifest_path.write_text(text, encoding="utf-8")

    host_target = "macos-arm64" if sys.platform == "darwin" else "linux-x86_64"
    host_row = PackageTarget.parse(host_target).row
    host_sysroot = dict(target_sysroots)[host_target]
    web_env = {
        **os.environ,
        "BTRC_HOME": str(web_home),
        "BTRC_NATIVE_TARGET": host_row.triple,
        "BTRC_NATIVE_SYSROOT": str(host_sysroot),
    }
    py_web_overlay = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; "
                "from src.compiler.python.frontend import sources; "
                "from src.compiler.python.application.compiler import Compiler, CompilerOptions; "
                "sources._DEFAULT_STDLIB_DIRECTORY = sys.argv[1]; "
                "src = open(sys.argv[2], encoding='utf-8').read(); "
                "res = Compiler().compile(src, sys.argv[2], CompilerOptions(strict_imports=True, use_cache=False, use_ast_cache=False)); "
                "assert res.successful, f'failure={res.failure} diagnostics={res.diagnostics}'"
            ),
            str(web_stdlib),
            str(probe),
        ],
        cwd=REPO,
        env=web_env,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert py_web_overlay.returncode == 0, (
        f"btrcpy failed for web provider:\n{py_web_overlay.stdout}\n{py_web_overlay.stderr}"
    )

    cc_web_overlay = subprocess.run(
        [
            str(immutable_btrcc),
            "--strict-imports",
            "--no-cache",
            str(probe),
            "-o",
            str(tmp_path / "cc_web_provider.c"),
        ],
        cwd=REPO,
        env=web_env,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert cc_web_overlay.returncode == 0, (
        f"btrcc failed for web provider:\n{cc_web_overlay.stdout}\n{cc_web_overlay.stderr}"
    )

    web_target_probe = tmp_path / "WebWasmProbe.btrc"
    web_target_probe.write_text(
        """#if defined(__EMSCRIPTEN__) && defined(__wasm32__) && defined(BTRC_PLATFORM_WEB)
int webTargetReady() { return 1; }
#else
int webTargetReady() { return 0; }
#endif
int main() { return webTargetReady() == 1 ? 0 : 1; }
""",
        encoding="utf-8",
    )
    for compiler_name, cmd in (
        (
            "btrcpy",
            [
                sys.executable,
                "-m",
                "src.compiler.python.main",
                "--no-stdlib",
                "--no-cache",
                "--target",
                "web-wasm32",
                str(web_target_probe),
                "-o",
                str(tmp_path / "py_web_wasm32.c"),
            ],
        ),
        (
            "btrcc",
            [
                str(immutable_btrcc),
                "--no-stdlib",
                "--no-cache",
                "--target",
                "web-wasm32",
                str(web_target_probe),
                "-o",
                str(tmp_path / "cc_web_wasm32.c"),
            ],
        ),
    ):
        res = subprocess.run(
            cmd,
            cwd=REPO,
            env={**os.environ, "BTRC_HOME": str(REPO / "src")},
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert res.returncode == 0, f"{compiler_name} failed for web-wasm32:\n{res.stdout}\n{res.stderr}"
