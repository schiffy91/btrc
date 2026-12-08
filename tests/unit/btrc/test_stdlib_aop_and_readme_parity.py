"""Dual-compiler parity proofs for stdlib AOP dogfooding, zero-overhead lowering, clean decorators, and README snippets."""

from __future__ import annotations

import http.server
import os
import re
import shutil
import socketserver
import struct
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.harness.toolchains import HOST_C_COMPILERS

REPOSITORY = Path(__file__).resolve().parents[3]
STDLIB_ROOT = REPOSITORY / "src" / "stdlib"

_LEGACY_ANNOTATION_RE = re.compile(
    r"@(must_close|noalloc|nothrow|ui\(blocking\)"
    r"|blocking\((blocking_io|gpu_wait|thread_wait|heavy_compute|process_spawn)\)|vertex_input)"
)
_NONLEADING_DECORATOR_RE = re.compile(r"\b(public|private|protected|static|class|struct|interface|enum)\s+@")


def _reference(
    source: Path,
    output: Path,
    cache: Path,
    extra_args: tuple[str, ...] = (),
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            str(source),
            "--no-cache",
            *extra_args,
            "-o",
            str(output),
        ],
        cwd=REPOSITORY,
        env={**os.environ, "BTRC_CACHE_DIR": str(cache)},
        capture_output=True,
        text=True,
        timeout=180,
    )


def _selfhost(
    compiler: Path,
    source: Path,
    output: Path,
    extra_args: tuple[str, ...] = (),
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(compiler), str(source), "--no-cache", *extra_args, "-o", str(output)],
        cwd=REPOSITORY,
        env={**os.environ, "BTRC_HOME": str(REPOSITORY / "src")},
        capture_output=True,
        text=True,
        timeout=180,
    )


