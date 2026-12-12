"""Runtime and strict C11 cross-target verification for stdlib platform gaps.

Covers both Slices B1/B2/B3a (Display API, EDR headroom, Win32 Tray, UTF-8 TOML
and IO, FileWatcher, Android ApplicationDirectories, Windows AF_UNIX peer
credentials, WIC and Android image decoders) and GAP-10..GAP-21 plus Wayland
wp_color_manager_v1 EDR headroom and Metal btrc_rotate specialization constants.
"""

from __future__ import annotations

import os
import shutil
import socket
import ssl
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from src.compiler.python.abi.generated import TARGET_ROWS
from src.runtime.link_plan.native_plan import (
    NativePlanBuilder,
    NativePlanError,
    NativePlanReader,
    TargetToolchain,
)
from tests.harness.gpu import (
    BackendComparison,
    Kernel,
    KernelRunner,
    RunnerHeader,
    ShaderHeader,
    VulkanRuntime,
)
from tests.harness.runner import TargetEnvironment, TargetRows
from tests.harness.toolchains import TOOL_TIMEOUT, TRANSPILE_TIMEOUT
from tests.unit.python.gpu_spirv_fixtures import fixtures as gpu_fixtures
from tests.unit.python.gpu_vulkan_kernels import kernels as gpu_kernels
from tests.unit.python.provider_matrix_fixtures import MatrixClassifier, ProviderMatrix, ReferenceResolver

REPO = Path(__file__).resolve().parents[3]
ROWS = {row.label: row for row in TARGET_ROWS}
STRICT_C11 = ["-std=c11", "-pedantic-errors", "-Wall", "-Wextra", "-Werror"]


def _zig_path() -> str:
    zig = shutil.which("zig")
    if zig is None:
        pytest.skip("requires zig on PATH for strict C11 cross-target verification")
    return zig


def _transpile_with_plan(
    source_text: str,
    tmp_path: Path,
    name: str,
    target: str,
    *,
    strict: bool = True,
) -> tuple[Path, Path]:
    """Transpile a BTRC program for a target row and emit its link plan."""
    row = ROWS[target]
    src_path = tmp_path / f"{name}.btrc"
    c_path = tmp_path / f"{name}.c"
    plan_path = tmp_path / f"{name}.link.json"
    src_path.write_text(source_text, encoding="utf-8")

    try:
        toolchain = TargetToolchain(row)
        if not TargetRows.is_host(row) and row.sysroot_kind != "none":
            toolchain.sysroot()
    except NativePlanError as error:
        pytest.skip(f"requires toolchain/sysroot for {target}: {error}")

    with TargetEnvironment(row, toolchain, tmp_path / f"env-{name}-{target}").applied():
        command = [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            "--no-cache",
            "--target",
            target,
            *(["--strict-imports"] if strict else ["--relaxed-imports"]),
            str(src_path),
            "-o",
            str(c_path),
            "--emit-link-plan",
            str(plan_path),
        ]
        completed = subprocess.run(
            command,
            cwd=REPO,
            env={**os.environ, "BTRC_HOME": str(REPO / "src")},
            capture_output=True,
            text=True,
            timeout=TRANSPILE_TIMEOUT,
            check=False,
        )
        assert completed.returncode == 0, f"{target}/{name} transpile failed:\n{completed.stderr}"
    return c_path, plan_path


def _strict_c11_compile_units(
    zig: str,
    zig_target: str,
    c_path: Path,
    plan_path: Path,
    out_dir: Path,
    *,
    compile_generated: bool = True,
    generated_extra: tuple[str, ...] = (),
) -> list[Path]:
    """Compile every C source in the link plan (and optionally generated C) with strict C11."""
    plan = NativePlanReader().read(plan_path)
    out_dir.mkdir(parents=True, exist_ok=True)
    include_flags: list[str] = []
    for directory in plan.include_directories:
        include_flags.extend(["-I", str(directory)])
    define_flags = [f"-D{name}={value}" if value else f"-D{name}" for name, value in plan.defines]

    objects: list[Path] = []
    if compile_generated:
        gen_obj = out_dir / f"{c_path.stem}.o"
        cmd = [
            zig,
            "cc",
            "-target",
            zig_target,
            *STRICT_C11,
            "-Wno-unused-function",
            "-Wno-unused-parameter",
            "-Wno-unused-variable",
            *generated_extra,
            *include_flags,
            *define_flags,
            "-c",
            str(c_path),
            "-o",
            str(gen_obj),
        ]
        res = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, timeout=TOOL_TIMEOUT, check=False)
        assert res.returncode == 0, f"Generated C compile failed ({zig_target}):\n{res.stderr}"
        objects.append(gen_obj)

    for index, unit in enumerate(plan.units):
        if unit.language != "c":
            continue
        unit_obj = out_dir / f"unit-{index}-{unit.path.stem}.o"
        cmd = [
            zig,
            "cc",
            "-target",
            zig_target,
            *STRICT_C11,
            *include_flags,
            *define_flags,
            "-c",
            str(unit.path),
            "-o",
            str(unit_obj),
        ]
        res = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, timeout=TOOL_TIMEOUT, check=False)
        assert res.returncode == 0, f"Native C unit {unit.path} failed ({zig_target}):\n{res.stderr}"
        objects.append(unit_obj)

    return objects


