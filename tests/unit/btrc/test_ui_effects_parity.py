"""Dual-compiler parity, formatter, and runtime watchdog proofs for @ui effect enforcement."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from src.devex.formatter import BtrcFormatter
from tests.harness.toolchains import HOST_C_COMPILERS

REPOSITORY = Path(__file__).resolve().parents[3]


def _reference(source: Path, output: Path, cache: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            str(source),
            "--no-cache",
            "-o",
            str(output),
        ],
        cwd=REPOSITORY,
        env={**os.environ, "BTRC_CACHE_DIR": str(cache)},
        capture_output=True,
        text=True,
        timeout=120,
    )


def _selfhost(compiler: Path, source: Path, output: Path) -> subprocess.CompletedProcess[str]:
    compiled = subprocess.run(
        [str(compiler), str(source)],
        cwd=REPOSITORY,
        capture_output=True,
        text=True,
        timeout=120,
    )
    if compiled.returncode == 0:
        output.write_text(compiled.stdout)
    return compiled


@pytest.mark.parametrize(
    ("source_text", "expected_diagnostic"),
    (
        (
            "@ui(bogus) void f() {}\nint main() { return 0; }\n",
            "'@ui' only accepts '(blocking)'",
        ),
        (
            "@blocking(network) void f() {}\nint main() { return 0; }\n",
            "'@blocking' requires one of: blocking_io, gpu_wait, thread_wait, heavy_compute, process_spawn",
        ),
        (
            "interface Bad { @ui(blocking) void run(); }\nint main() { return 0; }\n",
            "'@ui(blocking)' is not allowed on interface method signatures; write '@ui'",
        ),
        (
            "@gpu(compute) @ui void f() {}\nint main() { return 0; }\n",
            "@gpu cannot be combined with @ui or @blocking",
        ),
        (
            "@realtime @ui(blocking) void f() {}\nint main() { return 0; }\n",
            "@realtime cannot be combined with @ui(blocking) or @blocking",
        ),
        (
            "@realtime @blocking(blocking_io) void f() {}\nint main() { return 0; }\n",
            "@realtime cannot be combined with @ui(blocking) or @blocking",
        ),
    ),
)
def test_ui_annotation_parse_errors_match_both_frontends(
    semantic_btrcc: Path,
    tmp_path: Path,
    source_text: str,
    expected_diagnostic: str,
) -> None:
    source = tmp_path / "BadUiSyntax.btrc"
    source.write_text(source_text)
    reference = _reference(source, tmp_path / "Ref.c", tmp_path / "ref-cache")
    selfhost = _selfhost(semantic_btrcc, source, tmp_path / "Self.c")
    assert reference.returncode != 0
    assert selfhost.returncode != 0
    assert expected_diagnostic in reference.stderr
    assert expected_diagnostic in selfhost.stderr


@pytest.mark.parametrize(
    ("source_text", "expected_diagnostic"),
    (
        (
            "import Library.System.FileSystem;\n"
            "string helper(string p) { return FileSystem.readText(p); }\n"
            '@ui void onFrame() { string s = helper("/tmp/none"); if (s.length > 0) {} }\n'
            "int main() { onFrame(); return 0; }\n",
            "@ui callable 'onFrame' reaches forbidden blocking_io operation 'FileSystem.readText()' "
            "via onFrame -> helper -> FileSystem.readText",
        ),
        (
            "import Library.Core.Time.Timer;\n"
            "interface ITick { @ui void tick(); }\n"
            "class BadTick implements ITick { public void tick() { Timer.sleepMillis(1); } }\n"
            "int main() { BadTick b = BadTick(); b.tick(); return 0; }\n",
            "@ui callable 'BadTick.tick' reaches forbidden thread_wait operation 'Timer.sleepMillis()' "
            "via BadTick.tick -> Timer.sleepMillis",
        ),
        (
            "@blocking(gpu_wait) void syncGpu() {}\n"
            "class Base { public @ui void render() {} }\n"
            "class Derived extends Base { public override void render() { syncGpu(); } }\n"
            "int main() { Derived d = Derived(); d.render(); return 0; }\n",
            "@ui callable 'Derived.render' reaches forbidden gpu_wait operation 'syncGpu()' "
            "via Derived.render -> syncGpu",
        ),
        (
            "@blocking(heavy_compute) int decodeWork(int n) { return n * 2; }\n"
            "@ui int handleClick(int n) { return decodeWork(n); }\n"
            "int main() { return handleClick(1) == 2 ? 0 : 1; }\n",
            "@ui callable 'handleClick' reaches forbidden heavy_compute operation 'decodeWork()' "
            "via handleClick -> decodeWork",
        ),
        (
            "import Library.System.Process;\n"
            '@ui void spawnFromUi() { Process.run("/bin/true"); }\n'
            "int main() { spawnFromUi(); return 0; }\n",
            "@ui callable 'spawnFromUi' reaches forbidden process_spawn operation 'Process.run()' "
            "via spawnFromUi -> Process.run",
        ),
        (
            "@ui void parallelOnUi() {\n"
            "    int xs[4] = {1, 2, 3, 4};\n"
            "    int total = 0;\n"
            "    parallel for x in xs { total = total + x; }\n"
            "}\n"
            "int main() { parallelOnUi(); return 0; }\n",
            "@ui callable 'parallelOnUi' reaches forbidden thread_wait operation 'parallel for' via parallelOnUi",
        ),
        (
            "import Library.System.Concurrency.WorkerPools;\n"
            "class Echo implements IWorkerRequestHandler {\n"
            "    public Echo() {}\n"
            "    public string handle(string req) { return req; }\n"
            "}\n"
            "@ui void waitOnUi(IWorkerPool pool) { pool.awaitReply(10); }\n"
            "int main() {\n"
            "    InlineWorkerPool pool = InlineWorkerPool(Echo());\n"
            "    waitOnUi(pool);\n"
            "    pool.close();\n"
            "    return 0;\n"
            "}\n",
            "@ui callable 'waitOnUi' reaches forbidden thread_wait operation 'InlineWorkerPool.awaitReply()' "
            "via waitOnUi -> InlineWorkerPool.awaitReply",
        ),
        (
            "class BlockingItem {\n"
            "    public BlockingItem() {}\n"
            "    public @blocking(blocking_io) void load() {}\n"
            "}\n"
            "@ui void loadAll(Vector<BlockingItem> items) {\n"
            "    for item in items { item.load(); }\n"
            "}\n"
            "int main() {\n"
            "    Vector<BlockingItem> items = [BlockingItem()];\n"
            "    loadAll(items);\n"
            "    return 0;\n"
            "}\n",
            "@ui callable 'loadAll' reaches forbidden blocking_io operation 'BlockingItem.load()' "
            "via loadAll -> BlockingItem.load",
        ),
    ),
)
def test_ui_effect_rejections_match_both_frontends(
    semantic_btrcc: Path,
    tmp_path: Path,
    source_text: str,
    expected_diagnostic: str,
) -> None:
    source = tmp_path / "BadUiEffect.btrc"
    source.write_text(source_text)
    reference = _reference(source, tmp_path / "Ref.c", tmp_path / "ref-cache")
    selfhost = _selfhost(semantic_btrcc, source, tmp_path / "Self.c")
    assert reference.returncode != 0
    assert selfhost.returncode != 0
    assert expected_diagnostic in reference.stderr
    assert expected_diagnostic in selfhost.stderr


@pytest.mark.skipif(not HOST_C_COMPILERS, reason="requires a strict C11 compiler")
def test_ui_safe_patterns_waiver_and_watchdog_run_from_both_frontends(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    source = tmp_path / "UiEffectsAndWatchdog.btrc"
    source.write_text(
        "import Library.Core.Time.Timer;\n"
        "import Library.System.Concurrency.WorkerPools;\n"
        "import Library.UI.Native.UIWatchdog;\n"
        "\n"
        "@blocking(heavy_compute)\n"
        "int heavyCodec(int x) { return x * 3; }\n"
        "\n"
        "@ui(blocking)\n"
        "int intentionalModalWaiver(int x) { return heavyCodec(x); }\n"
        "\n"
        "@ui (int, int) tuplePair(int a, int b) { return (a + 1, b + 2); }\n"
        "\n"
        "class EchoHandler implements IWorkerRequestHandler {\n"
        "\tpublic EchoHandler() {}\n"
        '\tpublic string handle(string req) { return req + "!"; }\n'
        "}\n"
        "\n"
        "@ui string pollWorkerFromUi(IWorkerPool pool) {\n"
        "\tWorkerReply reply = pool.pollReply();\n"
        '\treturn reply.kind == WorkerReplyKind.WORKER_REPLY_READY ? reply.payload : "";\n'
        "}\n"
        "\n"
        "int main() {\n"
        "\t(int, int) p = tuplePair(4, 9);\n"
        "\tif (p._0 != 5 || p._1 != 11) { return 1; }\n"
        "\tif (intentionalModalWaiver(7) != 21) { return 2; }\n"
        "\n"
        "\tInlineWorkerPool pool = InlineWorkerPool(EchoHandler());\n"
        '\tif (!pool.send(0, "hi")) { return 3; }\n'
        '\tif (pollWorkerFromUi(pool) != "hi!") { return 4; }\n'
        "\tif (pool.pollReply().kind != WorkerReplyKind.WORKER_REPLY_EMPTY) { return 5; }\n"
        "\tpool.close();\n"
        "\n"
        "\tUIWatchdog.setBudgetMillis(1.0, false);\n"
        "\tUIWatchdog.resetMetrics();\n"
        '\tlong long s0 = UIWatchdog.enter("fast");\n'
        "\tif (UIWatchdog.dispatchDepth() != 1) { return 6; }\n"
        '\tUIWatchdog.leave("fast", s0);\n'
        "\tif (UIWatchdog.dispatchDepth() != 0) { return 7; }\n"
        "\n"
        '\tlong long s1 = UIWatchdog.enter("slow-turn");\n'
        "\tTimer.sleepMillis(5);\n"
        '\tUIWatchdog.leave("slow-turn", s1);\n'
        "\tif (UIWatchdog.stallCount() != 1) { return 8; }\n"
        '\tif (UIWatchdog.lastStallLabel() != "slow-turn") { return 9; }\n'
        "\tif (UIWatchdog.maxStallMillis() < 1.0) { return 10; }\n"
        "\n"
        "\tUIWatchdog.setBudgetMillis(1.0, true);\n"
        "\tbool threw = false;\n"
        "\ttry {\n"
        '\t\tlong long s2 = UIWatchdog.enter("fail-turn");\n'
        "\t\tTimer.sleepMillis(5);\n"
        '\t\tUIWatchdog.leave("fail-turn", s2);\n'
        "\t} catch (string err) {\n"
        '\t\tthrew = err.contains("fail-turn");\n'
        "\t}\n"
        "\tUIWatchdog.setBudgetMillis(0.0, false);\n"
        "\tif (!threw || UIWatchdog.dispatchDepth() != 0) { return 11; }\n"
        '\tprint("PASS UiEffectsAndWatchdog");\n'
        "\treturn 0;\n"
        "}\n"
    )
    generated = {
        "reference": tmp_path / "UiEffectsReference.c",
        "selfhost": tmp_path / "UiEffectsSelfhost.c",
    }
    reference = _reference(source, generated["reference"], tmp_path / "ref-cache")
    selfhost = _selfhost(semantic_btrcc, source, generated["selfhost"])
    assert reference.returncode == 0, reference.stderr
    assert selfhost.returncode == 0, selfhost.stderr

    for frontend, c_source in generated.items():
        for compiler in HOST_C_COMPILERS:
            executable = tmp_path / f"UiEffects-{frontend}-{Path(compiler).name}"
            built = subprocess.run(
                [
                    compiler,
                    "-std=c11",
                    "-pedantic-errors",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-O2",
                    str(c_source),
                    "-pthread",
                    "-lm",
                    "-o",
                    str(executable),
                ],
                cwd=REPOSITORY,
                capture_output=True,
                text=True,
                timeout=90,
            )
            assert built.returncode == 0, built.stderr
            run = subprocess.run(
                [str(executable)],
                cwd=REPOSITORY,
                capture_output=True,
                text=True,
                timeout=30,
            )
            assert run.returncode == 0, run.stderr
            assert run.stdout == "PASS UiEffectsAndWatchdog\n"


def test_formatter_preserves_ui_and_blocking_annotations_idempotently() -> None:
    sample = (
        "interface IHandler {\n"
        "\t@ui void onTick();\n"
        "}\n"
        "\n"
        "@ui (int, int) pair(int a, int b) { return (a, b); }\n"
        "\n"
        "@ui(blocking) void showModal() {}\n"
        "\n"
        "@blocking(heavy_compute) int decode(int x) { return x; }\n"
    )
    formatter = BtrcFormatter()
    once = formatter.format(sample, "UiAnnotations.btrc")
    twice = formatter.format(once, "UiAnnotations.btrc")
    assert once == twice
    assert "@ui void onTick();" in once
    assert "@ui(int, int) pair(int a, int b)" in once
    assert "@ui(blocking) void showModal()" in once
    assert "@blocking(heavy_compute) int decode(int x)" in once


def test_report_ui_escapes_matches_both_frontends(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    source = tmp_path / "UiEscapeReport.btrc"
    source.write_text(
        "import Library.Core.Time.Timer;\n"
        "\n"
        "@ui(blocking) void modalOpen() { Timer.sleepMillis(0); }\n"
        "\n"
        "class Controller {\n"
        "\tpublic Controller() {}\n"
        "\tpublic @ui void fastTick() {}\n"
        "\tpublic @ui(blocking) void shutdownDrain() { Timer.sleepMillis(0); }\n"
        "}\n"
        "\n"
        "int main() {\n"
        "\tmodalOpen();\n"
        "\tController c = Controller();\n"
        "\tc.fastTick();\n"
        "\tc.shutdownDrain();\n"
        "\treturn 0;\n"
        "}\n"
    )
    ref_out = tmp_path / "Ref.c"
    self_out = tmp_path / "Self.c"
    ref_cmd = subprocess.run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            str(source),
            "--report-ui-escapes",
            "--no-cache",
            "-o",
            str(ref_out),
        ],
        cwd=REPOSITORY,
        env={**os.environ, "BTRC_CACHE_DIR": str(tmp_path / "ref-cache")},
        capture_output=True,
        text=True,
        timeout=120,
    )
    self_cmd = subprocess.run(
        [
            str(semantic_btrcc),
            "--report-ui-escapes",
            "--no-cache",
            str(source),
            "-o",
            str(self_out),
        ],
        cwd=REPOSITORY,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert ref_cmd.returncode == 0, ref_cmd.stderr
    assert self_cmd.returncode == 0, self_cmd.stderr
    assert "@ui(blocking) escape hatch on 'modalOpen'" in ref_cmd.stderr
    assert "@ui(blocking) escape hatch on 'Controller.shutdownDrain'" in ref_cmd.stderr
    assert "fastTick" not in ref_cmd.stderr
    assert ref_cmd.stderr == self_cmd.stderr

    # Without --report-ui-escapes, neither compiler emits escape hatch warnings.
    quiet_ref = _reference(source, tmp_path / "QuietRef.c", tmp_path / "quiet-cache")
    quiet_self = _selfhost(semantic_btrcc, source, tmp_path / "QuietSelf.c")
    assert quiet_ref.returncode == 0
    assert quiet_self.returncode == 0
    assert "escape hatch" not in quiet_ref.stderr
    assert "escape hatch" not in quiet_self.stderr


@pytest.mark.skipif(not HOST_C_COMPILERS, reason="requires a strict C11 compiler")
def test_watchdog_dynamic_blocking_guard_and_codec_pools_run(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    source = tmp_path / "WatchdogAndCodecPools.btrc"
    source.write_text(
        "import Library.Core.Bytes;\n"
        "import Library.Core.Compression.Brotli.Decoder;\n"
        "import Library.Core.Compression.Gzip;\n"
        "import Library.Core.Compression.ZlibReader;\n"
        "import Library.Core.Memory.Arena;\n"
        "import Library.Core.Memory.BufferPool;\n"
        "import Library.Core.Time.Timer;\n"
        "import Library.Media.Image.JPEG;\n"
        "import Library.Media.Image.PNG;\n"
        "import Library.Media.Image.Pixels;\n"
        "import Library.System.Concurrency.NativeWorker;\n"
        "import Library.System.FileSystem;\n"
        "import Library.UI.Native.UIWatchdog;\n"
        "\n"
        "class WorkerIoBody implements INativeWorkerBody {\n"
        "\tpublic bool ok = false;\n"
        "\tpublic WorkerIoBody() {}\n"
        "\tpublic int workLoop() {\n"
        "\t\tTimer.sleepMillis(1);\n"
        '\t\tFileSystem.readText("/nonexistent-watchdog-worker-path");\n'
        "\t\tself.ok = true;\n"
        "\t\treturn 0;\n"
        "\t}\n"
        "}\n"
        "\n"
        "int main() {\n"
        "\t// 1. Dynamic blocking assertions on the UI thread.\n"
        "\tUIWatchdog.resetMetrics();\n"
        "\tUIWatchdog.setFailOnBlocking(true);\n"
        '\tlong long turn = UIWatchdog.enter("dynamic-turn");\n'
        "\tbool caughtFs = false;\n"
        "\ttry {\n"
        '\t\tFileSystem.readText("/nonexistent-watchdog-ui-path");\n'
        "\t} catch (string err) {\n"
        '\t\tcaughtFs = err.contains("FileSystem.readText") && err.contains("dynamic-turn");\n'
        "\t}\n"
        "\tif (!caughtFs || UIWatchdog.blockingViolationCount() != 1) { return 1; }\n"
        "\n"
        "\t// Worker thread blocking I/O must NOT false-positive while UI thread is inside enter().\n"
        "\tWorkerIoBody body = WorkerIoBody();\n"
        "\tNativeWorker worker = NativeWorker();\n"
        "\tif (worker.start(body) != NATIVE_WORKER_STARTED) { return 2; }\n"
        "\tif (!worker.join() || worker.workerFailed() || !body.ok) { return 3; }\n"
        "\tif (UIWatchdog.blockingViolationCount() != 1) { return 4; }\n"
        "\n"
        "\t// Explicit enterBlocking()/leaveBlocking() permits modal/waived blocking.\n"
        "\tUIWatchdog.enterBlocking();\n"
        "\ttry {\n"
        "\t\tTimer.sleepMillis(1);\n"
        '\t\tFileSystem.readText("/nonexistent-watchdog-modal-path");\n'
        "\t} finally {\n"
        "\t\tUIWatchdog.leaveBlocking();\n"
        "\t}\n"
        "\tif (UIWatchdog.blockingViolationCount() != 1) { return 5; }\n"
        '\tUIWatchdog.leave("dynamic-turn", turn);\n'
        "\tUIWatchdog.setFailOnBlocking(false);\n"
        "\n"
        "\t// 2. Pooled stdlib codecs reuse BufferPool and Arena cleanly.\n"
        "\tBufferPool pool = BufferPool();\n"
        "\tArena scratch = Arena(65536);\n"
        "\n"
        '\tBytes? gz = Bytes.fromHex("1f8b0800000000000003010500faff68656c6c6f86a6103605000000");\n'
        '\tif (gz == null || Gzip.decode(gz, 1024, pool).toString() != "hello") { return 6; }\n'
        '\tBytes? zl = Bytes.fromHex("7801010500faff68656c6c6f062c0215");\n'
        '\tif (zl == null || ZlibReader.inflate(zl, 0, zl.length, 5, pool).toString() != "hello") { return 7; }\n'
        '\tBytes? br = Bytes.fromHex("40001068656c6c6f03");\n'
        "\tif (br == null) { return 8; }\n"
        "\tBytes brOut = BrotliDecoder(br, pool).decode(5);\n"
        '\tif (brOut.toString() != "hello") { return 9; }\n'
        "\tpool.releaseBytes(brOut);\n"
        "\n"
        "\tImage img = Image(32, 32);\n"
        "\timg.fill(RGBA(180, 90, 45, 255));\n"
        "\tBytes pngBytes = PNG.encode(img);\n"
        "\tBytes jpgBytes = JPEG.encode(img, 90);\n"
        "\tfor (int i = 0; i < 4; i++) {\n"
        "\t\tImage p = PNG.decode(pngBytes, 64000000, pool, scratch);\n"
        "\t\tif (!p.diff(img).exact() || scratch.usedBytes != 0) { return 10; }\n"
        "\t\tImage j = JPEG.decode(jpgBytes, 64000000, pool, scratch);\n"
        "\t\tif (j.width != 32 || !j.diff(img, 6).matches() || scratch.usedBytes != 0) { return 11; }\n"
        "\t}\n"
        "\tif (pool.retainedBytes < 32768L) { return 12; }\n"
        '\tprint("PASS WatchdogAndCodecPools");\n'
        "\treturn 0;\n"
        "}\n"
    )
    generated = {
        "reference": tmp_path / "WatchdogPoolsRef.c",
        "selfhost": tmp_path / "WatchdogPoolsSelf.c",
    }
    reference = _reference(source, generated["reference"], tmp_path / "ref-cache")
    selfhost = _selfhost(semantic_btrcc, source, generated["selfhost"])
    assert reference.returncode == 0, reference.stderr
    assert selfhost.returncode == 0, selfhost.stderr

    for frontend, c_source in generated.items():
        for compiler in HOST_C_COMPILERS:
            executable = tmp_path / f"WatchdogPools-{frontend}-{Path(compiler).name}"
            built = subprocess.run(
                [
                    compiler,
                    "-std=c11",
                    "-pedantic-errors",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-O2",
                    str(c_source),
                    "-pthread",
                    "-lm",
                    "-o",
                    str(executable),
                ],
                cwd=REPOSITORY,
                capture_output=True,
                text=True,
                timeout=90,
            )
            assert built.returncode == 0, built.stderr
            run = subprocess.run(
                [str(executable)],
                cwd=REPOSITORY,
                capture_output=True,
                text=True,
                timeout=30,
            )
            assert run.returncode == 0, f"{frontend} exit {run.returncode}: {run.stderr}"
            assert run.stdout == "PASS WatchdogAndCodecPools\n"


def _run_both_with_flags(
    semantic_btrcc: Path,
    source: Path,
    tmp_path: Path,
    extra_flags: tuple[str, ...],
) -> tuple[subprocess.CompletedProcess[str], subprocess.CompletedProcess[str], Path, Path]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    ref_out = tmp_path / "Ref.c"
    sh_out = tmp_path / "Self.c"
    ref = subprocess.run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            *extra_flags,
            str(source),
            "--no-cache",
            "-o",
            str(ref_out),
        ],
        cwd=REPOSITORY,
        env={**os.environ, "BTRC_CACHE_DIR": str(tmp_path / "ref-cache")},
        capture_output=True,
        text=True,
        timeout=120,
    )
    sh = subprocess.run(
        [str(semantic_btrcc), "--no-cache", *extra_flags, str(source), "-o", str(sh_out)],
        cwd=REPOSITORY,
        capture_output=True,
        text=True,
        timeout=120,
    )
    return ref, sh, ref_out, sh_out


def test_realtime_rejects_blocking_callees_parity(semantic_btrcc: Path, tmp_path: Path) -> None:
    source = tmp_path / "RealtimeBlocking.btrc"
    source.write_text(
        "@blocking(heavy_compute) int heavyDecode(int n) {\n"
        "\tint s = 0;\n"
        "\tfor (int i = 0; i < n; i++) { s += i; }\n"
        "\treturn s;\n"
        "}\n"
        "@realtime int audioCallback(int n) { return heavyDecode(n); }\n"
        "int main() { return audioCallback(4); }\n"
    )
    ref, sh, _, _ = _run_both_with_flags(semantic_btrcc, source, tmp_path, ())
    assert ref.returncode != 0
    assert sh.returncode != 0
    assert "@blocking(heavy_compute)" in ref.stderr
    assert "@blocking(heavy_compute)" in sh.stderr
    assert "audioCallback" in ref.stderr and "audioCallback" in sh.stderr


def test_stdlib_heavy_compute_blocking_tags_parity(semantic_btrcc: Path, tmp_path: Path) -> None:
    source = tmp_path / "HeavyCodecUi.btrc"
    source.write_text(
        "import Library.Core.Bytes;\n"
        "import Library.Core.Compression.Gzip;\n"
        "@ui int badDecode() {\n"
        '\tBytes? gz = Bytes.fromHex("1f8b0800000000000003010500faff68656c6c6f86a6103605000000");\n'
        "\tif (gz == null) { return 0; }\n"
        "\treturn Gzip.decode(gz, 1024).length;\n"
        "}\n"
        "int main() { return badDecode(); }\n"
    )
    ref, sh, _, _ = _run_both_with_flags(semantic_btrcc, source, tmp_path, ())
    assert ref.returncode != 0
    assert sh.returncode != 0
    assert "heavy_compute" in ref.stderr and "Gzip.decode" in ref.stderr
    assert "heavy_compute" in sh.stderr and "Gzip.decode" in sh.stderr


def test_warn_and_error_unmarked_blocking_flags_parity(semantic_btrcc: Path, tmp_path: Path) -> None:
    # 1. Direct blocking-syscall wrapper is flagged; internal transitive app helper is not.
    source = tmp_path / "UnmarkedBlocking.btrc"
    source.write_text(
        "void rawOpenWrapper() {\n"
        '\tFILE* f = fopen("/nonexistent-btrc-probe", "r");\n'
        "\tif (f != null) { fclose(f); }\n"
        "}\n"
        "void internalHelper() { rawOpenWrapper(); }\n"
        "int main() { internalHelper(); return 0; }\n"
    )
    warn_ref, warn_sh, _, _ = _run_both_with_flags(
        semantic_btrcc, source, tmp_path / "warn", ("--warn-unmarked-blocking",)
    )
    assert warn_ref.returncode == 0, warn_ref.stderr
    assert warn_sh.returncode == 0, warn_sh.stderr
    assert "rawOpenWrapper" in warn_ref.stderr
    assert "rawOpenWrapper" in warn_sh.stderr
    assert "internalHelper" not in warn_ref.stderr
    assert "internalHelper" not in warn_sh.stderr

    err_ref, err_sh, _, _ = _run_both_with_flags(
        semantic_btrcc, source, tmp_path / "err", ("--error-unmarked-blocking",)
    )
    assert err_ref.returncode != 0
    assert err_sh.returncode != 0
    assert "rawOpenWrapper" in err_ref.stderr
    assert "rawOpenWrapper" in err_sh.stderr
    assert "internalHelper" not in err_ref.stderr
    assert "internalHelper" not in err_sh.stderr

    # 2. Exported public package API calling blocking stdlib is flagged; private method & app helper are not.
    pkg_root = tmp_path / "pkg_scope"
    pkg_dir = pkg_root / "libpkg"
    pkg_dir.mkdir(parents=True)
    (pkg_dir / "btrc.toml").write_text(
        'manifest-version = 1\n\n[package]\nname = "libpkg"\nexports = ["Api"]\n',
        encoding="utf-8",
    )
    (pkg_dir / "Api.btrc").write_text(
        "import Library.Core.Time.Timer;\n"
        "class Api {\n"
        "\tprivate class void secretWait() { Timer.sleepMillis(1); }\n"
        "\tpublic class void exportedFetch() { Api.secretWait(); }\n"
        "}\n",
        encoding="utf-8",
    )
    (pkg_root / "btrc.toml").write_text(
        'manifest-version = 1\n\n[package]\nname = "consumer"\n\n[dependencies]\nlibpkg = { path = "libpkg" }\n',
        encoding="utf-8",
    )
    app = pkg_root / "App.btrc"
    app.write_text(
        "import libpkg.Api;\n"
        "void appInternalHelper() { Api.exportedFetch(); }\n"
        "int main() { appInternalHelper(); return 0; }\n",
        encoding="utf-8",
    )
    pkg_warn_ref, pkg_warn_sh, _, _ = _run_both_with_flags(
        semantic_btrcc, app, tmp_path / "pkg_warn", ("--warn-unmarked-blocking",)
    )
    assert pkg_warn_ref.returncode == 0, pkg_warn_ref.stderr
    assert pkg_warn_sh.returncode == 0, pkg_warn_sh.stderr
    assert "unmarked blocking callable 'Api.exportedFetch'" in pkg_warn_ref.stderr
    assert "unmarked blocking callable 'Api.exportedFetch'" in pkg_warn_sh.stderr
    assert "unmarked blocking callable 'Api.secretWait'" not in pkg_warn_ref.stderr
    assert "unmarked blocking callable 'Api.secretWait'" not in pkg_warn_sh.stderr
    assert "unmarked blocking callable 'appInternalHelper'" not in pkg_warn_ref.stderr
    assert "unmarked blocking callable 'appInternalHelper'" not in pkg_warn_sh.stderr


def test_package_archive_propagates_blocking_effects_parity(semantic_btrcc: Path, tmp_path: Path) -> None:
    pkg_dir = tmp_path / "blocking_pkg"
    pkg_dir.mkdir()
    (pkg_dir / "btrc.toml").write_text(
        'manifest-version = 1\n\n[package]\nname = "blocking_pkg"\nexports = ["Worker"]\n',
        encoding="utf-8",
    )
    (pkg_dir / "Worker.btrc").write_text(
        "import Library.Core.Time.Timer;\n\n"
        "class Worker {\n"
        "\tpublic class void pauseBriefly() { Timer.sleepMillis(1); }\n"
        "}\n",
        encoding="utf-8",
    )
    archive_dir = tmp_path / "archive"
    built_pkg = subprocess.run(
        [
            str(semantic_btrcc),
            "--build-package",
            str(pkg_dir),
            "-o",
            str(archive_dir),
        ],
        cwd=REPOSITORY,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert built_pkg.returncode == 0, built_pkg.stderr
    manifests = list(archive_dir.glob("*.manifest"))
    assert len(manifests) == 1
    manifest_data = json.loads(manifests[0].read_text(encoding="utf-8"))
    assert "Worker.pauseBriefly\tthread_wait" in manifest_data["blocking_effects"]

    consumer = tmp_path / "App.btrc"
    consumer.write_text(
        "import blocking_pkg.Worker;\n"
        "@ui void onTick() { Worker.pauseBriefly(); }\n"
        "int main() { onTick(); return 0; }\n",
        encoding="utf-8",
    )
    (tmp_path / "btrc.toml").write_text(
        'manifest-version = 1\n\n[package]\nname = "app"\n\n[dependencies]\nblocking_pkg = { path = "blocking_pkg" }\n',
        encoding="utf-8",
    )
    ref, sh, _, _ = _run_both_with_flags(
        semantic_btrcc, consumer, tmp_path / "consume", ("--package-archive", str(archive_dir))
    )
    assert ref.returncode != 0
    assert sh.returncode != 0
    assert "thread_wait" in ref.stderr and "Worker.pauseBriefly" in ref.stderr
    assert "thread_wait" in sh.stderr and "Worker.pauseBriefly" in sh.stderr


def test_gui_dispatch_background_and_pbkdf2_and_contracts_parity(semantic_btrcc: Path, tmp_path: Path) -> None:
    # 1. Verify @requires/@ensures + --verify-opt + PBKDF2 produce byte-identical C11 and pass RFC 6070 vector.
    source = tmp_path / "ContractsAndPbkdf2.btrc"
    source.write_text(
        "import Library.Core.Bytes;\n"
        "import Library.Crypto.Primitives.HKDF;\n"
        "@requires(x >= 0) @ensures(result == x + 1)\n"
        "int bump(int x) { return x + 1; }\n"
        "int main() {\n"
        '\tBytes dk = PBKDF2.deriveBytes(Bytes.fromString("password"), Bytes.fromString("salt"), 1, 32);\n'
        '\tif (dk.toHex() != "120fb6cffcf8b32c43e7225256c4f837a86548c92ccc35480805987cb70be17b") { return 1; }\n'
        "\tif (bump(41) != 42) { return 2; }\n"
        '\tprint("PASS ContractsAndPbkdf2");\n'
        "\treturn 0;\n"
        "}\n",
        encoding="utf-8",
    )
    ref, sh, ref_c, sh_c = _run_both_with_flags(semantic_btrcc, source, tmp_path / "pbkdf2", ("--verify-opt",))
    assert ref.returncode == 0, ref.stderr
    assert sh.returncode == 0, sh.stderr
    assert ref_c.read_text(encoding="utf-8") == sh_c.read_text(encoding="utf-8")

    cc = HOST_C_COMPILERS[0]
    exe = tmp_path / "pbkdf2_exe"
    built = subprocess.run(
        [cc, "-std=c11", "-pedantic-errors", "-Wall", "-Wextra", "-Werror", "-O2", str(ref_c), "-o", str(exe)],
        cwd=REPOSITORY,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert built.returncode == 0, built.stderr
    ran = subprocess.run([str(exe)], cwd=REPOSITORY, capture_output=True, text=True, timeout=30)
    assert ran.returncode == 0 and ran.stdout == "PASS ContractsAndPbkdf2\n"

    # 2. Verify GUI.dispatchBackground completion enforces @ui (blocking completion is rejected in both compilers)
    # and clean non-blocking completion compiles with byte-identical C11 in both compilers.
    bad_bg = tmp_path / "BadBgCompletion.btrc"
    bad_bg.write_text(
        "import Library.Core.Time.Timer;\n"
        "import Library.UI.Native.BackgroundDispatch;\n"
        "class BadDone implements IBackgroundCompletion {\n"
        "\tpublic void onComplete() { Timer.sleepMillis(1); }\n"
        "\tpublic void onError(string error) {}\n"
        "}\n"
        "int main() { BadDone d = BadDone(); d.onComplete(); return 0; }\n",
        encoding="utf-8",
    )
    bg_ref, bg_sh, _, _ = _run_both_with_flags(semantic_btrcc, bad_bg, tmp_path / "bad_bg", ())
    assert bg_ref.returncode != 0
    assert bg_sh.returncode != 0
    assert "thread_wait" in bg_ref.stderr and "BadDone.onComplete" in bg_ref.stderr
    assert "thread_wait" in bg_sh.stderr and "BadDone.onComplete" in bg_sh.stderr

    good_bg = tmp_path / "GoodBgAction.btrc"
    good_bg.write_text(
        "import Library.Core.Time.Timer;\n"
        "import Library.UI.Native.BackgroundDispatch;\n"
        "int computeOnWorker() { Timer.sleepMillis(1); return 42; }\n"
        "int gResult = 0;\n"
        "@ui void applyOnUi(int value) { gResult = value; }\n"
        "class Job implements IBackgroundWork, IBackgroundCompletion {\n"
        "\tpublic int answer = 0;\n"
        "\tpublic void run() { Timer.sleepMillis(1); self.answer = 7; }\n"
        "\tpublic void onComplete() { gResult += self.answer; }\n"
        "\tpublic void onError(string error) { gResult = -1; }\n"
        "}\n"
        "int main() {\n"
        "\tBackgroundDispatchHandle h = BackgroundDispatchHandle();\n"
        "\tJob j = Job();\n"
        "\tGUIBackgroundWorkAction a = GUIBackgroundWorkAction(j, j, h);\n"
        "\ta.runOnWorker();\n"
        "\ta.deliverOnUI();\n"
        "\tBackgroundDispatchHandle h2 = BackgroundDispatchHandle();\n"
        "\tvar v = new GUIBackgroundValueAction<int>(computeOnWorker, applyOnUi, null, h2);\n"
        "\tv.runOnWorker();\n"
        "\tv.deliverOnUI();\n"
        "\treturn gResult == 42 ? 0 : 1;\n"
        "}\n",
        encoding="utf-8",
    )
    good_ref, good_sh, good_ref_c, good_sh_c = _run_both_with_flags(
        semantic_btrcc, good_bg, tmp_path / "good_bg", ("--verify-opt",)
    )
    assert good_ref.returncode == 0, good_ref.stderr
    assert good_sh.returncode == 0, good_sh.stderr
    assert good_ref_c.read_text(encoding="utf-8") == good_sh_c.read_text(encoding="utf-8")
