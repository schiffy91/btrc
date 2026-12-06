"""Tier 3 grammar-driven differential fuzzer for btrcpy vs btrcc.

Generates deterministic, well-typed BTRC programs covering arithmetic, structs,
classes, inheritance, interfaces, generics, nullability (`T?`), `@realtime` +
`@nothrow`, `@ui` + `@blocking(heavy_compute)`, `try`/`catch`/`finally`/`throw`,
`Vector`/`Map`/`string` ARC, `@requires`/`@ensures`, and control flow.

For every seed:
  1. Compiles with BOTH `btrcpy` and `btrcc` (with `--verify-opt` enabled).
  2. Asserts byte-identical C11 output between both compilers.
  3. Compiles emitted C11 with strict `-std=c11 -pedantic-errors -Wall -Wextra -Werror`
     at both `-O0` and `-O2`.
  4. Executes both binaries and asserts exit code 0 and identical stdout.
"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))


class ProgramGenerator:
    """Deterministic grammar-driven generator of valid, UB-free BTRC programs."""

    def __init__(self, seed: int) -> None:
        self._rng = random.Random(seed)
        self._seed = seed

    def _safe_int_expr(self, vars_in_scope: list[str], depth: int = 0, *, realtime: bool = False) -> str:
        if depth >= 2 or (depth >= 1 and self._rng.random() < 0.45):
            if vars_in_scope and self._rng.random() < 0.65:
                return self._rng.choice(vars_in_scope)
            return str(self._rng.randint(-12, 24))
        choices = (
            ("add", "sub", "mul", "bit", "ternary") if realtime else ("add", "sub", "mul", "mod", "bit", "ternary")
        )
        kind = self._rng.choice(choices)
        left = self._safe_int_expr(vars_in_scope, depth + 1, realtime=realtime)
        right = self._safe_int_expr(vars_in_scope, depth + 1, realtime=realtime)
        if kind == "add":
            return f"(({left}) + ({right}))"
        if kind == "sub":
            return f"(({left}) - ({right}))"
        if kind == "mul":
            small = self._rng.randint(-5, 7)
            return f"(({left}) * {small})"
        if kind == "mod":
            divisor = self._rng.randint(2, 11)
            return f"(({left}) % {divisor})"
        if kind == "bit":
            mask = self._rng.choice((7, 15, 31, 63))
            return f"((({left}) ^ ({right})) & {mask})"
        if left == right:
            right = f"(({right}) + 1)"
        cond_op = self._rng.choice(("<", "<=", ">", ">=", "==", "!="))
        return f"(({left}) {cond_op} ({right}) ? {self._rng.randint(1, 9)} : {self._rng.randint(10, 19)})"

    def generate(self) -> str:
        r = self._rng
        lines: list[str] = [
            f"// Differential fuzz seed {self._seed}",
            "import Library.Core.Collections.Vector;",
            "import Library.Core.Collections.Map;",
            "",
        ]

        # 1. Plain struct with randomized fields.
        s_a = r.randint(1, 15)
        s_b = r.randint(1, 15)
        lines.extend(
            [
                "struct PairPod {",
                "    int x;",
                "    int y;",
                "};",
                "",
            ]
        )

        # 2. Interface + base/derived class hierarchy + generic Box<T>.
        add_delta = r.randint(1, 9)
        mul_factor = r.randint(2, 5)
        lines.extend(
            [
                "interface IScorer {",
                "    int score(int input);",
                "}",
                "",
                "class BaseScorer implements IScorer {",
                "    public int bias;",
                "    public BaseScorer(int bias) { self.bias = bias; }",
                "    public int score(int input) { return input + self.bias; }",
                "}",
                "",
                "class ScaledScorer extends BaseScorer {",
                "    public int factor;",
                "    public ScaledScorer(int bias, int factor) {",
                "        self.bias = bias;",
                "        self.factor = factor;",
                "    }",
                "    public override int score(int input) { return (input + self.bias) * self.factor; }",
                "}",
                "",
                "class Holder<T> {",
                "    public T value;",
                "    public Holder(T value) { self.value = value; }",
                "    public T get() { return self.value; }",
                "}",
                "",
            ]
        )

        # 3. @realtime @nothrow @requires/@ensures bounded loop helper.
        loop_limit = r.randint(3, 12)
        rt_expr = self._safe_int_expr(["i", "acc", "seedVal"], realtime=True)
        lines.extend(
            [
                "@realtime @nothrow @requires(n >= 0) @ensures(result >= 0)",
                "int rtStep(int n, int seedVal) {",
                "    int acc = 0;",
                "    for (int i = 0; i < n; i++) {",
                f"        int term = ({rt_expr}) & 255;",
                "        acc = (acc + term) & 65535;",
                "    }",
                "    return acc;",
                "}",
                "",
            ]
        )

        # 4. @ui non-blocking helper + separate @blocking(heavy_compute) helper (never called from @ui).
        lines.extend(
            [
                "@ui int uiCombine(int a, int b) {",
                "    return (a ^ (b * 3)) & 1023;",
                "}",
                "",
                "@blocking(heavy_compute) int heavyMix(int x) {",
                "    int acc = x;",
                f"    for (int i = 0; i < {r.randint(4, 10)}; i++) {{",
                "        acc = ((acc * 3) + i) & 4095;",
                "    }",
                "    return acc;",
                "}",
                "",
            ]
        )

        # 5. Nullable T? helper + recursive bounded helper + switch helper.
        rec_depth = r.randint(2, 6)
        switch_cases = r.sample(range(0, 6), 3)
        lines.extend(
            [
                "int readNullable(BaseScorer? maybe, int fallback) {",
                "    if (maybe == null) { return fallback; }",
                "    return maybe.score(fallback);",
                "}",
                "",
                "int boundedRec(int n, int acc) {",
                "    if (n <= 0) { return acc; }",
                "    return boundedRec(n - 1, (acc + n * 2) & 4095);",
                "}",
                "",
                "int switchMix(int k) {",
                "    switch (k % 6) {",
                f"        case {switch_cases[0]}: return {r.randint(10, 30)};",
                f"        case {switch_cases[1]}: return {r.randint(31, 60)};",
                f"        case {switch_cases[2]}: return {r.randint(61, 90)};",
                f"        default: return {r.randint(1, 9)};",
                "    }",
                "}",
                "",
            ]
        )

        # 6. Throwing + finally helper exercising Stage 5 may-throw analysis.
        throw_threshold = r.randint(0, 5)
        lines.extend(
            [
                "int checkedCompute(int x) {",
                f'    if (x == {throw_threshold}) {{ throw "hit threshold"; }}',
                f"    return (x + {r.randint(1, 7)}) * 2;",
                "}",
                "",
                "int runExceptionFlow(int x) {",
                "    int trace = 0;",
                "    try {",
                "        trace += checkedCompute(x);",
                "    } catch (string err) {",
                "        trace += err.length;",
                "    } finally {",
                "        trace += 100;",
                "    }",
                "    return trace;",
                "}",
                "",
            ]
        )

        # 7. Vector + Map + string ARC exercise.
        vec_vals = [r.randint(1, 40) for _ in range(r.randint(3, 6))]
        vec_lit = ", ".join(str(v) for v in vec_vals)
        e1_val = r.randint(0, 8)
        e2_val = throw_threshold
        lines.extend(
            [
                "int main() {",
                f"    struct PairPod p = {{{s_a}, {s_b}}};",
                f"    BaseScorer base = BaseScorer({add_delta});",
                f"    ScaledScorer scaled = ScaledScorer({add_delta}, {mul_factor});",
                "    IScorer iface = scaled;",
                "    Holder<int> boxed = new Holder<int>(p.x + p.y);",
                "    BaseScorer? absent = null;",
                "    BaseScorer? present = base;",
                f"    int vNull = readNullable(absent, {r.randint(1, 20)}) + readNullable(present, {r.randint(1, 20)});",
                f"    int vRt = rtStep({loop_limit}, boxed.get());",
                "    int vUi = uiCombine(vRt, iface.score(p.x));",
                "    int vHeavy = heavyMix(vUi);",
                f"    int vRec = boundedRec({rec_depth}, p.y);",
                f"    int vSw = switchMix({r.randint(0, 20)});",
                f"    int vExc = runExceptionFlow({e1_val}) + runExceptionFlow({e2_val});",
                f"    Vector<int> nums = [{vec_lit}];",
                "    int vSum = 0;",
                "    for (int i = 0; i < nums.length; i++) { vSum += nums.get(i); }",
                '    Map<string, int> counts = {"a": 3, "b": 7};',
                '    counts.put("c", vSum & 127);',
                '    int mSum = counts.get("a") + counts.get("b") + counts.get("c");',
                "    int total = (vNull + vRt + vUi + vHeavy + vRec + vSw + vExc + vSum + mSum) & 0x7FFFFFFF;",
                '    printf("%d\\n", total);',
                "    return 0;",
                "}",
                "",
            ]
        )
        return "\n".join(lines)


@dataclass(frozen=True)
class FuzzSeedResult:
    seed: int
    ok: bool
    c_identical: bool
    o0_stdout: str
    o2_stdout: str
    error: str = ""


def discover_btrcc() -> Path | None:
    """Locate an existing self-hosted btrcc binary in bin/ or build/test-btrcc/."""
    candidates: list[Path] = []
    bin_btrcc = REPO / "bin/btrcc"
    if bin_btrcc.is_file():
        candidates.append(bin_btrcc)
    cache_root = REPO / "build/test-btrcc"
    if cache_root.is_dir():
        found = sorted(cache_root.glob("*/btrcc"), key=lambda p: p.stat().st_mtime, reverse=True)
        candidates.extend(p for p in found if p.is_file())
    return candidates[0] if candidates else None


def run_seed(
    seed: int,
    btrcc: Path,
    cc: str,
    tmp_dir: Path,
    *,
    verify_opt: bool = True,
) -> FuzzSeedResult:
    source = ProgramGenerator(seed).generate()
    src_path = tmp_dir / f"fuzz_{seed}.btrc"
    src_path.write_text(source, encoding="utf-8")

    c_py = tmp_dir / f"fuzz_{seed}_py.c"
    c_sh = tmp_dir / f"fuzz_{seed}_sh.c"
    extra = ["--verify-opt"] if verify_opt else []

    py_cmd = [sys.executable, "-m", "src.compiler.python.main", "--no-cache", *extra, str(src_path), "-o", str(c_py)]
    sh_cmd = [str(btrcc), "--no-cache", *extra, str(src_path), "-o", str(c_sh)]

    py_proc = subprocess.run(py_cmd, cwd=REPO, capture_output=True, text=True, timeout=60)
    if py_proc.returncode != 0:
        return FuzzSeedResult(seed, False, False, "", "", f"btrcpy failed: {py_proc.stderr.strip()}")

    sh_env = {**os.environ, "BTRC_HOME": str(REPO / "src")}
    sh_proc = subprocess.run(sh_cmd, cwd=REPO, env=sh_env, capture_output=True, text=True, timeout=60)
    if sh_proc.returncode != 0:
        return FuzzSeedResult(seed, False, False, "", "", f"btrcc failed: {sh_proc.stderr.strip()}")

    py_text = c_py.read_text(encoding="utf-8")
    sh_text = c_sh.read_text(encoding="utf-8")
    if py_text != sh_text:
        diff = "".join(
            difflib.unified_diff(
                py_text.splitlines(keepends=True)[:40],
                sh_text.splitlines(keepends=True)[:40],
                fromfile="btrcpy.c",
                tofile="btrcc.c",
            )
        )
        return FuzzSeedResult(seed, False, False, "", "", f"C11 parity mismatch:\n{diff}")

    strict_flags = ["-std=c11", "-pedantic-errors", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function"]
    exe_o0 = tmp_dir / f"fuzz_{seed}_o0"
    exe_o2 = tmp_dir / f"fuzz_{seed}_o2"

    for opt, exe in (("-O0", exe_o0), ("-O2", exe_o2)):
        cc_proc = subprocess.run(
            [cc, *strict_flags, opt, str(c_py), "-o", str(exe)],
            cwd=REPO,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if cc_proc.returncode != 0:
            return FuzzSeedResult(seed, False, True, "", "", f"{cc} {opt} failed: {cc_proc.stderr.strip()}")

    run_o0 = subprocess.run([str(exe_o0)], capture_output=True, text=True, timeout=30)
    run_o2 = subprocess.run([str(exe_o2)], capture_output=True, text=True, timeout=30)
    if run_o0.returncode != 0 or run_o2.returncode != 0:
        return FuzzSeedResult(
            seed,
            False,
            True,
            run_o0.stdout.strip(),
            run_o2.stdout.strip(),
            f"nonzero exit: O0={run_o0.returncode}, O2={run_o2.returncode}",
        )
    if run_o0.stdout != run_o2.stdout:
        return FuzzSeedResult(
            seed,
            False,
            True,
            run_o0.stdout.strip(),
            run_o2.stdout.strip(),
            f"O0 vs O2 stdout mismatch: {run_o0.stdout!r} != {run_o2.stdout!r}",
        )
    return FuzzSeedResult(seed, True, True, run_o0.stdout.strip(), run_o2.stdout.strip())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Grammar-driven differential fuzzer (btrcpy vs btrcc + strict C11).")
    parser.add_argument("--seeds", type=int, default=25, help="Number of random seeds to generate and test")
    parser.add_argument("--start-seed", type=int, default=1, help="Starting integer seed")
    parser.add_argument("--btrcc", type=Path, default=None, help="Path to self-hosted btrcc binary")
    parser.add_argument("--cc", default=shutil.which("clang") or "cc", help="Strict C11 compiler")
    parser.add_argument("--no-verify-opt", action="store_true", help="Disable --verify-opt during fuzzing")
    parser.add_argument("--json", type=Path, default=None, help="Optional JSON report path")
    args = parser.parse_args(argv)

    btrcc = args.btrcc or discover_btrcc()
    if btrcc is None or not btrcc.is_file():
        raise SystemExit("btrcc binary not found; build it first or pass --btrcc PATH")

    t0 = time.perf_counter()
    results: list[FuzzSeedResult] = []
    with tempfile.TemporaryDirectory(prefix="btrc-diff-fuzz-") as tmp:
        tmp_dir = Path(tmp)
        for seed in range(args.start_seed, args.start_seed + args.seeds):
            res = run_seed(seed, btrcc, args.cc, tmp_dir, verify_opt=not args.no_verify_opt)
            results.append(res)
            if not res.ok:
                print(f"[diff-fuzz] seed {seed}: FAIL — {res.error}", flush=True)
                break

    elapsed = round(time.perf_counter() - t0, 3)
    passed = sum(1 for r in results if r.ok)
    all_ok = passed == args.seeds
    print(
        f"[diff-fuzz] {passed}/{args.seeds} seeds passed (byte-identical C11 + strict -std=c11 -O0/-O2) in {elapsed}s",
        flush=True,
    )

    if args.json is not None:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(
            json.dumps(
                {
                    "schema": "btrc.diff-fuzz.v1",
                    "seeds": args.seeds,
                    "passed": passed,
                    "all_ok": all_ok,
                    "elapsed_s": elapsed,
                    "results": [
                        {
                            "seed": r.seed,
                            "ok": r.ok,
                            "c_identical": r.c_identical,
                            "stdout": r.o0_stdout,
                            "error": r.error,
                        }
                        for r in results
                    ],
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