def test_wayland_edr_strict_c11_and_color_manager_wiring(tmp_path: Path) -> None:
    """Wayland Window.c wires wp_color_manager_v1 -> luminances -> EDR headroom and compiles as strict C11."""
    zig = _zig_path()
    wayland_dir = REPO / "src/stdlib/UI/Native/Linux/Wayland"
    shim_dir = REPO / "src/stdlib/UI/Native/Shim"

    for src in (wayland_dir / "Wire.c", wayland_dir / "Window.c"):
        obj = tmp_path / f"{src.stem}.o"
        res = subprocess.run(
            [
                zig,
                "cc",
                "-target",
                "x86_64-linux-gnu",
                *STRICT_C11,
                "-D_GNU_SOURCE=1",
                f"-I{shim_dir}",
                f"-I{wayland_dir}",
                "-c",
                str(src),
                "-o",
                str(obj),
            ],
            cwd=REPO,
            capture_output=True,
            text=True,
            timeout=TOOL_TIMEOUT,
            check=False,
        )
        assert res.returncode == 0, f"Wayland {src.name} strict C11 compile failed:\n{res.stderr}"

    window_src = (wayland_dir / "Window.c").read_text(encoding="utf-8")
    for required in (
        "wp_color_manager_v1",
        "colorManagerEvent",
        "bindColorOutput",
        "colorOutputEvent",
        "queryOutputImageDescription",
        "imageDescEvent",
        "imageDescInfoEvent",
        "outputHeadroom",
        "maxLuminance",
        "referenceLuminance",
    ):
        assert required in window_src, f"Missing Wayland color management symbol {required}"
    assert "btrcWaylandBind(d->wire, name, iface, version, NULL, NULL)" not in window_src


def test_metal_rotate_specialization_constant_parity(tmp_path: Path) -> None:
    """MetalDriver.m specializes btrc_rotate with default function constants and matches Vulkan output."""
    if not KernelRunner.available():
        pytest.skip("requires both a Metal and a Vulkan device")
    from src.compiler.python.backend.msl_emitter import MslEmitter

    env = VulkanRuntime.discover().environment
    wanted = ("scaleValues", "rotate", "histogram")
    header = ShaderHeader()
    compared: list[Kernel] = []
    for fixture in [*gpu_fixtures(), *gpu_kernels()]:
        for entry in fixture.module.entries:
            if entry.name in wanted:
                header.add(fixture.module, entry, MslEmitter.emit(fixture.module, entry))
                compared.append(Kernel.of(fixture.module, entry))
    assert {k.entry.name for k in compared} >= set(wanted)

    runner_header = RunnerHeader(header.text())
    for kernel in compared:
        runner_header.add(kernel)
    runner = KernelRunner.build(runner_header, tmp_path)
    metal = runner.run("metal", env)
    vulkan = runner.run("vulkan", env)
    if metal is None or vulkan is None:
        pytest.skip("requires both a Metal and a Vulkan device")
    assert sorted(metal) == sorted(vulkan)
    problems = [
        problem
        for kernel in compared
        for problem in BackendComparison.problems(kernel, metal[kernel.entry.c_name], vulkan[kernel.entry.c_name])
    ]
    assert not problems, "\n".join(problems[:20])


