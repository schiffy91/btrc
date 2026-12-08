"""Dual-compiler parity proofs for leading decorators, camelCase built-ins, AOP, @effect, @state, lambdas, GPU ergonomics, and HTTP.getAsync."""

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

from src.devex.formatter import BtrcFormatter
from src.runtime.link_plan.native_plan import NativePlanBuilder
from tests.harness.toolchains import HOST_C_COMPILERS

REPOSITORY = Path(__file__).resolve().parents[3]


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
        timeout=120,
    )


def _selfhost(
    compiler: Path,
    source: Path,
    output: Path,
    extra_args: tuple[str, ...] = (),
) -> subprocess.CompletedProcess[str]:
    compiled = subprocess.run(
        [str(compiler), str(source), "--no-cache", *extra_args, "-o", str(output)],
        cwd=REPOSITORY,
        capture_output=True,
        text=True,
        timeout=120,
    )
    return compiled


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
    check_byte_identical: bool = True,
) -> tuple[str, str]:
    source = tmp_path / "Case.btrc"
    source.write_text(source_text)
    ref_c = tmp_path / "Ref.c"
    self_c = tmp_path / "Self.c"
    ref = _reference(source, ref_c, tmp_path / "ref-cache")
    selfhost = _selfhost(semantic_btrcc, source, self_c)
    assert ref.returncode == 0, f"reference compiler failed:\n{ref.stderr}"
    assert selfhost.returncode == 0, f"self-hosted compiler failed:\n{selfhost.stderr}"
    ref_code = ref_c.read_text()
    self_code = self_c.read_text()
    if check_byte_identical:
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
    source.write_text(source_text)
    ref = _reference(source, tmp_path / "Ref.c", tmp_path / "ref-cache")
    selfhost = _selfhost(semantic_btrcc, source, tmp_path / "Self.c")
    assert ref.returncode != 0, "reference compiler unexpectedly succeeded"
    assert selfhost.returncode != 0, "self-hosted compiler unexpectedly succeeded"
    assert expected_diagnostic in ref.stderr, f"reference stderr missing {expected_diagnostic!r}:\n{ref.stderr}"
    assert expected_diagnostic in selfhost.stderr, (
        f"self-hosted stderr missing {expected_diagnostic!r}:\n{selfhost.stderr}"
    )


# ---------------------------------------------------------------------------
# Deliverable 1: Leading @decorators + camelCase built-ins + formatter
# ---------------------------------------------------------------------------


def test_leading_decorators_and_camelcase_builtins_parity(semantic_btrcc: Path, tmp_path: Path) -> None:
    source = """
@resource
class Handle {
    private int fd;
    public Handle(int fd) { self.fd = fd; }
    public int value() { return self.fd; }
    public void close() { self.fd = -1; }
}

@resource(submit, close)
class Batch {
    private int count;
    public Batch() { self.count = 0; }
    public void add(int n) { self.count += n; }
    public int submit() { return self.count; }
    public void close() {}
}

class Service {
    @noThrow
    @alloc(none)
    public int pureAdd(int a, int b) {
        return a + b;
    }

    @alloc(arena)
    public int arenaWork(int x) {
        return x * 2;
    }

    @ui(allowBlocking)
    @blocking(threadWait)
    public int showModalDialog() {
        return 42;
    }

    @blocking(io)
    public void syncDisk() {}

    @blocking(gpuWait)
    public void waitGpu() {}

    @blocking(compute)
    public void heavyHash() {}

    @blocking(spawn)
    public void launchChild() {}
}

int main() {
    Handle h = Handle(7);
    int hv = h.value();
    h.close();
    Batch b = Batch();
    b.add(10);
    int bv = b.submit();
    Service s = Service();
    print(f"{hv},{bv},{s.pureAdd(3, 4)},{s.arenaWork(5)},{s.showModalDialog()}");
    return 0;
}
"""
    _assert_parity_compile_and_run(semantic_btrcc, tmp_path, source, expected_stdout="7,10,7,10,42\n")


