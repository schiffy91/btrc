"""Dual-compiler parity, formatter, and runtime watchdog proofs for @ui effect enforcement."""

from __future__ import annotations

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
            "@gpu compute @ui void f() {}\nint main() { return 0; }\n",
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