@pytest.mark.skipif(sys.platform != "darwin", reason="runs native macOS TLS client and Security.framework dlopen check")
def test_macos_tls_client_stream_loopback_and_zero_framework_leakage(tmp_path: Path) -> None:
    """GAP-10: TLSClientStream performs a live TLS handshake on macOS without linking Security.framework."""
    openssl = shutil.which("openssl")
    if openssl is None:
        pytest.skip("requires openssl to create ephemeral loopback certificate")

    ca_key = tmp_path / "ca.key"
    ca_crt = tmp_path / "ca.pem"
    srv_key = tmp_path / "server.key"
    srv_csr = tmp_path / "server.csr"
    srv_crt = tmp_path / "server.pem"
    ext = tmp_path / "ext.cnf"
    ext.write_text(
        "basicConstraints=CA:FALSE\n"
        "keyUsage=digitalSignature\n"
        "extendedKeyUsage=serverAuth\n"
        "subjectAltName=DNS:localhost,IP:127.0.0.1\n",
        encoding="utf-8",
    )
    subprocess.run(
        [
            openssl,
            "req",
            "-x509",
            "-newkey",
            "ec",
            "-pkeyopt",
            "ec_paramgen_curve:prime256v1",
            "-pkeyopt",
            "ec_param_enc:named_curve",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=BtrcTestRootCA",
            "-addext",
            "basicConstraints=critical,CA:TRUE",
            "-addext",
            "keyUsage=critical,keyCertSign,cRLSign",
            "-keyout",
            str(ca_key),
            "-out",
            str(ca_crt),
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )
    subprocess.run(
        [
            openssl,
            "req",
            "-newkey",
            "ec",
            "-pkeyopt",
            "ec_paramgen_curve:prime256v1",
            "-pkeyopt",
            "ec_param_enc:named_curve",
            "-nodes",
            "-subj",
            "/CN=localhost",
            "-keyout",
            str(srv_key),
            "-out",
            str(srv_csr),
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )
    subprocess.run(
        [
            openssl,
            "x509",
            "-req",
            "-sha256",
            "-in",
            str(srv_csr),
            "-CA",
            str(ca_crt),
            "-CAkey",
            str(ca_key),
            "-CAcreateserial",
            "-out",
            str(srv_crt),
            "-days",
            "1",
            "-extfile",
            str(ext),
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )

    program = """import Library.Core.Bytes;
import Library.Core.Time.Timer;
import Library.Net.Sockets;
import Library.Net.TLS.ClientStream;
import Library.Net.TLS.TLSStream;
import Library.System.Platform;

class SocketTransport implements ITLSByteStream {
	private TCPStream socket;

	public SocketTransport(TCPStream socket) { self.socket = socket; }

	public bool send(Bytes data, long long deadline) {
		long long remaining = MonotonicClock.remaining(deadline);
		int timeout = remaining <= 0LL ? 1 : (int)remaining;
		return self.socket.writeBytes(data, timeout);
	}

	public int receive(Bytes into, int maximum, long long deadline) {
		long long remaining = MonotonicClock.remaining(deadline);
		int timeout = remaining <= 0LL ? 1 : (int)remaining;
		return self.socket.readInto(into, maximum, timeout);
	}

	public void close() { self.socket.close(); }
}

int main() {
	int port = Environment.get("BTRC_TLS_PORT", "0").toInt();
	if (port <= 0) { return 2; }
	TCPStream socket = TCPStream.connectHost("127.0.0.1", port, 5000);
	long long deadline = MonotonicClock.deadlineAfter(5000LL);
	TLSClientStream? maybe = TLSClientStream.connect(SocketTransport(socket), "localhost", deadline);
	if (maybe == null) { return 3; }
	TLSClientStream tls = maybe;
	if (!tls.send(Bytes.fromString("hello-btrc"), deadline)) { return 4; }
	Bytes reply = Bytes();
	while (reply.length < 9) {
		int n = tls.receive(reply, 64, deadline);
		if (n <= 0) { break; }
	}
	tls.close();
	if (reply.toStringLossy() != "pong-btrc") { return 5; }
	return 0;
}
"""
    c_path, plan_path = _transpile_with_plan(program, tmp_path, "MacOSTlsProbe", "macos-aarch64")
    plan = NativePlanReader().read(plan_path)
    assert "Security" not in plan.frameworks, f"Security.framework leaked into link plan: {plan.frameworks}"
    assert "CoreFoundation" not in plan.frameworks, f"CoreFoundation leaked into link plan: {plan.frameworks}"

    executable = tmp_path / "MacOSTlsProbe"
    NativePlanBuilder().build(
        plan_path=plan_path,
        generated_c=c_path,
        output=executable,
        cc="/usr/bin/clang",
        cxx="/usr/bin/clang++",
    )

    otool = subprocess.run(
        ["otool", "-L", str(executable)], capture_output=True, text=True, check=True, timeout=TOOL_TIMEOUT
    )
    assert "Security.framework" not in otool.stdout, otool.stdout

    # Also verify Apple/TrustStore.h dlopen path loads real macOS system root anchors.
    anchor_probe = tmp_path / "anchor_probe.c"
    anchor_bin = tmp_path / "anchor_probe"
    anchor_probe.write_text(
        '#include "src/stdlib/Net/TLS/Apple/TrustStore.h"\n'
        "#include <stdio.h>\n"
        "int main(void) {\n"
        '    BtrcTlsAppleBuffer b = btrcTlsAppleSystemAnchors("", "example.com", 1700000000LL);\n'
        "    if (b == NULL || btrcTlsAppleBufferLength(b) < 32) { return 1; }\n"
        "    btrcTlsAppleBufferRelease(b);\n"
        "    return 0;\n"
        "}\n",
        encoding="utf-8",
    )
    sdk = subprocess.run(
        ["/usr/bin/xcrun", "--show-sdk-path"], capture_output=True, text=True, check=True, timeout=TOOL_TIMEOUT
    ).stdout.strip()
    subprocess.run(
        ["/usr/bin/clang", "-isysroot", sdk, *STRICT_C11, f"-I{REPO}", str(anchor_probe), "-o", str(anchor_bin)],
        check=True,
        capture_output=True,
        text=True,
        timeout=TOOL_TIMEOUT,
    )
    anchor_run = subprocess.run([str(anchor_bin)], capture_output=True, text=True, timeout=30, check=False)
    assert anchor_run.returncode == 0, anchor_run.stderr

    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(certfile=str(srv_crt), keyfile=str(srv_key))
    ctx.set_alpn_protocols(["http/1.1"])

    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    port = listener.getsockname()[1]
    server_errors: list[Exception] = []

    def serve() -> None:
        try:
            raw, _ = listener.accept()
            with raw, ctx.wrap_socket(raw, server_side=True) as tls_sock:
                received = tls_sock.recv(64)
                if received == b"hello-btrc":
                    tls_sock.sendall(b"pong-btrc")
                tls_sock.unwrap()
        except Exception as exc:  # pragma: no cover - surfaced by assert below
            server_errors.append(exc)
        finally:
            listener.close()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        run = subprocess.run(
            [str(executable)],
            env={**os.environ, "BTRC_TLS_PORT": str(port), "CURL_CA_BUNDLE": str(ca_crt)},
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    finally:
        thread.join(timeout=10)
    assert not server_errors, server_errors
    assert run.returncode == 0, (run.returncode, run.stdout, run.stderr)


@pytest.mark.skipif(sys.platform != "darwin", reason="tests macOS/iOS Apple HTTP & Bluetooth ObjC shims with UBSan")
def test_apple_http_and_bluetooth_ubsan_and_ios_sdk_compile(tmp_path: Path) -> None:
    """GAP-11 & GAP-20: verify #undef dispatch_once under UBSan, btrcAppleSystemProxy, btrcMacClassicError, and iOS SDK."""
    sdk = subprocess.run(
        ["/usr/bin/xcrun", "--show-sdk-path"], capture_output=True, text=True, check=True, timeout=TOOL_TIMEOUT
    ).stdout.strip()
    driver_m = tmp_path / "apple_ubsan_driver.m"
    driver_bin = tmp_path / "apple_ubsan_driver"
    driver_m.write_text(
        '#import "src/stdlib/Net/HTTP/Apple/URLSessionTransport.h"\n'
        '#import "src/stdlib/Hardware/Bluetooth/Apple/RunLoop.h"\n'
        '#import "src/stdlib/Hardware/Bluetooth/MacOS/Classic.h"\n'
        "#include <errno.h>\n"
        "#include <stdlib.h>\n"
        "#include <sys/socket.h>\n"
        "#include <unistd.h>\n"
        "int main(void) {\n"
        "    char* proxy = NULL;\n"
        "    int proxyLen = 0;\n"
        '    int okProxy = btrcAppleSystemProxy("https://example.com/", &proxy, &proxyLen);\n'
        "    (void)okProxy;\n"
        "    free(proxy);\n"
        "    __block int ran = 0;\n"
        "    btrcBluetoothOnRunLoop(^{ ran = 42; });\n"
        "    if (ran != 42) { return 1; }\n"
        "    int pair[2];\n"
        "    if (socketpair(AF_UNIX, SOCK_DGRAM, 0, pair) != 0) { return 2; }\n"
        "    int okErr = btrcMacClassicError(pair[0]);\n"
        "    close(pair[0]);\n"
        "    close(pair[1]);\n"
        "    if (okErr != 0) { return 3; }\n"
        "    int badErr = btrcMacClassicError(-1);\n"
        "    if (badErr != EBADF) { return 4; }\n"
        "    return 0;\n"
        "}\n",
        encoding="utf-8",
    )
    build = subprocess.run(
        [
            "/usr/bin/clang",
            "-isysroot",
            sdk,
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-fsanitize=undefined",
            "-fno-sanitize-recover=all",
            f"-I{REPO}",
            str(driver_m),
            str(REPO / "src/stdlib/Net/HTTP/Apple/URLSessionTransport.m"),
            str(REPO / "src/stdlib/Net/HTTP/Apple/URLSessionTrust.m"),
            str(REPO / "src/stdlib/Net/HTTP/Apple/NetworkTLSTransport.m"),
            str(REPO / "src/stdlib/Net/HTTP/Unix/ClientResolver.c"),
            str(REPO / "src/stdlib/Hardware/Bluetooth/Apple/RunLoop.m"),
            str(REPO / "src/stdlib/Hardware/Bluetooth/MacOS/Classic.m"),
            "-framework",
            "Foundation",
            "-framework",
            "CoreFoundation",
            "-framework",
            "CFNetwork",
            "-framework",
            "Network",
            "-framework",
            "Security",
            "-framework",
            "IOBluetooth",
            "-o",
            str(driver_bin),
        ],
        capture_output=True,
        text=True,
        timeout=TOOL_TIMEOUT,
        check=False,
    )
    assert build.returncode == 0, build.stderr
    ran = subprocess.run([str(driver_bin)], capture_output=True, text=True, timeout=30, check=False)
    assert ran.returncode == 0, (ran.returncode, ran.stderr)

    # Also compile both Apple HTTP Objective-C files against the iOS Simulator SDK if installed.
    ios_sdk_proc = subprocess.run(
        ["/usr/bin/xcrun", "--sdk", "iphonesimulator", "--show-sdk-path"],
        capture_output=True,
        text=True,
        timeout=TOOL_TIMEOUT,
        check=False,
    )
    if ios_sdk_proc.returncode == 0 and ios_sdk_proc.stdout.strip():
        ios_sdk = ios_sdk_proc.stdout.strip()
        for src in (
            REPO / "src/stdlib/Net/HTTP/Apple/URLSessionTransport.m",
            REPO / "src/stdlib/Net/HTTP/Apple/NetworkTLSTransport.m",
        ):
            res = subprocess.run(
                [
                    "/usr/bin/clang",
                    "-target",
                    "arm64-apple-ios17.0-simulator",
                    "-isysroot",
                    ios_sdk,
                    "-std=c11",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-c",
                    str(src),
                    "-o",
                    str(tmp_path / f"ios-{src.stem}.o"),
                ],
                capture_output=True,
                text=True,
                timeout=TOOL_TIMEOUT,
                check=False,
            )
            assert res.returncode == 0, f"iOS Simulator compile of {src.name} failed:\n{res.stderr}"


@pytest.mark.skipif(sys.platform != "darwin", reason="runs native macOS Slice B2 + GAP-21 Callback execution test")
def test_macos_slice_b2_utf8_toml_io_watcher_and_callback_runtime(tmp_path: Path) -> None:
    """Runs native macOS binary covering UTF-8 TOML/IO, FileWatcher, ApplicationDirectories, and portable Callback."""
    work_dir = tmp_path / "utf8-dir"
    work_dir.mkdir()
    toml_file = work_dir / "café-日本語.toml"
    toml_file.write_text('title = "héllo"\ncount = 7\n', encoding="utf-8")

    program = f"""import Library.Core.Data.TOML;
import Library.Interop.Callback;
import Library.System.FileSystem;
import Library.System.FileSystem.ApplicationDirectories;
import Library.System.FileSystem.FileWatcher;
import Library.System.FileSystem.IO;

class Sub implements ICallbackContext {{
	public bool unregistered = false;
	public bool closed = false;
	public bool unregister() {{ self.unregistered = true; return true; }}
	public bool close() {{ self.closed = true; return true; }}
}}

int main() {{
	var doc = TOMLDocument.load("{toml_file}");
	if (doc.requireString("title") != "héllo" || doc.requireLong("count") != 7LL) {{ return 1; }}

	string ioPath = "{work_dir}/naïve-データ.txt";
	File writer = File(ioPath, "wb");
	if (!writer.ok() || !writer.write("utf8-ok")) {{ return 2; }}
	writer.close();
	File reader = File(ioPath, "rb");
	if (!reader.ok() || reader.read() != "utf8-ok") {{ return 3; }}
	reader.close();

	var dirs = ApplicationDirectories.resolveStandard();
	if (!dirs.ok() || !PathTools.isAbsolute(dirs.value().cacheRoot())) {{ return 4; }}

	if (!FileWatcher.supported()) {{ return 5; }}
	FileWatcher watcher = FileWatcher.open("{work_dir}", 50);
	bool seen = false;
	if (FileSystem.writeText("{work_dir}/watched.txt", "ping")) {{
		for (int i = 0; i < 40 && !seen; i++) {{
			for ev in watcher.poll(100) {{
				if (ev.path.endsWith("watched.txt")) {{ seen = true; }}
			}}
		}}
	}}
	watcher.close();
	if (!seen) {{ return 6; }}

	CallbackScope scope = CallbackScope();
	Sub sub = Sub();
	CallbackState state = scope.create(sub);
	state.finishActivation(true);
	if (scope.cancel() != CALLBACK_CANCELLATION_COMPLETE || !sub.unregistered || !sub.closed) {{ return 7; }}
	return 0;
}}
"""
    c_path, plan_path = _transpile_with_plan(program, tmp_path, "MacOSB2Callback", "macos-aarch64")
    executable = tmp_path / "MacOSB2Callback"
    NativePlanBuilder().build(
        plan_path=plan_path,
        generated_c=c_path,
        output=executable,
        cc="/usr/bin/clang",
        cxx="/usr/bin/clang++",
    )
    ran = subprocess.run([str(executable)], capture_output=True, text=True, timeout=30, check=False)
    assert ran.returncode == 0, (ran.returncode, ran.stdout, ran.stderr)


def test_slices_b1_b2_b3a_windows_c11_native_units_compile(tmp_path: Path) -> None:
    """Verifies strict C11 compilation of Slice B1/B2 native Windows C shims (Tray, FileWatcher, Display/EDR, IPC)."""
    zig = _zig_path()
    units = [
        (REPO / "src/stdlib/UI/Native/Tray/Windows/Win32Tray.c", []),
        (REPO / "src/stdlib/System/FileSystem/Windows/Win32FileWatcher.c", []),
        (REPO / "src/stdlib/Net/IPC/Windows/PeerCredentials.c", []),
        (
            REPO / "src/stdlib/UI/Native/Windows/Win32Shim.c",
            [REPO / "src/stdlib/UI/Native/Shim", REPO / "src/stdlib/UI/Native/Windows"],
        ),
        (
            REPO / "src/stdlib/UI/Native/Windows/Win32Controls.c",
            [REPO / "src/stdlib/UI/Native/Shim", REPO / "src/stdlib/UI/Native/Windows"],
        ),
    ]
    for src, includes in units:
        inc_flags: list[str] = []
        for inc in includes:
            inc_flags.extend(["-I", str(inc)])
        res = subprocess.run(
            [
                zig,
                "cc",
                "-target",
                "x86_64-windows-gnu",
                *STRICT_C11,
                *inc_flags,
                "-c",
                str(src),
                "-o",
                str(tmp_path / f"{src.stem}.o"),
            ],
            cwd=REPO,
            capture_output=True,
            text=True,
            timeout=TOOL_TIMEOUT,
            check=False,
        )
        assert res.returncode == 0, f"Slice B1/B2/B3a unit {src.name} failed strict C11:\n{res.stderr}"


WINDOWS_CASES: list[tuple[str, str, list[str]]] = [
    (
        "gap10_net_tls",
        """import Library.Core.Bytes;
import Library.Net.TLS.ClientStream;
import Library.Net.TLS.TLSStream;
class Dummy implements ITLSByteStream {
	public bool send(Bytes d, long long dl) { return false; }
	public int receive(Bytes into, int max, long long dl) { return -2; }
	public void close() {}
}
int main() {
	TLSClientStream? s = TLSClientStream.connect(Dummy(), "example.com", 1000LL);
	return s == null ? 0 : 1;
}
""",
        ["TrustStore.c"],
    ),
    (
        "gap12_net_sockets",
        """import Library.Net.Sockets;
int main() {
	PollSet ps = PollSet();
	return ps.length == (size_t)0 ? 0 : 1;
}
""",
        ["Win32Sockets.c"],
    ),
    (
        "gap17_system_platform",
        """import Library.System.Platform;
int main() {
	string host = Platform.hostname();
	return host.length >= 0 ? 0 : 1;
}
""",
        [],
    ),
    (
        "gap18_system_process",
        """import Library.System.Process;
import Library.System.Process.ChildProcess;
import Library.System.Process.PipeProcess;
int main() {
	string? found = ChildProcess.findExecutable("cmd");
	if (found == "__never__") {
		PipeProcess p = PipeProcess("cmd", ["/c", "echo", "hi"]);
		p.close();
		BackgroundProcess bg = BackgroundProcess.start("cmd", ["/c", "exit", "0"]);
		bg.kill();
	}
	return 0;
}
""",
        [],
    ),
    (
        "gap19_system_terminal_conpty",
        """import Library.System.Terminal.PTYProcess;
int main() {
	PTYProcess? p = PTYProcess.start("cmd.exe", ["cmd.exe", "/c", "echo", "hi"], []);
	return p == null ? 0 : 1;
}
""",
        ["ConPTY.c"],
    ),
    (
        "gap20_hardware_bluetooth_radio",
        """import Library.Hardware.Bluetooth.BluetoothAdapter;
int main() {
	return BluetoothAdapter.supported() ? 0 : 0;
}
""",
        ["Radio.c"],
    ),
    (
        "gap21_interop_callback_msvc_ready",
        """import Library.Interop.Callback;
class Sub implements ICallbackContext {
	public bool unregister() { return true; }
	public bool close() { return true; }
}
int main() {
	CallbackScope scope = CallbackScope();
	CallbackState state = scope.create(Sub());
	state.finishActivation(true);
	return scope.cancel() == CALLBACK_CANCELLATION_COMPLETE ? 0 : 1;
}
""",
        [],
    ),
    (
        "gap21_interop_com_msvc_ready",
        """import Library.Interop.COM.COMApartment;
int main() {
	return COMApartment.initialized() ? 1 : 0;
}
""",
        ["COMRuntime.c"],
    ),
    (
        "slice_b2_toml_io_watcher_windows",
        """import Library.Core.Data.TOML;
import Library.System.FileSystem.FileWatcher;
import Library.System.FileSystem.IO;
int main() {
	if (!FileWatcher.supported()) { return 1; }
	if (false) {
		var doc = TOMLDocument.load("café.toml");
		File f = File("naïve.txt", "rb");
		f.close();
		var w = FileWatcher.open(".", 50);
		w.close();
		return doc.has("x") ? 0 : 1;
	}
	return 0;
}
""",
        ["Win32FileWatcher.c"],
    ),
]


@pytest.mark.parametrize(
    ("case_name", "source_text", "expected_units"), WINDOWS_CASES, ids=[c[0] for c in WINDOWS_CASES]
)
def test_windows_x86_64_transpile_and_strict_c11_compile(
    case_name: str,
    source_text: str,
    expected_units: list[str],
    tmp_path: Path,
) -> None:
    """Every Windows platform gap transpiles cleanly and compiles under strict C11 with zig cc."""
    zig = _zig_path()
    c_path, plan_path = _transpile_with_plan(source_text, tmp_path, case_name, "windows-x86_64")
    plan = NativePlanReader().read(plan_path)
    source_names = [unit.path.name for unit in plan.units]
    for unit_name in expected_units:
        assert unit_name in source_names, f"{case_name}: expected {unit_name} in {source_names}"
    if case_name in {"gap17_system_platform", "gap18_system_process"}:
        from src.runtime.link_plan.native_plan import RuntimeObjects

        runtime_rows = RuntimeObjects.selected([c_path.read_text(encoding="utf-8")])
        assert [row.source for row in runtime_rows] == ["windows_os.c"], f"{case_name}: {runtime_rows}"
        assert "ole32" not in RuntimeObjects.library_flags(runtime_rows, "windows")

    # Verify zero ole32.dll leakage on non-COM/non-WIC/non-UI daemon/process/platform/tls/socket units.
    if case_name in {
        "gap10_net_tls",
        "gap12_net_sockets",
        "gap17_system_platform",
        "gap18_system_process",
        "gap19_system_terminal_conpty",
    }:
        assert "ole32" not in plan.libraries, f"{case_name} unexpectedly links ole32: {plan.libraries}"

    # Compile generated C (with Windows overlay force-include matching NativePlanBuilder) and every native C unit strictly.
    win_toolchain = TargetToolchain(ROWS["windows-x86_64"])
    _strict_c11_compile_units(
        zig,
        "x86_64-windows-gnu",
        c_path,
        plan_path,
        tmp_path / f"obj-{case_name}",
        compile_generated=True,
        generated_extra=tuple(win_toolchain.generated_arguments),
    )

    # GAP-21 MSVC check: Callback.h and COMRuntime.c must NOT pull in <pthread.h> under _WIN32.
    if case_name in {"gap21_interop_callback_msvc_ready", "gap21_interop_com_msvc_ready"}:
        target_file = (
            REPO / "src/stdlib/Interop/COM/COMRuntime.c"
            if case_name == "gap21_interop_com_msvc_ready"
            else REPO / "src/stdlib/Interop/Callback/Callback.h"
        )
        dep_check = subprocess.run(
            [zig, "cc", "-target", "x86_64-windows-gnu", "-std=c11", "-E", "-H", str(target_file)],
            cwd=REPO,
            capture_output=True,
            text=True,
            timeout=TOOL_TIMEOUT,
            check=False,
        )
        assert dep_check.returncode == 0, dep_check.stderr
        assert "pthread.h" not in dep_check.stderr, (
            f"{target_file.name} still includes pthread.h on _WIN32:\n{dep_check.stderr}"
        )


def test_linux_x86_64_transpile_and_strict_c11_compile(tmp_path: Path) -> None:
    """Linux providers resolve cleanly and every Linux native header/unit compiles as strict C11 with zig cc."""
    zig = _zig_path()

    # End-to-end transpile + strict C11 compile for portable POSIX/Linux Callback + COM.
    interop_prog = """import Library.Interop.Callback;
import Library.Interop.COM.COMApartment;
class Sub implements ICallbackContext {
	public bool unregister() { return true; }
	public bool close() { return true; }
}
int main() {
	CallbackScope scope = CallbackScope();
	CallbackState st = scope.create(Sub());
	st.finishActivation(true);
	return scope.cancel() == CALLBACK_CANCELLATION_COMPLETE && !COMApartment.initialized() ? 0 : 1;
}
"""
    c_path, plan_path = _transpile_with_plan(interop_prog, tmp_path, "linux_interop_callback_and_com", "linux-x86_64")
    _strict_c11_compile_units(
        zig,
        "x86_64-linux-gnu",
        c_path,
        plan_path,
        tmp_path / "obj-linux-interop",
        compile_generated=True,
    )

    # Strict C11 cross-compile of Linux PTY, TLS TrustFiles/PeerIdentity, and Wayland EDR headers/sources.
    linux_probe = tmp_path / "linux_headers_probe.c"
    linux_probe.write_text(
        "#define _GNU_SOURCE 1\n"
        '#include "src/stdlib/System/Terminal/Unix/PTY.h"\n'
        '#include "src/stdlib/Net/TLS/Linux/TrustFiles.h"\n'
        '#include "src/stdlib/Net/TLS/Linux/PeerIdentity.h"\n'
        '#include "src/stdlib/Interop/Callback/Callback.h"\n'
        "int probe(void) {\n"
        "    BtrcPTY p = ptyCreate();\n"
        "    if (p != NULL) { ptyRelease(p); }\n"
        "    BtrcCallbackThread t = btrcCallbackCurrentThread();\n"
        "    return btrcCallbackThreadsEqual(t, t);\n"
        "}\n",
        encoding="utf-8",
    )
    res = subprocess.run(
        [
            zig,
            "cc",
            "-target",
            "x86_64-linux-gnu",
            *STRICT_C11,
            f"-I{REPO}",
            "-c",
            str(linux_probe),
            "-o",
            str(tmp_path / "linux_headers_probe.o"),
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=TOOL_TIMEOUT,
        check=False,
    )
    assert res.returncode == 0, f"Linux strict C11 header probe failed:\n{res.stderr}"

    # Verify linux-x86_64 provider matrix selects Linux TLS and Unix PTY with zero foreign records.
    matrix = ProviderMatrix(tmp_path / "linux-matrix")
    row = matrix.row("linux-x86_64", ReferenceResolver(matrix))
    classified = MatrixClassifier(matrix.root).classify("linux-x86_64", row)
    assert not classified.foreign, classified.foreign
    tls_res = row["group:Net_TLS"]
    assert any(impl.endswith("Linux/ClientStreamProvider.btrc") for _, impl in tls_res.providers), tls_res.providers


def test_ios_simulator_tls_and_http_provider_wiring(tmp_path: Path) -> None:
    """GAP-10 & GAP-11: iOS Simulator selects Apple TLS (zero Security linkage) and Apple HTTP (proxy + Network.framework)."""
    tls_prog = """import Library.Core.Bytes;
import Library.Net.TLS.ClientStream;
import Library.Net.TLS.TLSStream;
class Dummy implements ITLSByteStream {
	public bool send(Bytes d, long long dl) { return false; }
	public int receive(Bytes into, int max, long long dl) { return -2; }
	public void close() {}
}
int main() {
	TLSClientStream? s = TLSClientStream.connect(Dummy(), "example.com", 1000LL);
	return s == null ? 0 : 1;
}
"""
    _, tls_plan_path = _transpile_with_plan(tls_prog, tmp_path, "ios_tls", "ios-aarch64-simulator")
    tls_plan = NativePlanReader().read(tls_plan_path)
    assert "Security" not in tls_plan.frameworks, tls_plan.frameworks

    http_prog = """import Library.Net.HTTP;
int main() {
	if (false) {
		var r = HTTPClient().get("https://example.com/", []);
		return r.status;
	}
	return 0;
}
"""
    http_c, http_plan_path = _transpile_with_plan(http_prog, tmp_path, "ios_http", "ios-aarch64-simulator")
    http_plan = NativePlanReader().read(http_plan_path)
    source_names = {unit.path.name for unit in http_plan.units}
    assert "URLSessionTransport.m" in source_names, source_names
    assert "NetworkTLSTransport.m" in source_names, source_names
    assert "ProxyBypass.c" not in source_names, source_names
    assert "CFNetwork" in http_plan.frameworks, http_plan.frameworks
    assert "Network" in http_plan.frameworks, http_plan.frameworks
    assert "btrcAppleSystemProxy" in http_c.read_text(encoding="utf-8")


def test_android_tls_process_pty_appdirs_and_image_wiring(tmp_path: Path) -> None:
    """GAP-10, GAP-14, GAP-18, GAP-19 & Slice B3a: Android headers compile strictly and providers wire cleanly."""
    zig = _zig_path()

    # Strict C11 check for Android/TrustStore.h and Unix/PTY.h under -D__ANDROID__.
    android_probe = tmp_path / "android_probe.c"
    android_probe.write_text(
        "#define _GNU_SOURCE 1\n"
        "#define __ANDROID__ 1\n"
        '#include "src/stdlib/Net/TLS/Android/TrustStore.h"\n'
        '#include "src/stdlib/System/Terminal/Unix/PTY.h"\n'
        "int probe(void) {\n"
        '    int st = btrcTlsAndroidStatStatus("/system/etc/security/cacerts");\n'
        "    BtrcPTY p = ptyCreate();\n"
        "    if (p != NULL) { ptyRelease(p); }\n"
        "    return st;\n"
        "}\n",
        encoding="utf-8",
    )
    res = subprocess.run(
        [
            zig,
            "cc",
            "-target",
            "x86_64-linux-gnu",
            *STRICT_C11,
            f"-I{REPO}",
            "-c",
            str(android_probe),
            "-o",
            str(tmp_path / "android_probe.o"),
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=TOOL_TIMEOUT,
        check=False,
    )
    assert res.returncode == 0, f"Android TrustStore/PTY strict C11 failed:\n{res.stderr}"

    # Verify ChildProcess.btrc selects /system/bin/sh on Android.
    child_proc_src = (REPO / "src/stdlib/System/Process/ChildProcess.btrc").read_text(encoding="utf-8")
    assert 'Platform.isAndroid() ? "/system/bin/sh" : "/bin/sh"' in child_proc_src

    # Verify android-aarch64 provider matrix selects Android TLS, PTY, AppDirectories, and ImageDecoder cleanly.
    matrix = ProviderMatrix(tmp_path / "android-matrix")
    row = matrix.row("android-aarch64", ReferenceResolver(matrix))
    classified = MatrixClassifier(matrix.root).classify("android-aarch64", row)
    assert not classified.foreign, classified.foreign

    tls_res = row["group:Net_TLS"]
    assert any(impl.endswith("Android/ClientStreamProvider.btrc") for _, impl in tls_res.providers), tls_res.providers

    term_res = row["group:System_Terminal"]
    assert any(b[2].endswith("Unix/PTY.h") for b in term_res.bindings), term_res.bindings

    fs_res = row["group:System_FileSystem"]
    assert any(d[2].endswith("Android/AppDirectories.c") for d in fs_res.declarations), fs_res.declarations

    img_res = row["group:Media_Image"]
    assert any(d[2].endswith("Android/AndroidImageDecoder.c") for d in img_res.declarations), img_res.declarations