def _compile_and_run_c11(c_path: Path, exe_path: Path, extra_flags: tuple[str, ...] = ()) -> str:
    compiler = HOST_C_COMPILERS[0]
    build = subprocess.run(
        [
            compiler,
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-O2",
            str(c_path),
            "-o",
            str(exe_path),
            "-lm",
            "-lpthread",
            *extra_flags,
        ],
        cwd=REPOSITORY,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert build.returncode == 0, f"C11 build failed:\n{build.stderr}"
    run = subprocess.run([str(exe_path)], capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, f"program exited {run.returncode}:\nstdout={run.stdout}\nstderr={run.stderr}"
    return run.stdout


def _assert_parity_compile_and_run(
    semantic_btrcc: Path,
    tmp_path: Path,
    source_text: str,
    *,
    expected_stdout: str | None = None,
) -> tuple[str, str]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    source = tmp_path / "Case.btrc"
    source.write_text(source_text, encoding="utf-8")
    ref_c = tmp_path / "Ref.c"
    self_c = tmp_path / "Self.c"
    ref = _reference(source, ref_c, tmp_path / "ref-cache")
    selfhost = _selfhost(semantic_btrcc, source, self_c)
    assert ref.returncode == 0, f"reference compiler failed:\n{ref.stderr}"
    assert selfhost.returncode == 0, f"self-hosted compiler failed:\n{selfhost.stderr}"
    ref_code = ref_c.read_text(encoding="utf-8")
    self_code = self_c.read_text(encoding="utf-8")
    assert ref_code == self_code, "reference and self-hosted C output diverged"
    ref_out = _compile_and_run_c11(ref_c, tmp_path / "ref_bin")
    self_out = _compile_and_run_c11(self_c, tmp_path / "self_bin")
    assert ref_out == self_out
    if expected_stdout is not None:
        assert ref_out == expected_stdout
    return ref_code, ref_out


def _assert_parity_error(
    semantic_btrcc: Path,
    tmp_path: Path,
    source_text: str,
    expected_diagnostic: str,
) -> None:
    tmp_path.mkdir(parents=True, exist_ok=True)
    source = tmp_path / "Bad.btrc"
    source.write_text(source_text, encoding="utf-8")
    ref = _reference(source, tmp_path / "Ref.c", tmp_path / "ref-cache")
    selfhost = _selfhost(semantic_btrcc, source, tmp_path / "Self.c")
    assert ref.returncode != 0, "reference compiler unexpectedly succeeded"
    assert selfhost.returncode != 0, "self-hosted compiler unexpectedly succeeded"
    assert expected_diagnostic in ref.stderr, f"reference stderr missing {expected_diagnostic!r}:\n{ref.stderr}"
    assert expected_diagnostic in selfhost.stderr, (
        f"self-hosted stderr missing {expected_diagnostic!r}:\n{selfhost.stderr}"
    )


# ---------------------------------------------------------------------------
# 1. Zero-overhead AOP proof & clean stdlib decorator audit
# ---------------------------------------------------------------------------


def test_stdlib_aop_zero_overhead_and_byte_identical_c_parity(semantic_btrcc: Path, tmp_path: Path) -> None:
    if not os.environ.get("BTRC_NATIVE_HEADER_READER"):
        pytest.skip("requires BTRC_NATIVE_HEADER_READER (run inside nix develop)")

    source = """
import Library.UI.Native;
import Library.UI.Native.UIWatchdog;
import Library.GPU.GPUCommandBatch;
import Library.GPU.GPUDevice;
import Library.System.Concurrency;

@Watchdog("zero.overhead.tick")
void timedTick() {}

@AllowUIBlocking
int modalStep() { return 7; }

class ProtectedCounter {
    private MutexLock _lock = MutexLock();
    private int _count = 0;

    public ProtectedCounter() {}

    @Synchronized(self._lock)
    public void add(int delta) { self._count += delta; }

    @Synchronized(self._lock)
    public int value() { return self._count; }
}

void touchGpuBatch(GPUDevice device) {
    var batch = GPUCommandBatch.begin(device);
    batch.close();
}

int main() {
    timedTick();
    int m = modalStep();
    var cap = GUI.touchCapability();
    ProtectedCounter counter = ProtectedCounter();
    counter.add(m);
    if (cap != null && counter.value() == 7) { return 0; }
    return 1;
}
"""
    src_path = tmp_path / "StdlibAopZeroOverhead.btrc"
    src_path.write_text(source, encoding="utf-8")
    ref_c = tmp_path / "Ref.c"
    self_c = tmp_path / "Self.c"
    ref = _reference(src_path, ref_c, tmp_path / "ref-cache")
    selfhost = _selfhost(semantic_btrcc, src_path, self_c)
    assert ref.returncode == 0, f"reference compiler failed:\n{ref.stderr}"
    assert selfhost.returncode == 0, f"self-hosted compiler failed:\n{selfhost.stderr}"
    ref_code = ref_c.read_text(encoding="utf-8")
    self_code = self_c.read_text(encoding="utf-8")
    assert ref_code == self_code, "AOP-refactored stdlib C output diverged between btrcpy and btrcc"

    aspect_names = (
        "RequireUIThread",
        "Watchdog",
        "AllowUIBlocking",
        "RequireMainThread",
        "RequireGPUViewOpen",
        "RequireActionQueueOpen",
        "RequireBatchRecording",
        "RequireOutsideRenderPass",
        "Synchronized",
        "SynchronizedNativeMutex",
    )
    for name in aspect_names:
        assert not re.search(rf"\btypedef struct {name}\b", ref_code), f"runtime struct emitted for @aspect {name}"
        assert not re.search(rf"\b{name}_vtable\b", ref_code), f"runtime vtable emitted for @aspect {name}"
        assert not re.search(rf"\b{name}_enter\(", ref_code), f"runtime enter() emitted for @aspect {name}"
        assert not re.search(rf"\b{name}_exit\(", ref_code), f"runtime exit() emitted for @aspect {name}"
        assert not re.search(rf"\b{name}_around\(", ref_code), f"runtime around() emitted for @aspect {name}"


def test_stdlib_watchdog_and_synchronized_runtime_parity(semantic_btrcc: Path, tmp_path: Path) -> None:
    if not os.environ.get("BTRC_NATIVE_HEADER_READER"):
        pytest.skip("requires BTRC_NATIVE_HEADER_READER (run inside nix develop)")

    source = """
import Library.Core.Time.Timer;
import Library.System.Concurrency;
import Library.UI.Native.UIWatchdog;

class GuardedWork {
    public GuardedWork() {}

    @Watchdog("work.fast")
    public int fastAdd(int a, int b) {
        if (UIWatchdog.dispatchDepth() != 1) { throw "missing watchdog depth"; }
        return a + b;
    }

    @Watchdog("work.fail")
    public void failLoudly() {
        throw "domain-error";
    }

    @Watchdog("work.slow")
    public void slowWork() {
        Timer.sleepMillis(5);
    }

    @AllowUIBlocking
    public int modalScope(bool fail) {
        if (UIWatchdog.allowBlockingDepth() != 1) { throw "missing blocking scope"; }
        if (fail) { throw "modal-fail"; }
        return 99;
    }
}

class SyncAccount {
    private MutexLock _lock = MutexLock();
    private int _balance = 0;

    public SyncAccount() {}

    @Synchronized(self._lock)
    public void deposit(int amount) {
        if (amount < 0) { throw "negative"; }
        self._balance += amount;
    }

    @Synchronized(self._lock)
    public int balance() {
        return self._balance;
    }
}

int main() {
    UIWatchdog.setBudgetMillis(1.0, false);
    UIWatchdog.resetMetrics();

    GuardedWork w = GuardedWork();
    int sum = w.fastAdd(19, 23);
    int depthAfterFast = UIWatchdog.dispatchDepth();

    string caughtErr = "";
    try { w.failLoudly(); } catch (string err) { caughtErr = err; }
    int depthAfterThrow = UIWatchdog.dispatchDepth();

    w.slowWork();
    int stalls = UIWatchdog.stallCount();
    string stallLabel = UIWatchdog.lastStallLabel();
    UIWatchdog.setBudgetMillis(0.0, false);

    int modalVal = w.modalScope(false);
    string modalErr = "";
    try { w.modalScope(true); } catch (string err) { modalErr = err; }
    int blockingDepth = UIWatchdog.allowBlockingDepth();

    SyncAccount account = SyncAccount();
    string negErr = "";
    try { account.deposit(-5); } catch (string err) { negErr = err; }
    // Mutex must be unlocked after exception unwind so subsequent threads succeed.
    Thread<int> t1 = spawn(() => {
        for (int i = 0; i < 200; i++) { account.deposit(1); }
        return 0;
    });
    Thread<int> t2 = spawn(() => {
        for (int i = 0; i < 200; i++) { account.deposit(1); }
        return 0;
    });
    t1.join();
    t2.join();

    print(f"sum={sum},d1={depthAfterFast},err={caughtErr},d2={depthAfterThrow},stalls={stalls},label={stallLabel},modal={modalVal},merr={modalErr},bd={blockingDepth},nerr={negErr},bal={account.balance()}");
    return 0;
}
"""
    c_code, _ = _assert_parity_compile_and_run(
        semantic_btrcc,
        tmp_path,
        source,
        expected_stdout=(
            "sum=42,d1=0,err=domain-error,d2=0,stalls=1,label=work.slow,"
            "modal=99,merr=modal-fail,bd=0,nerr=negative,bal=400\n"
        ),
    )
    for aspect in ("Watchdog", "AllowUIBlocking", "Synchronized", "SynchronizedNativeMutex"):
        assert not re.search(rf"\btypedef struct {aspect}\b", c_code)
        assert not re.search(rf"\b{aspect}_enter\(", c_code)
        assert not re.search(rf"\b{aspect}_around\(", c_code)


def test_stdlib_has_zero_legacy_annotations_or_nonleading_decorators() -> None:
    legacy_hits: list[str] = []
    nonleading_hits: list[str] = []
    for path in sorted(STDLIB_ROOT.rglob("*.btrc")):
        rel = path.relative_to(REPOSITORY).as_posix()
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            code = line.split("//", 1)[0]
            if _LEGACY_ANNOTATION_RE.search(code):
                legacy_hits.append(f"{rel}:{lineno}: {line.strip()}")
            if _NONLEADING_DECORATOR_RE.search(code):
                nonleading_hits.append(f"{rel}:{lineno}: {line.strip()}")
    assert not legacy_hits, "Legacy annotation names remain in stdlib:\n" + "\n".join(legacy_hits)
    assert not nonleading_hits, "Non-leading decorator placements remain in stdlib:\n" + "\n".join(nonleading_hits)


# ---------------------------------------------------------------------------
# 2. README.md non-declarative snippets (dual-compiler parity)
# ---------------------------------------------------------------------------


def test_readme_gpu_brighten_and_gradient_shaders_parity(semantic_btrcc: Path, tmp_path: Path) -> None:
    if not os.environ.get("BTRC_NATIVE_HEADER_READER"):
        pytest.skip("requires BTRC_NATIVE_HEADER_READER (run inside nix develop)")

    source = """
import Library.GPU.GPUCommandBatch;
import Library.GPU.GPUTexture;

// Exact README.md compute shader snippet
@gpu(compute)
void brighten(PixelCoordinate xy, float gain, ReadTexture2D src, WriteTexture2D dst) {
    dst.put(xy, src.get(xy) * gain);
}

// Exact README.md graphics pixel shader snippet
@gpu(pixel)
Float4 gradient(Float2 uv) { return Float4(uv.x, uv.y, 0.8f, 1.0f); }

void recordBrighten(GPUCommandBatch batch, int width, int height, GPUTexture2D inputTex, GPUTexture2D outputTex) {
    batch.dispatch2D(brighten, width, height, 1.5f, inputTex, outputTex);
}

void referenceShaders(GPUComputeShader compute, GPUPixelShader pixel) {}

int main() {
    referenceShaders(brighten, gradient);
    return 0;
}
"""
    src_path = tmp_path / "ReadmeGpu.btrc"
    src_path.write_text(source, encoding="utf-8")
    ref_c = tmp_path / "RefGpu.c"
    self_c = tmp_path / "SelfGpu.c"
    extra = ("--gpu-target", "msl,spirv,wgsl")
    ref = _reference(src_path, ref_c, tmp_path / "ref-cache", extra_args=extra)
    selfhost = _selfhost(semantic_btrcc, src_path, self_c, extra_args=extra)
    assert ref.returncode == 0, f"reference GPU compile failed:\n{ref.stderr}"
    assert selfhost.returncode == 0, f"self-hosted GPU compile failed:\n{selfhost.stderr}"
    ref_code = ref_c.read_text(encoding="utf-8")
    self_code = self_c.read_text(encoding="utf-8")
    assert ref_code == self_code, "README GPU C output with MSL/SPIR-V/WGSL payloads diverged"

    # Strict C11 compile check of generated GPU host + batch.dispatch2D code.
    obj = tmp_path / "readme_gpu.o"
    cc = subprocess.run(
        [
            HOST_C_COMPILERS[0],
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            f"-I{REPOSITORY / 'src/runtime/gpu'}",
            "-c",
            str(ref_c),
            "-o",
            str(obj),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert cc.returncode == 0, f"README GPU C11 compile failed:\n{cc.stderr}"

    wgsl_matches = list(re.finditer(r"static const (?:unsigned )?char (\w+__wgsl)\[\] = \{([^}]+)\};", ref_code))
    assert len(wgsl_matches) == 2
    naga = shutil.which("naga")
    for match in wgsl_matches:
        raw_bytes = bytes(int(x.strip()) for x in match.group(2).split(",") if x.strip() and int(x.strip()) != 0)
        wgsl = raw_bytes.decode("utf-8")
        if "brighten" in match.group(1):
            assert "texture_storage_2d<rgba8unorm, write>" in wgsl
        if "gradient" in match.group(1):
            assert "BtrcPixelUvInput" in wgsl
        if naga is not None:
            wf = tmp_path / f"{match.group(1)}.wgsl"
            wf.write_text(wgsl, encoding="utf-8")
            nr = subprocess.run([naga, str(wf)], capture_output=True, text=True, timeout=30)
            assert nr.returncode == 0, f"naga rejected {match.group(1)}:\n{nr.stderr}\n{wgsl}"

    spv_matches = list(re.finditer(r"static const uint32_t (\w+__spirv)\[\] = \{([^}]+)\};", ref_code))
    assert len(spv_matches) == 2
    spirv_val = shutil.which("spirv-val")
    if spirv_val is not None:
        for match in spv_matches:
            words = [int(x.strip().rstrip("uU"), 0) for x in match.group(2).split(",") if x.strip()]
            sf = tmp_path / f"{match.group(1)}.spv"
            sf.write_bytes(struct.pack(f"<{len(words)}I", *words))
            vr = subprocess.run([spirv_val, str(sf)], capture_output=True, text=True, timeout=30)
            assert vr.returncode == 0, f"spirv-val rejected {match.group(1)}:\n{vr.stderr}"


def test_readme_http_get_async_live_execution_parity(semantic_btrcc: Path, tmp_path: Path) -> None:
    if not os.environ.get("BTRC_NATIVE_HEADER_READER"):
        pytest.skip("requires BTRC_NATIVE_HEADER_READER (run inside nix develop)")

    class _HealthHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/health":
                payload = b"healthy"
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return
            self.send_response(404)
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            return

    server = socketserver.TCPServer(("127.0.0.1", 0), _HealthHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        source = f"""
import Library.Net.HTTP;

int main() {{
    var job = HTTP.getAsync("http://127.0.0.1:{port}/health", (res) => {{ print(res.ok() ? "OK" : "Failed"); }});
    job.join();
    return 0;
}}
"""
        src_path = tmp_path / "ReadmeHttpHealth.btrc"
        src_path.write_text(source, encoding="utf-8")
        ref_c = tmp_path / "RefHttp.c"
        ref_plan = tmp_path / "RefHttp.plan.json"
        self_c = tmp_path / "SelfHttp.c"
        self_plan = tmp_path / "SelfHttp.plan.json"
        ref = _reference(
            src_path,
            ref_c,
            tmp_path / "ref-cache",
            extra_args=("--emit-link-plan", str(ref_plan)),
        )
        selfhost = _selfhost(
            semantic_btrcc,
            src_path,
            self_c,
            extra_args=("--emit-link-plan", str(self_plan)),
        )
        assert ref.returncode == 0, f"reference HTTP.getAsync failed:\n{ref.stderr}"
        assert selfhost.returncode == 0, f"self-hosted HTTP.getAsync failed:\n{selfhost.stderr}"
        assert ref_c.read_text(encoding="utf-8") == self_c.read_text(encoding="utf-8")

        ref_bin = tmp_path / "ref_health_bin"
        self_bin = tmp_path / "self_health_bin"
        for plan_path, c_path, bin_path in (
            (ref_plan, ref_c, ref_bin),
            (self_plan, self_c, self_bin),
        ):
            NativePlanBuilder().build(
                plan_path=plan_path,
                generated_c=c_path,
                output=bin_path,
                cc=HOST_C_COMPILERS[0],
                optimization=0,
                jobs=1,
                compile_flags=(
                    "-std=c11",
                    "-pedantic-errors",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                ),
            )
            run = subprocess.run([str(bin_path)], capture_output=True, text=True, timeout=30)
            assert run.returncode == 0, run.stderr
            assert run.stdout == "OK\n"
    finally:
        server.shutdown()
        server.server_close()


def test_readme_ui_blocking_compile_error_parity(semantic_btrcc: Path, tmp_path: Path) -> None:
    source = """
import Library.System.FileSystem;

@ui
void onClick() { FileSystem.readText("app.toml"); }

int main() {
    onClick();
    return 0;
}
"""
    _assert_parity_error(
        semantic_btrcc,
        tmp_path,
        source,
        "@ui callable 'onClick' reaches forbidden blocking_io operation 'FileSystem.readText()'",
    )


def test_readme_log_aspect_billing_service_parity(semantic_btrcc: Path, tmp_path: Path) -> None:
    source = """
@aspect
class Log {
    public void enter(CallSite call) { print(f"-> {call.qualifiedName}"); }
    public void exit(CallSite call)  { print(f"<- {call.qualifiedName}"); }
}

@Log
class BillingService {
    public BillingService() {}
    public void charge(int cents) { print(f"charged {cents}"); }
}

int main() {
    BillingService billing = BillingService();
    billing.charge(2500);
    return 0;
}
"""
    c_code, _ = _assert_parity_compile_and_run(
        semantic_btrcc,
        tmp_path,
        source,
        expected_stdout="-> BillingService.charge\ncharged 2500\n<- BillingService.charge\n",
    )
    assert "typedef struct Log " not in c_code
    assert "Log_enter(" not in c_code
    assert "Log_exit(" not in c_code


def test_readme_custom_audio_safe_effect_parity(semantic_btrcc: Path, tmp_path: Path) -> None:
    forbids_blocking_io = """
import Library.System.FileSystem;

annotation @network;

@effect(forbids=[@blocking, @network])
annotation @audioSafe;

@audioSafe
void processAudio() {
    FileSystem.readText("patch.json");
}

int main() {
    processAudio();
    return 0;
}
"""
    _assert_parity_error(
        semantic_btrcc,
        tmp_path / "blocking_io",
        forbids_blocking_io,
        "@audioSafe callable 'processAudio' reaches forbidden @blocking operation 'FileSystem.readText()'",
    )

    forbids_network = """
annotation @network;

@effect(forbids=[@blocking, @network])
annotation @audioSafe;

@network
void fetchPreset() {}

@audioSafe
void processAudio() {
    fetchPreset();
}

int main() {
    processAudio();
    return 0;
}
"""
    _assert_parity_error(
        semantic_btrcc,
        tmp_path / "network",
        forbids_network,
        "@audioSafe callable 'processAudio' reaches forbidden @network callable 'fetchPreset'",
    )