@pytest.mark.parametrize(
    ("source_text", "expected_diagnostic"),
    (
        (
            "import Library.System.FileSystem;\n"
            '@ui\nvoid onClick() { string s = FileSystem.readText("app.toml"); if (s.length > 0) {} }\n'
            "int main() { onClick(); return 0; }\n",
            "@ui callable 'onClick' reaches forbidden blocking_io operation 'FileSystem.readText()'",
        ),
        (
            "@ui(allowBlocking)\n@blocking(threadWait)\nvoid showModal() {}\n"
            "@ui\nvoid onClick() { showModal(); }\n"
            "int main() { onClick(); return 0; }\n",
            "@ui callable 'onClick' reaches forbidden thread_wait operation 'showModal()' via onClick -> showModal",
        ),
        (
            "@resource\nclass Res { public Res() {} public void close() {} }\n"
            "void leak() { Res r = Res(); }\n"
            "int main() { leak(); return 0; }\n",
            "may leak on exit",
        ),
        (
            '@noThrow\nvoid bad() { throw "boom"; }\nint main() { bad(); return 0; }\n',
            "nothrow",
        ),
        (
            "@alloc(none)\nvoid bad() { Vector<int> v = [1, 2, 3]; if (v.length > 0) {} }\n"
            "int main() { bad(); return 0; }\n",
            "noalloc",
        ),
        (
            "@ui\n@blocking(io)\nvoid invalid() {}\nint main() { return 0; }\n",
            "@ui cannot be combined with @blocking",
        ),
    ),
)
def test_camelcase_builtin_diagnostics_parity(
    semantic_btrcc: Path,
    tmp_path: Path,
    source_text: str,
    expected_diagnostic: str,
) -> None:
    _assert_parity_error(semantic_btrcc, tmp_path, source_text, expected_diagnostic)


def test_formatter_stacks_leading_decorators_idempotently() -> None:
    formatter = BtrcFormatter()
    raw = """@aspect class Log {
public void enter(CallSite call) { print(call.qualifiedName); }
}

@Log
@resource
class Service {
@ui @noThrow public void render() {}
}

@effect(forbids=[@blocking, @network])
annotation @audioSafe;
"""
    formatted = formatter.format(raw)
    assert "@aspect\nclass Log {" in formatted
    assert "@Log\n@resource\nclass Service {" in formatted
    assert "@ui\n\t@noThrow\n\tpublic void render() {}" in formatted
    assert "@effect(forbids = [@blocking, @network])\nannotation @audioSafe;" in formatted
    assert formatter.format(formatted) == formatted


# ---------------------------------------------------------------------------
# Deliverable 2: Zero-overhead compile-time AOP (@aspect, CallSite, @skip, @effect)
# ---------------------------------------------------------------------------


def test_aspect_readme_exact_and_zero_overhead_parity(semantic_btrcc: Path, tmp_path: Path) -> None:
    source = """
@aspect
class Log {
    public void enter(CallSite call) { print(f"-> {call.qualifiedName}"); }
    public void exit(CallSite call)  { print(f"<- {call.qualifiedName}"); }
}

@Log
class BillingService {
    public void charge(int cents) { print(f"charging {cents}"); }
}

int main() {
    BillingService svc = BillingService();
    svc.charge(500);
    return 0;
}
"""
    c_code, _ = _assert_parity_compile_and_run(
        semantic_btrcc,
        tmp_path,
        source,
        expected_stdout="-> BillingService.charge\ncharging 500\n<- BillingService.charge\n",
    )
    # Zero-overhead proof: @aspect class emits no runtime C struct or advice methods.
    assert "Log_enter(" not in c_code
    assert "Log_exit(" not in c_code
    assert "typedef struct Log " not in c_code


