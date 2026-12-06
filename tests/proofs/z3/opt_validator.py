"""Tier 3 SMT translation validation for Stage 5 optimization (--verify-opt).

Compiles BTRC programs through Stage 4 -> Stage 5 with `verify_opt=True`,
encodes reachability, error-effect Horn-clause soundness, and ARC elision
monotonicity as SMT-LIB2 obligations, and verifies them with Z3 (when present
on PATH) or with an exact built-in Boolean/Horn SMT evaluator.
"""

from __future__ import annotations

import argparse
import copy
import json
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from src.compiler.python.abi.hosted import HOSTED_ABI
from src.compiler.python.application.compiler import Compiler
from src.compiler.python.application.results import CompilerOptions, CompilerOutput
from src.compiler.python.ir.lowering.types import CodegenError
from src.compiler.python.ir.nodes import IRCall, IRFunctionRef, IRModule, IRNode
from src.compiler.python.ir.optimization.exceptions.effects import ErrorClause, ErrorEffectAnalysis
from src.compiler.python.ir.optimization.optimizer import IROptimizer, Stage5TranslationValidator
from src.compiler.python.runtime.catalog import RuntimeHelperCatalog


@dataclass(frozen=True)
class OptValidationReport:
    name: str
    verified: bool
    solver: str
    entry_ok: bool
    reachability_ok: bool
    horn_clauses_ok: bool
    arc_monotonic_ok: bool
    clause_count: int
    smtlib: str
    reason: str = ""


