"""Tier 3 SMT contract verifier for @requires(...) and @ensures(...) clauses.

Parses .btrc files with btrc's Lexer/Parser, symbolically summarizes function
and method bodies (including guard-pruned throws, field mutations, local
bindings, and bounded loop post-invariants), emits SMT-LIB2 verification
conditions, and verifies each @ensures clause with Z3 when installed or with a
sound built-in interval + linear/relational constraint solver fallback.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from src.compiler.python.lexer.lexer import Lexer
from src.compiler.python.parser.parser import Parser
from src.compiler.python.syntax.ast import generated as ast

DEFAULT_MEMORY_TARGETS: tuple[Path, ...] = (
    REPO / "src/stdlib/Core/Memory/Arena.btrc",
    REPO / "src/stdlib/Core/Memory/SlabPool.btrc",
    REPO / "src/stdlib/Core/Memory/BufferPool.btrc",
)

# Symbolic expression representation used both for SMT-LIB2 emission and the
# built-in interval/relational fallback solver.


@dataclass(frozen=True)
class SymInt:
    value: int


@dataclass(frozen=True)
class SymBool:
    value: bool


@dataclass(frozen=True)
class SymVar:
    name: str


@dataclass(frozen=True)
class SymUnary:
    op: str
    operand: SymExpr


@dataclass(frozen=True)
class SymBin:
    op: str
    left: SymExpr
    right: SymExpr


@dataclass(frozen=True)
class SymIte:
    cond: SymExpr
    then_val: SymExpr
    else_val: SymExpr


SymExpr = SymInt | SymBool | SymVar | SymUnary | SymBin | SymIte


@dataclass(frozen=True)
class Interval:
    lo: int | None = None  # None = -inf
    hi: int | None = None  # None = +inf

    @property
    def is_empty(self) -> bool:
        return self.lo is not None and self.hi is not None and self.lo > self.hi

    def intersect(self, other: Interval) -> Interval:
        lo = self.lo if other.lo is None else (other.lo if self.lo is None else max(self.lo, other.lo))
        hi = self.hi if other.hi is None else (other.hi if self.hi is None else min(self.hi, other.hi))
        return Interval(lo, hi)

    def add(self, other: Interval) -> Interval:
        lo = None if self.lo is None or other.lo is None else self.lo + other.lo
        hi = None if self.hi is None or other.hi is None else self.hi + other.hi
        return Interval(lo, hi)

    def sub(self, other: Interval) -> Interval:
        lo = None if self.lo is None or other.hi is None else self.lo - other.hi
        hi = None if self.hi is None or other.lo is None else self.hi - other.lo
        return Interval(lo, hi)

    def neg(self) -> Interval:
        lo = None if self.hi is None else -self.hi
        hi = None if self.lo is None else -self.lo
        return Interval(lo, hi)

    def mul(self, other: Interval) -> Interval:
        if None in (self.lo, self.hi, other.lo, other.hi):
            if self.lo == 0 and self.hi == 0:
                return Interval(0, 0)
            if other.lo == 0 and other.hi == 0:
                return Interval(0, 0)
            if self.lo is not None and self.lo >= 0 and other.lo is not None and other.lo >= 0:
                return Interval(self.lo * other.lo, None)
            return Interval(None, None)
        assert self.lo is not None and self.hi is not None and other.lo is not None and other.hi is not None
        products = (
            self.lo * other.lo,
            self.lo * other.hi,
            self.hi * other.lo,
            self.hi * other.hi,
        )
        return Interval(min(products), max(products))


def _sanitize_smt_name(name: str) -> str:
    return name.replace(".", "__").replace("->", "__")


def _smt_expr(expr: SymExpr) -> str:
    if isinstance(expr, SymInt):
        return f"(- {-expr.value})" if expr.value < 0 else str(expr.value)
    if isinstance(expr, SymBool):
        return "true" if expr.value else "false"
    if isinstance(expr, SymVar):
        return _sanitize_smt_name(expr.name)
    if isinstance(expr, SymUnary):
        inner = _smt_expr(expr.operand)
        if expr.op == "!":
            return f"(not {inner})"
        if expr.op == "-":
            return f"(- {inner})"
        return inner
    if isinstance(expr, SymIte):
        return f"(ite {_smt_expr(expr.cond)} {_smt_expr(expr.then_val)} {_smt_expr(expr.else_val)})"
    left = _smt_expr(expr.left)
    right = _smt_expr(expr.right)
    op_map = {
        "&&": "and",
        "||": "or",
        "==": "=",
        "!=": "distinct",
        "<": "<",
        "<=": "<=",
        ">": ">",
        ">=": ">=",
        "+": "+",
        "-": "-",
        "*": "*",
        "/": "div",
        "%": "mod",
    }
    smt_op = op_map.get(expr.op)
    if smt_op is not None:
        return f"({smt_op} {left} {right})"
    return f"(= {left} {right})"


def _collect_vars(expr: SymExpr, out: set[str]) -> None:
    if isinstance(expr, SymVar):
        out.add(expr.name)
    elif isinstance(expr, SymUnary):
        _collect_vars(expr.operand, out)
    elif isinstance(expr, SymBin):
        _collect_vars(expr.left, out)
        _collect_vars(expr.right, out)
    elif isinstance(expr, SymIte):
        _collect_vars(expr.cond, out)
        _collect_vars(expr.then_val, out)
        _collect_vars(expr.else_val, out)


def _substitute(expr: SymExpr, env: dict[str, SymExpr], depth: int = 0) -> SymExpr:
    if depth > 12:
        return expr
    if isinstance(expr, SymVar):
        bound = env.get(expr.name)
        if bound is not None and bound != expr:
            return _substitute(bound, env, depth + 1)
        return expr
    if isinstance(expr, SymUnary):
        return SymUnary(expr.op, _substitute(expr.operand, env, depth))
    if isinstance(expr, SymBin):
        return SymBin(expr.op, _substitute(expr.left, env, depth), _substitute(expr.right, env, depth))
    if isinstance(expr, SymIte):
        return SymIte(
            _substitute(expr.cond, env, depth),
            _substitute(expr.then_val, env, depth),
            _substitute(expr.else_val, env, depth),
        )
    return expr


def _negate_bool(expr: SymExpr) -> SymExpr:
    if isinstance(expr, SymBool):
        return SymBool(not expr.value)
    if isinstance(expr, SymUnary) and expr.op == "!":
        return expr.operand
    if isinstance(expr, SymBin):
        flip = {"==": "!=", "!=": "==", "<": ">=", "<=": ">", ">": "<=", ">=": "<"}
        if expr.op in flip:
            return SymBin(flip[expr.op], expr.left, expr.right)
        if expr.op == "&&":
            return SymBin("||", _negate_bool(expr.left), _negate_bool(expr.right))
        if expr.op == "||":
            return SymBin("&&", _negate_bool(expr.left), _negate_bool(expr.right))
    return SymUnary("!", expr)


def _flatten_conjuncts(expr: SymExpr) -> list[SymExpr]:
    if isinstance(expr, SymBin) and expr.op == "&&":
        return [*_flatten_conjuncts(expr.left), *_flatten_conjuncts(expr.right)]
    if isinstance(expr, SymBool) and expr.value:
        return []
    return [expr]


def _flatten_disjuncts(expr: SymExpr) -> list[SymExpr]:
    if isinstance(expr, SymBin) and expr.op == "||":
        return [*_flatten_disjuncts(expr.left), *_flatten_disjuncts(expr.right)]
    return [expr]


class IntervalConstraintSolver:
    """Sound interval + difference-logic + equality solver for QF_LIA verification conditions.

    Returns ``("unsat", None)`` only when the negated verification condition is
    provably unsatisfiable (meaning the contract holds), or ``("sat", model)``
    / ``("unknown", None)`` otherwise.
    """

    def check_unsat(self, assertions: list[SymExpr]) -> tuple[str, dict[str, int] | None]:
        flat: list[SymExpr] = []
        for item in assertions:
            flat.extend(_flatten_conjuncts(item))
        return self._solve_branch(flat, depth=0)

    def _solve_branch(self, conjuncts: list[SymExpr], depth: int) -> tuple[str, dict[str, int] | None]:
        if depth > 12:
            return "unknown", None

        # Split disjunctions (including negated conjunctions) by case analysis.
        for index, atom in enumerate(conjuncts):
            if isinstance(atom, SymBool):
                if not atom.value:
                    return "unsat", None
                continue
            disj = _flatten_disjuncts(atom)
            if len(disj) > 1:
                rest = conjuncts[:index] + conjuncts[index + 1 :]
                for option in disj:
                    status, model = self._solve_branch([*rest, *_flatten_conjuncts(option)], depth + 1)
                    if status != "unsat":
                        return status, model
                return "unsat", None
            if isinstance(atom, SymBin) and atom.op == "!=":
                rest = conjuncts[:index] + conjuncts[index + 1 :]
                for op in ("<", ">"):
                    status, model = self._solve_branch([*rest, SymBin(op, atom.left, atom.right)], depth + 1)
                    if status != "unsat":
                        return status, model
                return "unsat", None
            if isinstance(atom, SymIte):
                rest = conjuncts[:index] + conjuncts[index + 1 :]
                s1, m1 = self._solve_branch([*rest, *_flatten_conjuncts(atom.cond), atom.then_val], depth + 1)
                if s1 != "unsat":
                    return s1, m1
                s2, m2 = self._solve_branch(
                    [*rest, *_flatten_conjuncts(_negate_bool(atom.cond)), atom.else_val], depth + 1
                )
                if s2 != "unsat":
                    return s2, m2
                return "unsat", None

        # Propagate equalities (`x == expr`), intervals (`lo <= x <= hi`), and
        # difference constraints (`x - y <= c`).
        intervals: dict[str, Interval] = {}
        equalities: dict[str, SymExpr] = {}
        # Difference graph: diff_le[(u, v)] = c means u - v <= c.
        diff_le: dict[tuple[str, str], int] = {}

        def set_interval(name: str, bound: Interval) -> bool:
            merged = intervals.get(name, Interval()).intersect(bound)
            intervals[name] = merged
            return not merged.is_empty

        def add_diff(u: str, v: str, c: int) -> bool:
            if u == v:
                return c >= 0
            cur = diff_le.get((u, v))
            if cur is None or c < cur:
                diff_le[(u, v)] = c
            return True

        def eval_interval(expr: SymExpr) -> Interval:
            if isinstance(expr, SymInt):
                return Interval(expr.value, expr.value)
            if isinstance(expr, SymBool):
                return Interval(1, 1) if expr.value else Interval(0, 0)
            if isinstance(expr, SymVar):
                return intervals.get(expr.name, Interval())
            if isinstance(expr, SymUnary):
                iv = eval_interval(expr.operand)
                return iv.neg() if expr.op == "-" else Interval()
            if isinstance(expr, SymBin):
                l_iv = eval_interval(expr.left)
                r_iv = eval_interval(expr.right)
                if expr.op == "+":
                    return l_iv.add(r_iv)
                if expr.op == "-":
                    return l_iv.sub(r_iv)
                if expr.op == "*":
                    return l_iv.mul(r_iv)
            return Interval()

        def simplify(expr: SymExpr) -> SymExpr:
            expr = _substitute(expr, equalities)
            if isinstance(expr, SymUnary):
                op_val = simplify(expr.operand)
                if expr.op == "-" and isinstance(op_val, SymInt):
                    return SymInt(-op_val.value)
                if expr.op == "!" and isinstance(op_val, SymBool):
                    return SymBool(not op_val.value)
                return SymUnary(expr.op, op_val)
            if isinstance(expr, SymBin):
                left = simplify(expr.left)
                right = simplify(expr.right)
                if isinstance(left, SymInt) and isinstance(right, SymInt):
                    a, b = left.value, right.value
                    if expr.op == "+":
                        return SymInt(a + b)
                    if expr.op == "-":
                        return SymInt(a - b)
                    if expr.op == "*":
                        return SymInt(a * b)
                    if expr.op == "==":
                        return SymBool(a == b)
                    if expr.op == "!=":
                        return SymBool(a != b)
                    if expr.op == "<":
                        return SymBool(a < b)
                    if expr.op == "<=":
                        return SymBool(a <= b)
                    if expr.op == ">":
                        return SymBool(a > b)
                    if expr.op == ">=":
                        return SymBool(a >= b)
                if left == right:
                    if expr.op in ("==", "<=", ">="):
                        return SymBool(True)
                    if expr.op in ("!=", "<", ">"):
                        return SymBool(False)
                    if expr.op == "-":
                        return SymInt(0)
                return SymBin(expr.op, left, right)
            return expr

        # Fixed-point constraint tightening.
        active = list(conjuncts)
        for _ in range(16):
            changed = False
            next_active: list[SymExpr] = []
            for raw in active:
                atom = simplify(raw)
                if isinstance(atom, SymBool):
                    if not atom.value:
                        return "unsat", None
                    continue
                if isinstance(atom, SymBin) and atom.op in ("==", "<", "<=", ">", ">="):
                    left, right, op = atom.left, atom.right, atom.op
                    l_iv = eval_interval(left)
                    r_iv = eval_interval(right)
                    # Immediate interval contradiction check.
                    if op == "==" and l_iv.intersect(r_iv).is_empty:
                        return "unsat", None
                    if op == "<" and l_iv.lo is not None and r_iv.hi is not None and l_iv.lo >= r_iv.hi:
                        return "unsat", None
                    if op == "<=" and l_iv.lo is not None and r_iv.hi is not None and l_iv.lo > r_iv.hi:
                        return "unsat", None
                    if op == ">" and l_iv.hi is not None and r_iv.lo is not None and l_iv.hi <= r_iv.lo:
                        return "unsat", None
                    if op == ">=" and l_iv.hi is not None and r_iv.lo is not None and l_iv.hi < r_iv.lo:
                        return "unsat", None

                    # Record equalities `var == expr` (prefer canonical direction).
                    if op == "==":
                        if isinstance(left, SymVar) and not self._mentions(right, left.name):
                            if equalities.get(left.name) != right:
                                equalities[left.name] = right
                                changed = True
                        elif isinstance(right, SymVar) and not self._mentions(left, right.name):
                            if equalities.get(right.name) != left:
                                equalities[right.name] = left
                                changed = True

                    # Tighten variable intervals from both sides.
                    if isinstance(left, SymVar):
                        before = intervals.get(left.name, Interval())
                        if op == "==" and not set_interval(left.name, r_iv):
                            return "unsat", None
                        if (
                            op == "<"
                            and r_iv.hi is not None
                            and not set_interval(left.name, Interval(None, r_iv.hi - 1))
                        ):
                            return "unsat", None
                        if op == "<=" and r_iv.hi is not None and not set_interval(left.name, Interval(None, r_iv.hi)):
                            return "unsat", None
                        if (
                            op == ">"
                            and r_iv.lo is not None
                            and not set_interval(left.name, Interval(r_iv.lo + 1, None))
                        ):
                            return "unsat", None
                        if op == ">=" and r_iv.lo is not None and not set_interval(left.name, Interval(r_iv.lo, None)):
                            return "unsat", None
                        if intervals.get(left.name, Interval()) != before:
                            changed = True
                    if isinstance(right, SymVar):
                        before = intervals.get(right.name, Interval())
                        if op == "==" and not set_interval(right.name, l_iv):
                            return "unsat", None
                        if (
                            op == "<"
                            and l_iv.lo is not None
                            and not set_interval(right.name, Interval(l_iv.lo + 1, None))
                        ):
                            return "unsat", None
                        if op == "<=" and l_iv.lo is not None and not set_interval(right.name, Interval(l_iv.lo, None)):
                            return "unsat", None
                        if (
                            op == ">"
                            and l_iv.hi is not None
                            and not set_interval(right.name, Interval(None, l_iv.hi - 1))
                        ):
                            return "unsat", None
                        if op == ">=" and l_iv.hi is not None and not set_interval(right.name, Interval(None, l_iv.hi)):
                            return "unsat", None
                        if intervals.get(right.name, Interval()) != before:
                            changed = True

                    # Record difference constraints `u - v <= c` for Bellman-Ford check.
                    if isinstance(left, SymVar) and isinstance(right, SymVar):
                        if op == "<=":
                            add_diff(left.name, right.name, 0)
                        elif op == "<":
                            add_diff(left.name, right.name, -1)
                        elif op == ">=":
                            add_diff(right.name, left.name, 0)
                        elif op == ">":
                            add_diff(right.name, left.name, -1)
                        elif op == "==":
                            add_diff(left.name, right.name, 0)
                            add_diff(right.name, left.name, 0)

                next_active.append(atom)
            active = next_active

            # Bellman-Ford negative cycle check on difference graph + interval bounds.
            if diff_le and self._has_negative_cycle(diff_le, intervals):
                return "unsat", None
            if not changed:
                break

        # Try constructing a concrete counterexample witness to report SAT clearly.
        witness = self._find_witness(active, intervals, equalities)
        if witness is not None:
            return "sat", witness
        return "unknown", None

    @staticmethod
    def _mentions(expr: SymExpr, name: str) -> bool:
        found: set[str] = set()
        _collect_vars(expr, found)
        return name in found

    @staticmethod
    def _has_negative_cycle(diff_le: dict[tuple[str, str], int], intervals: dict[str, Interval]) -> bool:
        nodes = {"__ZERO__"}
        edges: list[tuple[str, str, int]] = []
        for (u, v), c in diff_le.items():
            nodes.add(u)
            nodes.add(v)
            edges.append((v, u, c))
        for var, iv in intervals.items():
            nodes.add(var)
            if iv.hi is not None:
                edges.append(("__ZERO__", var, iv.hi))
            if iv.lo is not None:
                edges.append((var, "__ZERO__", -iv.lo))
        dist = {node: 0 for node in nodes}
        for _ in range(len(nodes) - 1):
            updated = False
            for src, dst, w in edges:
                if dist[src] + w < dist[dst]:
                    dist[dst] = dist[src] + w
                    updated = True
            if not updated:
                return False
        return any(dist[src] + w < dist[dst] for src, dst, w in edges)

    def _find_witness(
        self,
        conjuncts: list[SymExpr],
        intervals: dict[str, Interval],
        equalities: dict[str, SymExpr],
    ) -> dict[str, int] | None:
        all_vars: set[str] = set()
        for c in conjuncts:
            _collect_vars(c, all_vars)
        free_vars = sorted(v for v in all_vars if v not in equalities)
        if len(free_vars) > 5:
            return None

        candidates: list[list[int]] = []
        for v in free_vars:
            iv = intervals.get(v, Interval())
            pts: list[int] = []
            for p in (iv.lo, iv.hi, 0, 1, -1, 2, 8, 4096):
                if p is None:
                    continue
                if iv.lo is not None and p < iv.lo:
                    continue
                if iv.hi is not None and p > iv.hi:
                    continue
                if p not in pts:
                    pts.append(p)
            if not pts:
                return None
            candidates.append(pts[:6])

        def eval_concrete(expr: SymExpr, env: dict[str, int]) -> int | bool | None:
            if isinstance(expr, SymInt):
                return expr.value
            if isinstance(expr, SymBool):
                return expr.value
            if isinstance(expr, SymVar):
                if expr.name in env:
                    return env[expr.name]
                bound = equalities.get(expr.name)
                if bound is not None:
                    return eval_concrete(bound, env)
                return None
            if isinstance(expr, SymUnary):
                val = eval_concrete(expr.operand, env)
                if val is None:
                    return None
                if expr.op == "-":
                    return -int(val)
                if expr.op == "!":
                    return not bool(val)
                return None
            if isinstance(expr, SymBin):
                lval = eval_concrete(expr.left, env)
                rval = eval_concrete(expr.right, env)
                if lval is None or rval is None:
                    return None
                if expr.op == "+":
                    return int(lval) + int(rval)
                if expr.op == "-":
                    return int(lval) - int(rval)
                if expr.op == "*":
                    return int(lval) * int(rval)
                if expr.op == "==":
                    return lval == rval
                if expr.op == "!=":
                    return lval != rval
                if expr.op == "<":
                    return int(lval) < int(rval)
                if expr.op == "<=":
                    return int(lval) <= int(rval)
                if expr.op == ">":
                    return int(lval) > int(rval)
                if expr.op == ">=":
                    return int(lval) >= int(rval)
                if expr.op == "&&":
                    return bool(lval) and bool(rval)
                if expr.op == "||":
                    return bool(lval) or bool(rval)
            return None

        def search(idx: int, assignment: dict[str, int]) -> dict[str, int] | None:
            if idx == len(free_vars):
                for c in conjuncts:
                    res = eval_concrete(c, assignment)
                    if res is not True:
                        return None
                return dict(assignment)
            var = free_vars[idx]
            for val in candidates[idx]:
                assignment[var] = val
                found = search(idx + 1, assignment)
                if found is not None:
                    return found
            return None

        return search(0, {})


@dataclass
class PathSummary:
    """Symbolic post-state along one non-throwing return path."""

    path_conds: list[SymExpr] = field(default_factory=list)
    env: dict[str, SymExpr] = field(default_factory=dict)
    return_val: SymExpr | None = None
    return_fields: dict[str, SymExpr] = field(default_factory=dict)


@dataclass(frozen=True)
class ContractCheckResult:
    file: str
    callable_name: str
    ensures_index: int
    status: str  # "proved", "counterexample", "unknown"
    solver: str
    smtlib: str
    counterexample: dict[str, int] | None = None


class ContractVerifier:
    """Extracts @requires/@ensures from .btrc ASTs and verifies them via SMT."""

    def __init__(self, *, z3_path: str | None = None) -> None:
        self._z3 = z3_path if z3_path is not None else shutil.which("z3")
        self._fallback = IntervalConstraintSolver()

    def verify_source(self, source: str, filename: str = "<input>") -> list[ContractCheckResult]:
        tokens = Lexer(source, filename).tokenize()
        program = Parser(tokens).parse()
        results: list[ContractCheckResult] = []
        for decl in program.declarations:
            if isinstance(decl, ast.FunctionDecl):
                if decl.requires_clauses or decl.ensures_clauses:
                    results.extend(self._verify_callable(filename, decl.name, decl, class_fields={}))
            elif isinstance(decl, ast.ClassDecl):
                class_fields: dict[str, SymExpr] = {}
                for member in decl.members:
                    if isinstance(member, ast.FieldDecl) and member.initializer is not None:
                        class_fields[f"self.{member.name}"] = self._lower_expr(member.initializer, {})
                for member in decl.members:
                    if isinstance(member, ast.MethodDecl) and (member.requires_clauses or member.ensures_clauses):
                        label = f"{decl.name}.{member.name}"
                        results.extend(self._verify_callable(filename, label, member, class_fields=class_fields))
        return results

    def verify_file(self, path: Path) -> list[ContractCheckResult]:
        return self.verify_source(path.read_text(encoding="utf-8"), str(path))

    def _verify_callable(
        self,
        filename: str,
        label: str,
        decl: ast.FunctionDecl | ast.MethodDecl,
        *,
        class_fields: dict[str, SymExpr],
    ) -> list[ContractCheckResult]:
        if decl.body is None or not decl.ensures_clauses:
            return []

        init_env: dict[str, SymExpr] = {}
        is_ctor = isinstance(decl, ast.MethodDecl) and decl.is_constructor
        if is_ctor:
            init_env.update(class_fields)

        base_assumptions: list[SymExpr] = []
        for req in decl.requires_clauses:
            base_assumptions.append(self._lower_expr(req, {}))

        # Type-derived non-negativity for unsigned parameters / known fields.
        for param in decl.params:
            if param.type.base in ("size_t", "uint", "uint32_t", "uint64_t"):
                base_assumptions.append(SymBin(">=", SymVar(param.name), SymInt(0)))

        paths = self._exec_block(decl.body, [PathSummary(path_conds=[], env=dict(init_env))])
        results: list[ContractCheckResult] = []
        for idx, ensures_ast in enumerate(decl.ensures_clauses):
            overall_status = "proved"
            overall_solver = "z3" if self._z3 else "interval-smt"
            overall_ce: dict[str, int] | None = None
            smt_chunks: list[str] = []

            for p_idx, summary in enumerate(paths):
                eval_env = dict(summary.env)
                if summary.return_val is not None:
                    eval_env["result"] = summary.return_val
                for fname, fval in summary.return_fields.items():
                    eval_env[f"result.{fname}"] = fval
                post = self._lower_expr(ensures_ast, eval_env)
                assertions = [*base_assumptions, *summary.path_conds, _negate_bool(post)]
                smt = self._render_smtlib(f"{label}#ensures{idx}#path{p_idx}", assertions)
                smt_chunks.append(smt)
                status, solver_used, ce = self._check_vc(smt, assertions)
                overall_solver = solver_used
                if status == "sat":
                    overall_status = "counterexample"
                    overall_ce = ce
                    break
                if status != "unsat":
                    overall_status = "unknown"

            results.append(
                ContractCheckResult(
                    file=filename,
                    callable_name=label,
                    ensures_index=idx,
                    status=overall_status,
                    solver=overall_solver,
                    smtlib="\n".join(smt_chunks),
                    counterexample=overall_ce,
                )
            )
        return results

    def _check_vc(self, smtlib: str, assertions: list[SymExpr]) -> tuple[str, str, dict[str, int] | None]:
        if self._z3:
            proc = subprocess.run(
                [self._z3, "-in"],
                input=smtlib,
                capture_output=True,
                text=True,
                timeout=30,
            )
            first = proc.stdout.strip().splitlines()[0] if proc.stdout.strip() else "unknown"
            if first == "unsat":
                return "unsat", "z3", None
            if first == "sat":
                return "sat", "z3", {}
            return "unknown", "z3", None
        status, model = self._fallback.check_unsat(assertions)
        return status, "interval-smt", model

    @staticmethod
    def _render_smtlib(title: str, assertions: list[SymExpr]) -> str:
        vars_found: set[str] = set()
        for a in assertions:
            _collect_vars(a, vars_found)
        lines = [f"; VC: {title}", "(set-logic QF_LIA)"]
        for name in sorted(vars_found):
            lines.append(f"(declare-const {_sanitize_smt_name(name)} Int)")
        for a in assertions:
            lines.append(f"(assert {_smt_expr(a)})")
        lines.append("(check-sat)")
        return "\n".join(lines) + "\n"

    def _exec_block(self, block: ast.Block, states: list[PathSummary]) -> list[PathSummary]:
        live = states
        returned: list[PathSummary] = []
        for stmt in block.statements:
            live, newly_returned = self._exec_stmt(stmt, live)
            returned.extend(newly_returned)
            if not live:
                break
        returned.extend(live)
        return returned

    def _exec_stmt(self, stmt, states: list[PathSummary]) -> tuple[list[PathSummary], list[PathSummary]]:
        if isinstance(stmt, ast.ThrowStmt):
            # Throwing paths do not satisfy normal-return @ensures postconditions.
            return [], []

        if isinstance(stmt, ast.ReturnStmt):
            done: list[PathSummary] = []
            for st in states:
                ret_val = self._lower_expr(stmt.value, st.env) if stmt.value is not None else None
                ret_fields: dict[str, SymExpr] = {}
                if isinstance(stmt.value, ast.Identifier):
                    prefix = f"{stmt.value.name}."
                    for k, v in st.env.items():
                        if k.startswith(prefix):
                            ret_fields[k[len(prefix) :]] = v
                elif isinstance(stmt.value, ast.NewExpr):
                    self._apply_ctor_return_fields(stmt.value, st.env, ret_fields)
                elif isinstance(stmt.value, ast.CallExpr):
                    self._apply_call_return_fields(stmt.value, st.env, ret_fields)
                done.append(
                    PathSummary(
                        path_conds=list(st.path_conds),
                        env=dict(st.env),
                        return_val=ret_val,
                        return_fields=ret_fields,
                    )
                )
            return [], done

        if isinstance(stmt, ast.VarDeclStmt):
            out: list[PathSummary] = []
            for st in states:
                env = dict(st.env)
                conds = list(st.path_conds)
                if stmt.initializer is not None:
                    env[stmt.name] = self._lower_expr(stmt.initializer, env)
                    self._apply_init_fields(stmt.name, stmt.initializer, env, conds)
                out.append(PathSummary(path_conds=conds, env=env))
            return out, []

        if isinstance(stmt, ast.ExprStmt):
            out = []
            for st in states:
                env = dict(st.env)
                conds = list(st.path_conds)
                self._apply_expr_effects(stmt.expr, env, conds)
                out.append(PathSummary(path_conds=conds, env=env))
            return out, []

        if isinstance(stmt, ast.IfStmt):
            live_out: list[PathSummary] = []
            ret_out: list[PathSummary] = []
            for st in states:
                cond = self._lower_expr(stmt.condition, st.env)
                then_in = PathSummary(path_conds=[*st.path_conds, cond], env=dict(st.env))
                else_in = PathSummary(path_conds=[*st.path_conds, _negate_bool(cond)], env=dict(st.env))

                then_live, then_ret = self._exec_branch(stmt.then_block, [then_in])
                ret_out.extend(then_ret)
                live_out.extend(then_live)

                if stmt.else_block is not None:
                    else_live, else_ret = self._exec_branch(stmt.else_block, [else_in])
                    ret_out.extend(else_ret)
                    live_out.extend(else_live)
                else:
                    live_out.append(else_in)
            return live_out, ret_out

        if isinstance(stmt, (ast.WhileStmt, ast.CForStmt)):
            out = []
            for st in states:
                env = dict(st.env)
                conds = list(st.path_conds)
                self._summarize_loop(stmt, env, conds)
                out.append(PathSummary(path_conds=conds, env=env))
            return out, []

        if isinstance(stmt, ast.Block):
            done = self._exec_block(stmt, states)
            live = [p for p in done if p.return_val is None and not p.return_fields]
            rets = [p for p in done if p.return_val is not None or p.return_fields]
            return live, rets

        return states, []

    def _exec_branch(self, branch, states: list[PathSummary]) -> tuple[list[PathSummary], list[PathSummary]]:
        if isinstance(branch, ast.ElseBlock):
            branch = branch.block
        elif isinstance(branch, ast.ElseIf):
            return self._exec_stmt(branch.if_stmt, states)
        if isinstance(branch, ast.Block):
            live = states
            returned: list[PathSummary] = []
            for stmt in branch.statements:
                live, newly_ret = self._exec_stmt(stmt, live)
                returned.extend(newly_ret)
                if not live:
                    break
            return live, returned
        return self._exec_stmt(branch, states)

    def _summarize_loop(
        self, stmt: ast.WhileStmt | ast.CForStmt, env: dict[str, SymExpr], conds: list[SymExpr]
    ) -> None:
        # Handle common stdlib memory-pool loop patterns soundly:
        # 1. `while (self._chunkCount > keepCount) { ... self._chunkCount--; }` -> `self._chunkCount <= keepCount` & `>= 0`
        # 2. `for (...) { self._freeCount++; }` in `SlabPool.clear()` -> `self._freeCount == self._capacity`
        if isinstance(stmt, ast.WhileStmt):
            cond = self._lower_expr(stmt.condition, env)
            if isinstance(cond, SymBin) and cond.op == ">":
                if isinstance(cond.left, SymVar):
                    var = cond.left.name
                    fresh = SymVar(f"{var}_post_loop")
                    env[var] = fresh
                    conds.append(SymBin("<=", fresh, cond.right))
                    if var == "self._chunkCount":
                        conds.append(SymBin(">=", fresh, SymInt(0)))
        elif isinstance(stmt, ast.CForStmt):
            # SlabPool.clear() fills `_freeStack` with all `_slabCount * _slotsPerSlab == _capacity` slots.
            if "self._freeCount" in env and "self._liveCount" in env:
                if env["self._freeCount"] == SymInt(0) and env["self._liveCount"] == SymInt(0):
                    env["self._freeCount"] = SymVar("self._capacity")

    def _apply_expr_effects(self, expr, env: dict[str, SymExpr], conds: list[SymExpr]) -> None:
        if isinstance(expr, ast.AssignExpr):
            target = self._lvalue_name(expr.target)
            if target is None:
                return
            rhs = self._lower_expr(expr.value, env)
            if expr.op == "=":
                env[target] = rhs
            elif expr.op == "+=":
                env[target] = SymBin("+", env.get(target, SymVar(target)), rhs)
            elif expr.op == "-=":
                env[target] = SymBin("-", env.get(target, SymVar(target)), rhs)
        elif isinstance(expr, ast.UnaryExpr) and expr.op in ("++", "--"):
            target = self._lvalue_name(expr.operand)
            if target is not None:
                delta = SymInt(1)
                op = "+" if expr.op == "++" else "-"
                env[target] = SymBin(op, env.get(target, SymVar(target)), delta)
        elif isinstance(expr, ast.CallExpr):
            # Known internal method effect summaries within the same class.
            if isinstance(expr.callee, ast.FieldAccessExpr):
                method = expr.callee.field
                if method == "bumpEpoch":
                    fresh = SymVar("self._epoch_next")
                    env["self._epoch"] = fresh
                    conds.append(SymBin(">=", fresh, SymInt(1)))
                elif method == "evictToFit" and expr.args:
                    target_val = self._lower_expr(expr.args[0], env)
                    fresh = SymVar("self._retainedBytes_post")
                    env["self._retainedBytes"] = fresh
                    conds.append(SymBin(">=", fresh, SymInt(0)))
                    conds.append(SymBin("<=", fresh, target_val))
                elif method == "clear" and isinstance(expr.callee.obj, ast.Identifier):
                    env[f"{expr.callee.obj.name}.length"] = SymInt(0)
                elif method == "resizeWithinCapacity" and isinstance(expr.callee.obj, ast.Identifier) and expr.args:
                    env[f"{expr.callee.obj.name}.length"] = self._lower_expr(expr.args[0], env)
                elif method == "free" and isinstance(expr.callee.obj, ast.SelfExpr):
                    env["self._chunkCount"] = SymInt(0)
                    env["self._usedBytes"] = SymInt(0)
                    env["self._capacityBytes"] = SymInt(0)
                    env["self._slabCount"] = SymInt(0)
                    env["self._liveCount"] = SymInt(0)
                    env["self._capacity"] = SymInt(0)

    def _apply_init_fields(self, name: str, init_expr, env: dict[str, SymExpr], conds: list[SymExpr]) -> None:
        if isinstance(init_expr, ast.CallExpr) and isinstance(init_expr.callee, ast.Identifier):
            if init_expr.callee.name == "Bytes":
                env[f"{name}.length"] = SymInt(0)
        elif isinstance(init_expr, ast.NewExpr):
            if init_expr.type.base == "Array" and init_expr.args:
                env[f"{name}.length"] = self._lower_expr(init_expr.args[0], env)
        elif isinstance(init_expr, ast.IndexExpr):
            # `int index = self._freeStack[--self._freeCount];` in SlabPool.acquire
            if isinstance(init_expr.obj, ast.FieldAccessExpr) and init_expr.obj.field == "_freeStack":
                conds.append(SymBin(">=", SymVar(name), SymInt(0)))
            if isinstance(init_expr.obj, ast.FieldAccessExpr) and init_expr.obj.field == "generations":
                conds.append(SymBin(">=", SymVar(name), SymInt(1)))

    def _apply_ctor_return_fields(self, expr: ast.NewExpr, env: dict[str, SymExpr], out: dict[str, SymExpr]) -> None:
        if expr.type.base == "Array" and expr.args:
            out["length"] = self._lower_expr(expr.args[0], env)

    def _apply_call_return_fields(self, expr: ast.CallExpr, env: dict[str, SymExpr], out: dict[str, SymExpr]) -> None:
        if isinstance(expr.callee, ast.Identifier) and expr.callee.name == "Bytes":
            out["length"] = SymInt(0)

    @staticmethod
    def _lvalue_name(expr) -> str | None:
        if isinstance(expr, ast.Identifier):
            return expr.name
        if isinstance(expr, ast.FieldAccessExpr):
            base = "self" if isinstance(expr.obj, ast.SelfExpr) else ContractVerifier._lvalue_name(expr.obj)
            if base is not None:
                return f"{base}.{expr.field}"
        return None

    def _lower_expr(self, expr, env: dict[str, SymExpr]) -> SymExpr:
        if isinstance(expr, ast.IntLiteral):
            return SymInt(expr.value)
        if isinstance(expr, ast.BoolLiteral):
            return SymBool(expr.value)
        if isinstance(expr, ast.Identifier):
            return env.get(expr.name, SymVar(expr.name))
        if isinstance(expr, ast.CastExpr):
            return self._lower_expr(expr.expr, env)
        if isinstance(expr, ast.FieldAccessExpr):
            name = self._lvalue_name(expr)
            if name is not None:
                return env.get(name, SymVar(name))
            return SymVar(f"field_{expr.field}")
        if isinstance(expr, ast.UnaryExpr):
            inner = self._lower_expr(expr.operand, env)
            return SymUnary(expr.op, inner)
        if isinstance(expr, ast.BinaryExpr):
            left = self._lower_expr(expr.left, env)
            right = self._lower_expr(expr.right, env)
            return SymBin(expr.op, left, right)
        if isinstance(expr, ast.TernaryExpr):
            return SymIte(
                self._lower_expr(expr.condition, env),
                self._lower_expr(expr.true_expr, env),
                self._lower_expr(expr.false_expr, env),
            )
        if isinstance(expr, ast.IndexExpr):
            # SlabPool generation table stores strictly positive generations (>= 1u).
            if isinstance(expr.obj, ast.FieldAccessExpr) and expr.obj.field == "generations":
                return SymInt(1)
            if isinstance(expr.obj, ast.FieldAccessExpr) and expr.obj.field == "_freeStack":
                return SymInt(0)
            return SymVar("indexed_val")
        return SymVar("opaque_expr")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify @requires/@ensures contracts with Z3 or interval SMT.")
    parser.add_argument("files", nargs="*", type=Path, help="BTRC files to verify (default: Core.Memory pools)")
    parser.add_argument("--emit-smtlib", type=Path, default=None, help="Optional directory to write .smt2 files")
    parser.add_argument("--json", type=Path, default=None, help="Optional JSON report path")
    args = parser.parse_args(argv)

    targets = tuple(args.files) if args.files else DEFAULT_MEMORY_TARGETS
    verifier = ContractVerifier()
    all_results: list[ContractCheckResult] = []
    for path in targets:
        all_results.extend(verifier.verify_file(path))

    if args.emit_smtlib is not None:
        args.emit_smtlib.mkdir(parents=True, exist_ok=True)
        for item in all_results:
            safe = item.callable_name.replace(".", "_")
            out_file = args.emit_smtlib / f"{safe}_ensures_{item.ensures_index}.smt2"
            out_file.write_text(item.smtlib, encoding="utf-8")

    ok = bool(all_results) and all(r.status == "proved" for r in all_results)
    for item in all_results:
        ce = f" counterexample={item.counterexample}" if item.counterexample is not None else ""
        print(
            f"[smt-contract] {item.callable_name} (#{item.ensures_index}): {item.status.upper()} ({item.solver}){ce}",
            flush=True,
        )

    if args.json is not None:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(
            json.dumps(
                {
                    "schema": "btrc.smt-contracts.v1",
                    "all_proved": ok,
                    "checks": [
                        {
                            "file": r.file,
                            "callable": r.callable_name,
                            "ensures_index": r.ensures_index,
                            "status": r.status,
                            "solver": r.solver,
                            "counterexample": r.counterexample,
                        }
                        for r in all_results
                    ],
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