def test_aspect_around_onthrow_skip_and_parameterized_parity(semantic_btrcc: Path, tmp_path: Path) -> None:
    source = """
@aspect
class Outer {
    public void enter(CallSite call) { print(f"outer:enter:{call.className}:{call.methodName}"); }
    public void exit(CallSite call) { print(f"outer:exit:{call.qualifiedName}"); }
}

@aspect
class Wrap {
    private string tag;
    public Wrap(string tag) { self.tag = tag; }
    public void around(CallSite call) {
        print(f"wrap[{self.tag}]:before");
        call.proceed();
        print(f"wrap[{self.tag}]:after");
    }
    public void onThrow(CallSite call, string err) {
        print(f"wrap[{self.tag}]:err:{call.qualifiedName}:{err}");
    }
}

@Outer
class Calc {
    @Wrap("math")
    public int add(int a, int b) {
        print(f"body:{a}+{b}");
        return a + b;
    }

    @skip(Outer)
    public int quiet(int x) {
        return x * 2;
    }

    @Wrap("fail")
    public void boom() {
        throw "bad-input";
    }
}

int main() {
    Calc c = Calc();
    int r = c.add(2, 3);
    print(f"r={r}");
    print(f"q={c.quiet(4)}");
    try {
        c.boom();
    } catch (string e) {
        print(f"caught:{e}");
    }
    return 0;
}
"""
    expected = (
        "outer:enter:Calc:add\n"
        "wrap[math]:before\n"
        "body:2+3\n"
        "wrap[math]:after\n"
        "outer:exit:Calc.add\n"
        "r=5\n"
        "q=8\n"
        "outer:enter:Calc:boom\n"
        "wrap[fail]:before\n"
        "wrap[fail]:err:Calc.boom:bad-input\n"
        "outer:exit:Calc.boom\n"
        "caught:bad-input\n"
    )
    _assert_parity_compile_and_run(semantic_btrcc, tmp_path, source, expected_stdout=expected)


def test_aspect_realtime_safety_and_errors_parity(semantic_btrcc: Path, tmp_path: Path) -> None:
    clean_rt = """
@aspect
class CountCalls {
    public void enter(CallSite call) { int k = 1; if (k == 0) {} }
    public void exit(CallSite call) { int k = 2; if (k == 0) {} }
}

@CountCalls
@realtime
int dsp(int x) {
    return x + 1;
}

int main() {
    print(f"{dsp(41)}");
    return 0;
}
"""
    _assert_parity_compile_and_run(semantic_btrcc, tmp_path, clean_rt, expected_stdout="42\n")

    bad_rt = """
@aspect
class AllocAdvice {
    public void enter(CallSite call) { Vector<int> v = [1, 2]; if (v.length > 0) {} }
}

@AllocAdvice
@realtime
int dsp(int x) {
    return x + 1;
}

int main() { return dsp(1); }
"""
    _assert_parity_error(semantic_btrcc, tmp_path, bad_rt, "@realtime callable 'dsp' reaches forbidden")


@pytest.mark.parametrize(
    ("source_text", "expected_diagnostic"),
    (
        (
            "@aspect\nclass A { public void enter(CallSite call) {} }\nint main() { A a = A(); return 0; }\n",
            "@aspect class 'A' cannot be instantiated",
        ),
        (
            "@aspect\nclass A { public void enter(CallSite call) { call.proceed(); } }\n"
            "@A\nvoid f() {}\nint main() { f(); return 0; }\n",
            "CallSite.proceed() is only valid inside an @aspect 'around' hook",
        ),
        (
            "@NoSuchAspect\nvoid f() {}\nint main() { f(); return 0; }\n",
            "Unknown annotation '@NoSuchAspect'",
        ),
    ),
)
def test_aspect_diagnostics_parity(
    semantic_btrcc: Path,
    tmp_path: Path,
    source_text: str,
    expected_diagnostic: str,
) -> None:
    _assert_parity_error(semantic_btrcc, tmp_path, source_text, expected_diagnostic)