class Stage5SmtValidator:
    """SMT-LIB2 translator and checker for Stage 5 before/after IR equivalence obligations."""

    _RETAIN_HELPERS = Stage5TranslationValidator._RETAIN_HELPERS
    _ENTRIES = frozenset({"main", "btrc_main"})

    def __init__(self, *, z3_path: str | None = None) -> None:
        self._z3 = z3_path if z3_path is not None else shutil.which("z3")
        self._catalog = RuntimeHelperCatalog()

    @staticmethod
    def _smt_atom(atom: str) -> str:
        safe = atom.replace(":", "__").replace("#", "_h_").replace("/", "_s_")
        return f"atom_{safe}"

    @classmethod
    def _count_retains(cls, root: IRNode | None) -> int:
        return Stage5TranslationValidator._count_retains(root)

    @staticmethod
    def _direct_refs(root: IRNode | None) -> set[str]:
        refs: set[str] = set()
        if root is None:
            return refs
        for node in root.walk():
            if isinstance(node, IRCall) and isinstance(node.callee, str):
                refs.add(node.callee)
            elif isinstance(node, IRFunctionRef):
                refs.add(node.name)
        return refs

    def validate_modules(self, name: str, before: IRModule, after: IRModule) -> OptValidationReport:
        defined_before = {fn.name for fn in before.function_defs if fn.body is not None}
        defined_after = {fn.name for fn in after.function_defs if fn.body is not None}
        entries_before = sorted(defined_before & self._ENTRIES)
        entry_ok = all(e in defined_after for e in entries_before)

        deleted = defined_before - defined_after
        dangling_edges: list[tuple[str, str]] = []
        for fn in after.function_defs:
            for ref in sorted(self._direct_refs(fn.body) & deleted):
                dangling_edges.append((fn.name, ref))
        for glob in after.global_decls:
            for ref in sorted(self._direct_refs(glob.init) & deleted):
                dangling_edges.append((glob.name, ref))
        reachability_ok = not dangling_edges

        retains_before = {fn.name: self._count_retains(fn.body) for fn in before.function_defs if fn.body is not None}
        retains_after = {fn.name: self._count_retains(fn.body) for fn in after.function_defs if fn.body is not None}
        arc_violations: list[str] = []
        for fn in after.function_defs:
            if fn.body is None:
                continue
            b_cnt = retains_before.get(fn.name, retains_after[fn.name])
            a_cnt = retains_after[fn.name]
            if a_cnt > b_cnt:
                arc_violations.append(f"{fn.name}: retains {b_cnt}->{a_cnt}")
            if fn.is_realtime and a_cnt > 0:
                arc_violations.append(f"@realtime {fn.name}: retains={a_cnt}")
        arc_monotonic_ok = not arc_violations

        # Extract post-optimization error-effect Horn clauses and verify every
        # clause + solved atom holds under the Stage 5 solution.
        solved_atoms = set(after.error_effects or ())
        post_analysis = ErrorEffectAnalysis(after, self._catalog, HOSTED_ABI)
        post_flows = post_analysis.flows()
        post_clauses = post_analysis.clauses(post_flows)
        post_solution = post_analysis.solve(post_flows)
        full_solved = set(solved_atoms) | {a for a in post_solution._atoms if a.startswith("L:")}

        # Emit SMT-LIB2 encoding of Horn-clause + reachability + ARC soundness.
        smtlib = self._encode_smtlib(
            name=name,
            entries_before=entries_before,
            defined_after=defined_after,
            dangling_edges=dangling_edges,
            arc_violations=arc_violations,
            post_clauses=post_clauses,
            solved_atoms=full_solved,
            post_lines=post_solution.lines(),
            emitted_lines=solved_atoms,
        )

        horn_ok, solver_used = self._check_smt(smtlib, post_clauses, full_solved, post_solution.lines(), solved_atoms)
        verified = entry_ok and reachability_ok and horn_ok and arc_monotonic_ok
        reason = ""
        if not entry_ok:
            reason = "entry point deleted"
        elif not reachability_ok:
            reason = f"dangling reference after DCE: {dangling_edges[0]}"
        elif not horn_ok:
            reason = "error-effect Horn clause violated by Stage 5 solution"
        elif not arc_monotonic_ok:
            reason = f"ARC monotonicity violated: {arc_violations[0]}"
        return OptValidationReport(
            name=name,
            verified=verified,
            solver=solver_used,
            entry_ok=entry_ok,
            reachability_ok=reachability_ok,
            horn_clauses_ok=horn_ok,
            arc_monotonic_ok=arc_monotonic_ok,
            clause_count=len(post_clauses),
            smtlib=smtlib,
            reason=reason,
        )

    def _encode_smtlib(
        self,
        *,
        name: str,
        entries_before: list[str],
        defined_after: set[str],
        dangling_edges: list[tuple[str, str]],
        arc_violations: list[str],
        post_clauses: tuple[ErrorClause, ...],
        solved_atoms: set[str],
        post_lines: tuple[str, ...],
        emitted_lines: set[str],
    ) -> str:
        atoms: set[str] = set(solved_atoms) | set(post_lines) | set(emitted_lines)
        for c in post_clauses:
            for a in (c.head, c.first, c.second):
                if a not in ("0", "1"):
                    atoms.add(a)

        lines = [f"; Stage 5 Translation Validation VC: {name}", "(set-logic QF_UF)"]
        for atom in sorted(atoms):
            lines.append(f"(declare-const {self._smt_atom(atom)} Bool)")
            val = "true" if atom in solved_atoms else "false"
            lines.append(f"(assert (= {self._smt_atom(atom)} {val}))")

        obligations: list[str] = []
        for entry in entries_before:
            obligations.append("true" if entry in defined_after else "false")
        if dangling_edges:
            obligations.append("false")
        if arc_violations:
            obligations.append("false")

        def lit(atom: str) -> str:
            if atom == "1":
                return "true"
            if atom == "0":
                return "false"
            return self._smt_atom(atom)

        for c in post_clauses:
            obligations.append(f"(=> (and {lit(c.first)} {lit(c.second)}) {lit(c.head)})")
        for atom in post_lines:
            obligations.append("true" if atom in emitted_lines else "false")

        conj = "true" if not obligations else f"(and {' '.join(obligations)})"
        lines.append(f"(assert (not {conj}))")
        lines.append("(check-sat)")
        return "\n".join(lines) + "\n"

    def _check_smt(
        self,
        smtlib: str,
        post_clauses: tuple[ErrorClause, ...],
        solved_atoms: set[str],
        post_lines: tuple[str, ...],
        emitted_lines: set[str],
    ) -> tuple[bool, str]:
        if self._z3:
            proc = subprocess.run([self._z3, "-in"], input=smtlib, capture_output=True, text=True, timeout=30)
            first = proc.stdout.strip().splitlines()[0] if proc.stdout.strip() else "unknown"
            return first == "unsat", "z3"

        def holds(atom: str) -> bool:
            if atom == "1":
                return True
            if atom == "0":
                return False
            return atom in solved_atoms

        for c in post_clauses:
            if holds(c.first) and holds(c.second) and not holds(c.head):
                return False, "horn-smt"
        for atom in post_lines:
            if atom not in emitted_lines:
                return False, "horn-smt"
        return True, "horn-smt"

    def validate_btrc_source(self, name: str, source: str) -> OptValidationReport:
        compiler = Compiler()
        ir_result = compiler.compile(
            source,
            f"{name}.btrc",
            CompilerOptions(output=CompilerOutput.IR, use_cache=False, verify_opt=True),
        )
        if not ir_result.successful or ir_result.ir_module is None:
            raise RuntimeError(f"failed to lower {name}: {ir_result.failure}")
        before = copy.deepcopy(ir_result.ir_module)

        opt_result = compiler.compile(
            source,
            f"{name}.btrc",
            CompilerOptions(output=CompilerOutput.OPTIMIZED_IR, use_cache=False, verify_opt=True),
        )
        if not opt_result.successful or opt_result.ir_module is None:
            raise RuntimeError(f"failed to optimize {name}: {opt_result.failure}")
        return self.validate_modules(name, before, opt_result.ir_module)

    def run_negative_mutation_self_test(self) -> bool:
        """Prove that unsound Stage 5 mutations are rejected by both validators."""
        source = """
        int risky(int x) {
            if (x < 0) { throw "neg"; }
            return x + 1;
        }
        int main() {
            try { return risky(-1); } catch (string e) { return 0; }
        }
        """
        compiler = Compiler()
        ir_res = compiler.compile(
            source,
            "mutation_test.btrc",
            CompilerOptions(output=CompilerOutput.IR, use_cache=False),
        )
        assert ir_res.successful and ir_res.ir_module is not None
        before = copy.deepcopy(ir_res.ir_module)
        after = copy.deepcopy(ir_res.ir_module)
        IROptimizer(after, dce=True, runtime_catalog=self._catalog).optimize()

        # Mutate 1: Drop solved error_effects (`T:risky` missing -> unsound guard elision).
        corrupted = copy.deepcopy(after)
        corrupted.error_effects = ()
        report = self.validate_modules("mutated_error_effects", before, corrupted)
        if report.verified:
            return False

        validator = Stage5TranslationValidator()
        validator.capture_before(before)
        caught = False
        try:
            validator.verify_after(corrupted, self._catalog)
        except CodegenError:
            caught = True
        return caught