def test_custom_effect_annotations_parity(semantic_btrcc: Path, tmp_path: Path) -> None:
    valid_src = """
annotation @network;

@effect(forbids=[@blocking, @network])
annotation @audioSafe;

@effect(requiresCaller=[@ui])
annotation @uiOnly;

@audioSafe
int mixSample(int a, int b) {
    return (a + b) / 2;
}

@uiOnly
void paintLabel() {}

@ui
void onFrame() {
    paintLabel();
}

int main() {
    onFrame();
    print(f"{mixSample(10, 20)}");
    return 0;
}
"""
    _assert_parity_compile_and_run(semantic_btrcc, tmp_path, valid_src, expected_stdout="15\n")

    forbids_network = """
annotation @network;
@effect(forbids=[@blocking, @network])
annotation @audioSafe;

@network
void sendPacket() {}

void helper() { sendPacket(); }

@audioSafe
void audioCallback() { helper(); }

int main() { audioCallback(); return 0; }
"""
    _assert_parity_error(
        semantic_btrcc,
        tmp_path,
        forbids_network,
        "@audioSafe callable 'audioCallback' reaches forbidden @network callable 'sendPacket'",
    )

    forbids_blocking = """
@effect(forbids=[@blocking])
annotation @audioSafe;

@blocking(io)
void diskRead() {}

@audioSafe
void audioCallback() { diskRead(); }

int main() { audioCallback(); return 0; }
"""
    _assert_parity_error(
        semantic_btrcc,
        tmp_path,
        forbids_blocking,
        "@audioSafe callable 'audioCallback' reaches forbidden @blocking operation 'diskRead()'",
    )

    requires_caller = """
@effect(requiresCaller=[@ui])
annotation @uiOnly;

@uiOnly
void touchWidget() {}

void backgroundWorker() { touchWidget(); }

int main() { backgroundWorker(); return 0; }
"""
    _assert_parity_error(
        semantic_btrcc,
        tmp_path,
        requires_caller,
        "Callable 'backgroundWorker' cannot call @uiOnly callable 'touchWidget' without @ui",
    )


def test_compiler_dogfoods_aspect_in_selfhost_sources() -> None:
    timing = (REPOSITORY / "src/compiler/btrc/frontend/Timing.btrc").read_text()
    analyzer = (REPOSITORY / "src/compiler/btrc/analyzer/Analyzer.btrc").read_text()
    assert "@aspect\nclass TimedPhase" in timing
    assert "@TimedPhase(" in analyzer


# ---------------------------------------------------------------------------
# Deliverable 3: @state reactive lowering + untyped arrow lambdas + SAM
# ---------------------------------------------------------------------------


def test_reactive_state_and_untyped_arrow_lambdas_parity(semantic_btrcc: Path, tmp_path: Path) -> None:
    source = """
interface IStringFn {
    string call();
}

interface IDoubleSink {
    void accept(double value);
}

class CounterObserver implements IReactiveObserver {
    public int hits;
    public CounterObserver() { self.hits = 0; }
    public void onStateChanged() { self.hits++; }
}

class Slider {
    public StateCell<double> binding;
    public IDoubleSink onChange;
    public Slider(StateCell<double> binding, IDoubleSink onChange) {
        self.binding = binding;
        self.onChange = onChange;
    }
    public void drag(double v) {
        self.onChange.accept(v);
    }
}

class Panel {
    @state
    public int count = 1;
    public void bump() {
        self.count += 2;
        self.count++;
    }
}

@state
int globalTicks = 10;

int applyFn(int x, CFunction<int, int> fn) {
    return fn(x);
}

string renderText(IStringFn supplier) {
    return supplier.call();
}

int main() {
    @state double volume = 0.8;
    CounterObserver obs = CounterObserver();
    ReactiveScope.push(obs);
    string before = renderText(() => f"Volume: {(int)(volume * 100)}%");
    ReactiveScope.pop();

    Slider slider = Slider(binding=volume, onChange=(v) => { volume = v; });
    slider.drag(0.5);
    string after = renderText(() => f"Volume: {(int)(volume * 100)}%");

    Panel p = Panel();
    p.bump();
    globalTicks += 5;

    int tripled = applyFn(7, (x) => x * 3);
    print(f"{before}|{after}|hits={obs.hits}|panel={p.count}|ticks={globalTicks}|tripled={tripled}");
    return 0;
}
"""
    _assert_parity_compile_and_run(
        semantic_btrcc,
        tmp_path,
        source,
        expected_stdout="Volume: 80%|Volume: 50%|hits=1|panel=4|ticks=15|tripled=21\n",
    )


def test_uninferred_standalone_untyped_lambda_errors_parity(semantic_btrcc: Path, tmp_path: Path) -> None:
    source = """
int main() {
    var f = (x) => x + 1;
    return 0;
}
"""
    _assert_parity_error(
        semantic_btrcc,
        tmp_path,
        source,
        "Cannot infer type for lambda parameter 'x'",
    )


# ---------------------------------------------------------------------------
# Deliverable 4: GPU texture get/put + WriteTexture2D default + @gpu(pixel) uv
# ---------------------------------------------------------------------------


def test_gpu_texture_and_pixel_uv_ergonomics_parity(semantic_btrcc: Path, tmp_path: Path) -> None:
    source = """
@gpu(compute)
void invert(PixelCoordinate xy, ReadTexture2D src, WriteTexture2D dst) {
    Float4 c = src.get(xy);
    dst.put(xy, Float4(1.0f - c.x, 1.0f - c.y, 1.0f - c.z, c.w));
}

@gpu(compute)
void copySampled(PixelCoordinate xy, SampledTexture2D src, WriteTexture2D dst) {
    Float4 c = src.get(xy);
    dst.put(xy, c);
}

@gpu(pixel)
Float4 gradient(Float2 uv) {
    return Float4(uv.x, uv.y, 0.8f, 1.0f);
}

void useShaders(GPUComputeShader a, GPUComputeShader b, GPUPixelShader c) {}

int main() {
    useShaders(invert, copySampled, gradient);
    return 0;
}
"""
    src_path = tmp_path / "GpuErgo.btrc"
    src_path.write_text(source)
    ref_c = tmp_path / "RefGpu.c"
    self_c = tmp_path / "SelfGpu.c"
    extra = ("--gpu-target", "msl,spirv,wgsl")
    ref = _reference(src_path, ref_c, tmp_path / "ref-cache", extra_args=extra)
    selfhost = _selfhost(semantic_btrcc, src_path, self_c, extra_args=extra)
    assert ref.returncode == 0, f"reference GPU compile failed:\n{ref.stderr}"
    assert selfhost.returncode == 0, f"self-hosted GPU compile failed:\n{selfhost.stderr}"
    ref_code = ref_c.read_text()
    self_code = self_c.read_text()
    assert ref_code == self_code, "GPU C output with MSL/SPIR-V/WGSL payloads diverged"

    # Strict C11 compile check of generated GPU host code.
    obj = tmp_path / "gpu.o"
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
    assert cc.returncode == 0, f"GPU C11 compile failed:\n{cc.stderr}"

    # Verify WGSL shaders (default Rgba8Unorm format + BtrcPixelUvInput) and validate with naga if present.
    wgsl_matches = list(re.finditer(r"static const (?:unsigned )?char (\w+__wgsl)\[\] = \{([^}]+)\};", ref_code))
    assert len(wgsl_matches) == 3
    naga = shutil.which("naga")
    for m in wgsl_matches:
        raw_bytes = bytes(int(x.strip()) for x in m.group(2).split(",") if x.strip() and int(x.strip()) != 0)
        wgsl = raw_bytes.decode("utf-8")
        if "invert" in m.group(1) or "copySampled" in m.group(1):
            assert "texture_storage_2d<rgba8unorm, write>" in wgsl
        if "gradient" in m.group(1):
            assert "BtrcPixelUvInput" in wgsl
        if naga is not None:
            wf = tmp_path / f"{m.group(1)}.wgsl"
            wf.write_text(wgsl)
            nr = subprocess.run([naga, str(wf)], capture_output=True, text=True, timeout=30)
            assert nr.returncode == 0, f"naga rejected {m.group(1)}:\n{nr.stderr}\n{wgsl}"

    # Validate SPIR-V payloads with spirv-val if present.
    spv_matches = list(re.finditer(r"static const uint32_t (\w+__spirv)\[\] = \{([^}]+)\};", ref_code))
    assert len(spv_matches) == 3
    spirv_val = shutil.which("spirv-val")
    if spirv_val is not None:
        for m in spv_matches:
            words = [int(x.strip().rstrip("uU"), 0) for x in m.group(2).split(",") if x.strip()]
            sf = tmp_path / f"{m.group(1)}.spv"
            sf.write_bytes(struct.pack(f"<{len(words)}I", *words))
            vr = subprocess.run([spirv_val, str(sf)], capture_output=True, text=True, timeout=30)
            assert vr.returncode == 0, f"spirv-val rejected {m.group(1)}:\n{vr.stderr}"