BUILTIN_PROGRAMS: dict[str, str] = {
    "throwing_and_catching": """
int leaf(int x) {
    if (x == 0) { throw "zero"; }
    return 100 / x;
}
int wrapper(int x) { return leaf(x) + 1; }
int dead_thrower() { throw "unused"; }
int main() {
    try {
        int v = wrapper(5);
        return v == 21 ? 0 : 1;
    } catch (string err) {
        return 1;
    }
}
""",
    "realtime_and_nothrow": """
@realtime @nothrow int accumulate(int n) {
    int total = 0;
    for (int i = 0; i < n; i++) { total += i; }
    return total;
}
int main() { return accumulate(10) == 45 ? 0 : 1; }
""",
    "arc_elision_and_dce": """
class Box {
    public int value;
    public Box(int value) { self.value = value; }
}
int deadHelper() { return 999; }
int readBox(Box b) { return b.value; }
int main() {
    Box b = Box(42);
    return readBox(b) == 42 ? 0 : 1;
}
""",
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate Stage 5 optimization soundness via SMT.")
    parser.add_argument("--self-test", action="store_true", help="Also verify negative mutation detection")
    parser.add_argument("--emit-smtlib", type=Path, default=None, help="Optional directory to write .smt2 files")
    parser.add_argument("--json", type=Path, default=None, help="Optional JSON report path")
    args = parser.parse_args(argv)

    validator = Stage5SmtValidator()
    reports: list[OptValidationReport] = []
    for name, source in BUILTIN_PROGRAMS.items():
        report = validator.validate_btrc_source(name, source)
        reports.append(report)
        status = "VERIFIED" if report.verified else f"FAILED ({report.reason})"
        print(
            f"[smt-opt] {report.name}: {status} (clauses={report.clause_count}, solver={report.solver})",
            flush=True,
        )
        if args.emit_smtlib is not None:
            args.emit_smtlib.mkdir(parents=True, exist_ok=True)
            (args.emit_smtlib / f"{report.name}.smt2").write_text(report.smtlib, encoding="utf-8")

    mutation_ok = True
    if args.self_test:
        mutation_ok = validator.run_negative_mutation_self_test()
        print(f"[smt-opt] negative_mutation_detection: {'OK' if mutation_ok else 'FAILED'}", flush=True)

    all_ok = all(r.verified for r in reports) and mutation_ok
    if args.json is not None:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(
            json.dumps(
                {
                    "schema": "btrc.smt-opt.v1",
                    "all_verified": all_ok,
                    "mutation_self_test": mutation_ok,
                    "checks": [
                        {
                            "name": r.name,
                            "verified": r.verified,
                            "solver": r.solver,
                            "clause_count": r.clause_count,
                            "reason": r.reason,
                        }
                        for r in reports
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