def test_gpu_ergonomics_error_diagnostics_parity(semantic_btrcc: Path, tmp_path: Path) -> None:
    bad_get = """
@gpu(compute)
void bad(PixelCoordinate xy, ReadTexture2D src, WriteTexture2D dst) {
    Float4 c = src.get(123);
    dst.put(xy, c);
}
int main() { return 0; }
"""
    _assert_parity_error(
        semantic_btrcc,
        tmp_path / "bad_get",
        bad_get,
        "'get' takes a PixelCoordinate parameter of the entry point",
    )

    bad_pixel = """
@gpu(pixel)
Float4 bad(Float4 p) {
    return p;
}
int main() { return 0; }
"""
    _assert_parity_error(
        semantic_btrcc,
        tmp_path / "bad_pixel",
        bad_pixel,
        "the first parameter of a pixel entry must be the struct its vertex stage returns",
    )


# ---------------------------------------------------------------------------
# Deliverable 5: HTTP.getAsync with untyped arrow lambda callback
# ---------------------------------------------------------------------------


def test_http_get_async_parity_and_execution(semantic_btrcc: Path, tmp_path: Path) -> None:
    if not os.environ.get("BTRC_NATIVE_HEADER_READER"):
        pytest.skip("requires BTRC_NATIVE_HEADER_READER (run inside nix develop)")

    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            payload = b"hello-async"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args: object) -> None:
            return

    server = socketserver.TCPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        source = f"""
import Library.Net.HTTP;

int main() {{
    var job = HTTP.getAsync("http://127.0.0.1:{port}/ping", (res) => {{
        print(res.ok() ? f"OK:{{res.body}}" : "Failed");
    }});
    var joined = job.join();
    print(f"status={{joined.status}}");
    return 0;
}}
"""
        src_path = tmp_path / "HttpAsync.btrc"
        src_path.write_text(source)
        ref_c = tmp_path / "RefHttp.c"
        ref_plan = tmp_path / "RefHttp.plan.json"
        self_c = tmp_path / "SelfHttp.c"
        self_plan = tmp_path / "SelfHttp.plan.json"
        ref = _reference(src_path, ref_c, tmp_path / "ref-cache", extra_args=("--emit-link-plan", str(ref_plan)))
        selfhost = _selfhost(semantic_btrcc, src_path, self_c, extra_args=("--emit-link-plan", str(self_plan)))
        assert ref.returncode == 0, f"reference HTTP.getAsync failed:\n{ref.stderr}"
        assert selfhost.returncode == 0, f"self-hosted HTTP.getAsync failed:\n{selfhost.stderr}"
        assert ref_c.read_text() == self_c.read_text(), "HTTP.getAsync C output diverged"

        ref_bin = tmp_path / "ref_http_bin"
        self_bin = tmp_path / "self_http_bin"
        NativePlanBuilder().build(
            plan_path=ref_plan,
            generated_c=ref_c,
            output=ref_bin,
            cc=HOST_C_COMPILERS[0],
            optimization=0,
            jobs=1,
            compile_flags=("-std=c11", "-pedantic-errors", "-Wall", "-Wextra", "-Werror"),
        )
        NativePlanBuilder().build(
            plan_path=self_plan,
            generated_c=self_c,
            output=self_bin,
            cc=HOST_C_COMPILERS[0],
            optimization=0,
            jobs=1,
            compile_flags=("-std=c11", "-pedantic-errors", "-Wall", "-Wextra", "-Werror"),
        )
        ref_run = subprocess.run([str(ref_bin)], capture_output=True, text=True, timeout=30)
        self_run = subprocess.run([str(self_bin)], capture_output=True, text=True, timeout=30)
        assert ref_run.returncode == 0, ref_run.stderr
        assert self_run.returncode == 0, self_run.stderr
        assert ref_run.stdout == "OK:hello-async\nstatus=200\n"
        assert self_run.stdout == "OK:hello-async\nstatus=200\n"
    finally:
        server.shutdown()
        server.server_close()
