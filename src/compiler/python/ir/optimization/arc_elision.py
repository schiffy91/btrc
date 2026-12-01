"""Stage 5 ARC retain and release elision pass (items a-e).

Operates strictly on structured IR nodes inside IROptimizer.optimize after
ErrorEffectAnalysis / ErrorGuardPruner and before dead-declaration pruning and
temporary renumbering. Mirrors src/compiler/btrc/ir/optimization/ArcElision.btrc.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field

from ..nodes import (
    IRAddressOf,
    IRAssign,
    IRBinOp,
    IRBlock,
    IRCall,
    IRCase,
    IRCast,
    IRCommaExpr,
    IRCompoundLiteral,
    IRCxxDelete,
    IRCxxExceptionBoundary,
    IRCxxNew,
    IRDeref,
    IRDesignation,
    IRDoWhile,
    IRExprStmt,
    IRFieldAccess,
    IRFor,
    IRFunctionDecl,
    IRFunctionDef,
    IRIf,
    IRIndex,
    IRInitializerList,
    IRLabel,
    IRLiteral,
    IRModule,
    IRNode,
    IRObjectiveCAutoreleasePool,
    IRObjectiveCBlock,
    IRObjectiveCExceptionBoundary,
    IRObjectiveCMessage,
    IRReturn,
    IRSizeof,
    IRStmtExpr,
    IRSwitch,
    IRTernary,
    IRUnaryOp,
    IRVar,
    IRVarDecl,
    IRWhile,
)

_ARC_RETAIN_HELPERS = frozenset({"__btrc_arc_retain", "__btrc_arc_retain_nonnull"})
_STRING_RETAIN_HELPERS = frozenset({"__btrc_string_retain"})
_RETAIN_HELPERS = _ARC_RETAIN_HELPERS | _STRING_RETAIN_HELPERS
_ARC_RELEASE_HELPERS = frozenset(
    {
        "__btrc_arc_release",
        "__btrc_arc_release_acyclic",
        "__btrc_arc_release_nonnull",
        "__btrc_arc_release_acyclic_nonnull",
    }
)
_STRING_RELEASE_HELPERS = frozenset({"__btrc_string_release"})
_RELEASE_HELPERS = _ARC_RELEASE_HELPERS | _STRING_RELEASE_HELPERS
_PURE_BTRC_HELPERS = frozenset(
    {
        "__btrc_string_or_empty",
        "__btrc_string_len",
        "__btrc_string_eq",
        "__btrc_string_alloc",
        "__btrc_strdup",
        "__btrc_safe_malloc",
        "__btrc_safe_calloc",
        "__btrc_intToString",
        "__btrc_longToString",
        "__btrc_longLongToString",
        "__btrc_uintToString",
        "__btrc_ulongToString",
        "__btrc_ulongLongToString",
        "__btrc_floatToString",
        "__btrc_doubleToString",
        "__btrc_longDoubleToString",
        "__btrc_charToString",
        "__btrc_parseInt",
        "__btrc_parseLong",
        "__btrc_parseBool",
        "__btrc_error_raise",
    }
)
_ASSIGNMENT_OPS = frozenset({"=", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>="})
_INCDEC_OPS = frozenset({"++", "--"})
_TRY_RETAIN_PREFIX = "__btrc_arc_try_retain"
_KEPT_PREFIX = "__btrc_kept_operand_"
_OPERAND_PREFIX = "__btrc_call_operand_"
_RELEASED_PREFIX = "__btrc_released_operand_"
_CALL_RESULT_PREFIX = "__btrc_call_result_"


@dataclass
class FunctionFacts:
    """Linear-time per-function ownership and mutation facts."""

    params: set[str] = field(default_factory=set)
    local_vars: set[str] = field(default_factory=set)
    escaped: set[str] = field(default_factory=set)
    non_cleanup_assigned: set[str] = field(default_factory=set)
    directly_released: set[str] = field(default_factory=set)
    alias_escaped: set[str] = field(default_factory=set)
    var_use_counts: dict[str, int] = field(default_factory=dict)
    cleanup_triples: dict[str, list[tuple[str, str]]] = field(default_factory=dict)

    def is_stable_var(self, name: str) -> bool:
        """Whether ``name`` is a non-global, non-temp, non-escaping, unmutated binding."""
        if not name or name.startswith("__btrc_"):
            return False
        if name not in self.params and name not in self.local_vars:
            return False
        return name not in self.escaped and name not in self.non_cleanup_assigned and name not in self.directly_released


@dataclass
class FieldModSummary:
    """Conservative interprocedural summary of mutated fields and opaque calls."""

    direct_fields: dict[str, set[str]] = field(default_factory=dict)
    opaque_funcs: set[str] = field(default_factory=set)
    callees: dict[str, set[str]] = field(default_factory=dict)
    closed_fields: dict[str, set[str]] = field(default_factory=dict)
    closed_opaque: set[str] = field(default_factory=set)
    destructor_reachable: set[str] = field(default_factory=set)

    @staticmethod
    def _arc_release_is_hook_free(call: IRCall) -> bool:
        """True only when an ARC release explicitly carries a descriptor with ``hook == NULL``."""
        if len(call.args) < 2:
            return False
        desc = ArcElisionPass.unwrap_cast(call.args[1])
        if isinstance(desc, IRAddressOf):
            desc = ArcElisionPass.unwrap_cast(desc.expr)
        if not isinstance(desc, IRCompoundLiteral):
            return False
        for field_name, field_value in desc.fields:
            if field_name == "hook":
                return ArcElisionPass.is_null_literal(field_value)
        return False

    @classmethod
    def _is_non_mutating_helper(cls, callee: str, call: IRCall) -> bool:
        if callee in _RETAIN_HELPERS or callee in _STRING_RELEASE_HELPERS:
            return True
        if callee in _ARC_RELEASE_HELPERS:
            return cls._arc_release_is_hook_free(call)
        if callee in _PURE_BTRC_HELPERS:
            return True
        return callee.startswith(("__btrc_div", "__btrc_mod"))

    @classmethod
    def build(cls, module: IRModule) -> FieldModSummary:
        summary = cls()
        defined = {fn.name for fn in module.function_defs if fn.body is not None}
        reverse_callees: dict[str, set[str]] = {name: set() for name in defined}

        for fn in module.function_defs:
            if fn.body is None:
                continue
            fields: set[str] = set()
            calls: set[str] = set()
            opaque = False
            for node in IRNode.walk_value(fn.body):
                if isinstance(node, IRAssign):
                    tgt = ArcElisionPass.unwrap_cast(node.target)
                    if isinstance(tgt, IRFieldAccess):
                        fields.add(tgt.field)
                    elif isinstance(tgt, (IRDeref, IRIndex)):
                        opaque = True
                elif isinstance(node, IRBinOp) and node.op in _ASSIGNMENT_OPS:
                    tgt = ArcElisionPass.unwrap_cast(node.left)
                    if isinstance(tgt, IRFieldAccess):
                        fields.add(tgt.field)
                    elif isinstance(tgt, (IRDeref, IRIndex)):
                        opaque = True
                elif isinstance(node, IRUnaryOp) and node.op in _INCDEC_OPS:
                    tgt = ArcElisionPass.unwrap_cast(node.operand)
                    if isinstance(tgt, IRFieldAccess):
                        fields.add(tgt.field)
                    elif isinstance(tgt, (IRDeref, IRIndex)):
                        opaque = True
                elif isinstance(node, IRAddressOf):
                    inner = ArcElisionPass.unwrap_cast(node.expr)
                    if isinstance(inner, IRFieldAccess):
                        fields.add(inner.field)
                    elif isinstance(inner, (IRDeref, IRIndex)):
                        opaque = True
                elif isinstance(node, IRCall):
                    callee = node.callee
                    if not isinstance(callee, str):
                        opaque = True
                        continue
                    if cls._is_non_mutating_helper(callee, node):
                        continue
                    if callee in defined:
                        calls.add(callee)
                    else:
                        opaque = True
            summary.direct_fields[fn.name] = fields
            summary.callees[fn.name] = calls
            for callee in calls:
                reverse_callees[callee].add(fn.name)
            if opaque:
                summary.opaque_funcs.add(fn.name)

        # Phase 1: propagate closed_opaque with O(V + E) reverse-BFS
        worklist = list(summary.opaque_funcs)
        summary.closed_opaque.update(summary.opaque_funcs)
        while worklist:
            cur = worklist.pop()
            for caller in reverse_callees.get(cur, ()):
                if caller not in summary.closed_opaque:
                    summary.closed_opaque.add(caller)
                    worklist.append(caller)

        # Phase 2: propagate closed_fields ONLY among non-opaque functions
        non_opaque = sorted(name for name in defined if name not in summary.closed_opaque)
        for name in defined:
            summary.closed_fields[name] = (
                set() if name in summary.closed_opaque else set(summary.direct_fields.get(name, set()))
            )
        changed = True
        while changed:
            changed = False
            for name in non_opaque:
                target_fields = summary.closed_fields[name]
                for callee in summary.callees.get(name, ()):
                    cfields = summary.closed_fields.get(callee)
                    if cfields and not cfields.issubset(target_fields):
                        target_fields.update(cfields)
                        changed = True

        # Phase 3: forward-BFS from destructor hooks/destructors so ARC retains in
        # helpers called during destruction preserve destroying-object checks.
        dtor_worklist: list[str] = []
        for fn in module.function_defs:
            if fn.body is not None and ArcElisionPass._is_hook_or_destructor(fn):
                if fn.name not in summary.destructor_reachable:
                    summary.destructor_reachable.add(fn.name)
                    dtor_worklist.append(fn.name)
        while dtor_worklist:
            cur = dtor_worklist.pop()
            for callee in summary.callees.get(cur, ()):
                if callee not in summary.destructor_reachable:
                    summary.destructor_reachable.add(callee)
                    dtor_worklist.append(callee)
        return summary

    def call_may_modify_field(self, call: IRCall, field_name: str) -> bool:
        callee = call.callee
        if not isinstance(callee, str):
            return True
        if self._is_non_mutating_helper(callee, call):
            return False
        if callee not in self.closed_fields:
            return True
        if callee in self.closed_opaque:
            return True
        if not field_name:
            return bool(self.closed_fields[callee])
        return field_name in self.closed_fields[callee]


class ArcElisionPass:
    """Stage 5 retain/release elision pass (items a, b, c, e)."""

    def __init__(self, module: IRModule) -> None:
        self._module = module
        self._elided_pins = 0
        self._elided_field_borrows = 0
        self._elided_getters = 0
        self._elided_local_aliases = 0

    @property
    def stats(self) -> dict[str, int]:
        return {
            "pins": self._elided_pins,
            "field_borrows": self._elided_field_borrows,
            "borrowed_getters": self._elided_getters,
            "local_aliases": self._elided_local_aliases,
        }

    # -- static IR pattern helpers (Hard Rule #9: class-owned) ------------------

    @staticmethod
    def unwrap_cast(node: IRNode | None) -> IRNode | None:
        while isinstance(node, IRCast):
            node = node.expr
        return node

    @classmethod
    def is_null_literal(cls, node: IRNode | None) -> bool:
        inner = cls.unwrap_cast(node)
        return isinstance(inner, IRLiteral) and inner.text == "NULL"

    @classmethod
    def extract_stmt_assign(cls, stmt: IRNode) -> tuple[IRNode, IRNode] | None:
        """Return (target, value) for IRAssign or IRExprStmt(IRBinOp('='))."""
        if isinstance(stmt, IRAssign):
            return stmt.target, stmt.value
        if isinstance(stmt, IRExprStmt) and isinstance(stmt.expr, IRBinOp) and stmt.expr.op == "=":
            return stmt.expr.left, stmt.expr.right
        return None

    @classmethod
    def retain_expr_info(cls, expr: IRNode | None) -> tuple[str, str] | None:
        """Return (var_name, family) for an ARC or string retain call expression."""
        if not isinstance(expr, IRCall) or not isinstance(expr.callee, str) or len(expr.args) != 1:
            return None
        if expr.callee in _ARC_RETAIN_HELPERS:
            family = "arc"
        elif expr.callee in _STRING_RETAIN_HELPERS:
            family = "string"
        else:
            return None
        arg = cls.unwrap_cast(expr.args[0])
        return (arg.name, family) if isinstance(arg, IRVar) else None

    @classmethod
    def retain_stmt_info(cls, stmt: IRNode) -> tuple[str, str] | None:
        if not isinstance(stmt, IRExprStmt):
            return None
        return cls.retain_expr_info(stmt.expr)

    @classmethod
    def release_expr_info(cls, expr: IRNode | None) -> tuple[str, str] | None:
        """Return (var_name, family) for an ARC or string release call expression."""
        if not isinstance(expr, IRCall) or not isinstance(expr.callee, str) or not expr.args:
            return None
        if expr.callee in _ARC_RELEASE_HELPERS:
            family = "arc"
        elif expr.callee in _STRING_RELEASE_HELPERS:
            family = "string"
        else:
            return None
        arg = cls.unwrap_cast(expr.args[0])
        return (arg.name, family) if isinstance(arg, IRVar) else None

    @classmethod
    def release_stmt_info(cls, stmt: IRNode) -> tuple[str, str] | None:
        if not isinstance(stmt, IRExprStmt):
            return None
        return cls.release_expr_info(stmt.expr)

    @classmethod
    def match_cleanup_triple(cls, stmts: list[IRNode], index: int) -> tuple[str, str, str] | None:
        """Match (tmp = slot; slot = NULL; release*(tmp)) at ``stmts[index:index+3]``.

        Returns ``(slot_name, tmp_name, family)`` or ``None``.
        """
        if index + 2 >= len(stmts):
            return None
        st0 = stmts[index]
        tmp_name = ""
        slot_var: IRNode | None = None
        if isinstance(st0, IRVarDecl) and st0.init is not None and st0.name.startswith("__btrc_"):
            tmp_name = st0.name
            slot_var = cls.unwrap_cast(st0.init)
        else:
            assigned = cls.extract_stmt_assign(st0)
            if assigned is not None:
                lhs = cls.unwrap_cast(assigned[0])
                if isinstance(lhs, IRVar) and lhs.name.startswith("__btrc_"):
                    tmp_name = lhs.name
                    slot_var = cls.unwrap_cast(assigned[1])
        if not tmp_name or not isinstance(slot_var, IRVar):
            return None
        slot_name = slot_var.name
        st1_assign = cls.extract_stmt_assign(stmts[index + 1])
        if st1_assign is None:
            return None
        st1_lhs = cls.unwrap_cast(st1_assign[0])
        if not (isinstance(st1_lhs, IRVar) and st1_lhs.name == slot_name and cls.is_null_literal(st1_assign[1])):
            return None
        rel = cls.release_stmt_info(stmts[index + 2])
        if rel is None or rel[0] != tmp_name:
            return None
        return slot_name, tmp_name, rel[1]

    @classmethod
    def _iter_statement_lists(cls, root: IRNode | None) -> list[list[IRNode]]:
        """Return every mutable statement list reachable under ``root``."""
        lists: list[list[IRNode]] = []
        if root is None:
            return lists
        stack: list[object] = [root]
        while stack:
            cur = stack.pop()
            if isinstance(cur, (IRBlock, IRStmtExpr)):
                lists.append(cur.stmts)
                for st in reversed(cur.stmts):
                    stack.append(st)
                if isinstance(cur, IRStmtExpr) and cur.result is not None:
                    stack.append(cur.result)
            elif isinstance(cur, IRCase):
                lists.append(cur.body)
                for st in reversed(cur.body):
                    stack.append(st)
                if cur.value is not None:
                    stack.append(cur.value)
            elif isinstance(cur, IRIf):
                if cur.else_block is not None:
                    stack.append(cur.else_block)
                if cur.then_block is not None:
                    stack.append(cur.then_block)
                if cur.condition is not None:
                    stack.append(cur.condition)
            elif isinstance(cur, (IRWhile, IRDoWhile)):
                if cur.body is not None:
                    stack.append(cur.body)
                if cur.condition is not None:
                    stack.append(cur.condition)
            elif isinstance(cur, IRFor):
                if cur.body is not None:
                    stack.append(cur.body)
                if cur.update is not None:
                    stack.append(cur.update)
                if cur.condition is not None:
                    stack.append(cur.condition)
                if cur.init is not None:
                    stack.append(cur.init)
            elif isinstance(cur, IRSwitch):
                for case in reversed(cur.cases):
                    stack.append(case)
                if cur.value is not None:
                    stack.append(cur.value)
            elif isinstance(cur, IRExprStmt):
                if cur.expr is not None:
                    stack.append(cur.expr)
            elif isinstance(cur, IRVarDecl):
                if cur.init is not None:
                    stack.append(cur.init)
                if cur.array_size is not None:
                    stack.append(cur.array_size)
            elif isinstance(cur, IRAssign):
                if cur.value is not None:
                    stack.append(cur.value)
                if cur.target is not None:
                    stack.append(cur.target)
            elif isinstance(cur, IRReturn):
                if cur.value is not None:
                    stack.append(cur.value)
            elif isinstance(cur, IRBinOp):
                if cur.right is not None:
                    stack.append(cur.right)
                if cur.left is not None:
                    stack.append(cur.left)
            elif isinstance(cur, IRCommaExpr):
                for elem in reversed(cur.expressions):
                    stack.append(elem)
            elif isinstance(cur, IRUnaryOp):
                if cur.operand is not None:
                    stack.append(cur.operand)
            elif isinstance(cur, IRCall):
                for arg in reversed(cur.args):
                    stack.append(arg)
                if isinstance(cur.callee, IRNode):
                    stack.append(cur.callee)
            elif isinstance(cur, (IRCast, IRAddressOf, IRDeref)):
                if cur.expr is not None:
                    stack.append(cur.expr)
            elif isinstance(cur, IRTernary):
                if cur.false_expr is not None:
                    stack.append(cur.false_expr)
                if cur.true_expr is not None:
                    stack.append(cur.true_expr)
                if cur.condition is not None:
                    stack.append(cur.condition)
            elif isinstance(cur, IRIndex):
                if cur.index is not None:
                    stack.append(cur.index)
                if cur.obj is not None:
                    stack.append(cur.obj)
            elif isinstance(cur, IRFieldAccess):
                if cur.obj is not None:
                    stack.append(cur.obj)
            elif isinstance(cur, IRSizeof):
                if isinstance(cur.operand, IRNode):
                    stack.append(cur.operand)
            elif isinstance(cur, IRInitializerList):
                for elem in reversed(cur.elements):
                    stack.append(elem)
            elif isinstance(cur, IRCompoundLiteral):
                for _fname, val in reversed(cur.fields):
                    stack.append(val)
            elif isinstance(cur, IRDesignation):
                if cur.value is not None:
                    stack.append(cur.value)
                if cur.index is not None:
                    stack.append(cur.index)
            elif isinstance(cur, (IRObjectiveCAutoreleasePool, IRObjectiveCBlock)):
                if cur.body is not None:
                    stack.append(cur.body)
            elif isinstance(cur, IRObjectiveCExceptionBoundary):
                if cur.failure is not None:
                    stack.append(cur.failure)
                if cur.body is not None:
                    stack.append(cur.body)
            elif isinstance(cur, IRCxxExceptionBoundary):
                if cur.allocation_failure is not None:
                    stack.append(cur.allocation_failure)
                if cur.failure is not None:
                    stack.append(cur.failure)
                if cur.body is not None:
                    stack.append(cur.body)
            elif isinstance(cur, IRCxxDelete):
                if cur.value is not None:
                    stack.append(cur.value)
            elif isinstance(cur, (IRCxxNew, IRObjectiveCMessage)):
                for arg in reversed(cur.args):
                    stack.append(arg)
                if isinstance(cur, IRObjectiveCMessage) and cur.receiver is not None:
                    stack.append(cur.receiver)
        return lists

    # -- main pass --------------------------------------------------------------

    def run(self) -> IRModule:
        summary = FieldModSummary.build(self._module)
        for fn in self._module.function_defs:
            if fn.body is None or fn.name in summary.destructor_reachable:
                continue
            self._optimize_function(fn, summary)
        self._specialize_borrowed_getters(summary)
        return self._module

    @staticmethod
    def _is_hook_or_destructor(fn: IRFunctionDef) -> bool:
        if (
            fn.name.endswith("_destroy")
            or fn.name.endswith("___del__")
            or fn.name.endswith("_destructor_hook")
            or "__btrc_arc_" in fn.name
        ):
            return True
        if fn.body is None:
            return False
        for node in IRNode.walk_value(fn.body):
            if isinstance(node, IRCall) and isinstance(node.callee, str) and node.callee.startswith(_TRY_RETAIN_PREFIX):
                return True
        return False

    def _collect_var_facts(self, fn: IRFunctionDef) -> FunctionFacts:
        facts = FunctionFacts(params={p.name for p in fn.params})
        if fn.body is None:
            return facts

        # First locate every matched scope/operand cleanup triple so we know which
        # NULL-clears and tmp-loads belong solely to lexical/operand cleanup.
        cleanup_load_ids: set[int] = set()
        cleanup_null_ids: set[int] = set()
        cleanup_rel_ids: set[int] = set()
        for stmts in self._iter_statement_lists(fn.body):
            idx = 0
            while idx < len(stmts):
                triple = self.match_cleanup_triple(stmts, idx)
                if triple is not None:
                    slot_name, tmp_name, family = triple
                    if slot_name not in facts.params:
                        cleanup_load_ids.add(id(stmts[idx]))
                        cleanup_null_ids.add(id(stmts[idx + 1]))
                        cleanup_rel_ids.add(id(stmts[idx + 2]))
                        facts.cleanup_triples.setdefault(slot_name, []).append((tmp_name, family))
                        idx += 3
                        continue
                idx += 1

        # Single linear walk over the whole function body
        for node in IRNode.walk_value(fn.body):
            if isinstance(node, IRVar):
                facts.var_use_counts[node.name] = facts.var_use_counts.get(node.name, 0) + 1
            elif isinstance(node, IRVarDecl):
                if not node.is_static and not node.is_extern:
                    facts.local_vars.add(node.name)
                if node.init is not None and id(node) not in cleanup_load_ids:
                    init_var = self.unwrap_cast(node.init)
                    if isinstance(init_var, IRVar):
                        facts.alias_escaped.add(init_var.name)
            elif isinstance(node, IRAddressOf):
                inner = self.unwrap_cast(node.expr)
                if isinstance(inner, IRVar):
                    facts.escaped.add(inner.name)
            elif isinstance(node, IRAssign):
                tgt = self.unwrap_cast(node.target)
                if isinstance(tgt, IRVar) and id(node) not in cleanup_null_ids:
                    facts.non_cleanup_assigned.add(tgt.name)
                if id(node) not in cleanup_load_ids:
                    val = self.unwrap_cast(node.value)
                    if isinstance(val, IRVar):
                        facts.alias_escaped.add(val.name)
            elif isinstance(node, IRExprStmt):
                if isinstance(node.expr, IRBinOp) and node.expr.op == "=":
                    if id(node) in cleanup_null_ids:
                        # Mark the inner IRBinOp so the walk below does not record it
                        cleanup_null_ids.add(id(node.expr))
                    if id(node) in cleanup_load_ids:
                        cleanup_load_ids.add(id(node.expr))
                elif isinstance(node.expr, IRCall) and id(node) in cleanup_rel_ids:
                    cleanup_rel_ids.add(id(node.expr))
            elif isinstance(node, IRBinOp) and node.op in _ASSIGNMENT_OPS:
                lhs = self.unwrap_cast(node.left)
                if isinstance(lhs, IRVar) and id(node) not in cleanup_null_ids:
                    facts.non_cleanup_assigned.add(lhs.name)
                if node.op == "=" and id(node) not in cleanup_load_ids:
                    rhs = self.unwrap_cast(node.right)
                    if isinstance(rhs, IRVar):
                        facts.alias_escaped.add(rhs.name)
            elif isinstance(node, IRUnaryOp) and node.op in _INCDEC_OPS:
                inner = self.unwrap_cast(node.operand)
                if isinstance(inner, IRVar):
                    facts.non_cleanup_assigned.add(inner.name)
            elif isinstance(node, IRReturn):
                if node.value is not None:
                    ret_var = self.unwrap_cast(node.value)
                    if isinstance(ret_var, IRVar):
                        facts.alias_escaped.add(ret_var.name)
            elif isinstance(node, IRTernary):
                for branch in (node.true_expr, node.false_expr):
                    bvar = self.unwrap_cast(branch)
                    if isinstance(bvar, IRVar):
                        facts.alias_escaped.add(bvar.name)
            elif isinstance(node, IRInitializerList):
                for elem in node.elements:
                    evar = self.unwrap_cast(elem)
                    if isinstance(evar, IRVar):
                        facts.alias_escaped.add(evar.name)
            elif isinstance(node, IRCompoundLiteral):
                for _fname, val in node.fields:
                    vvar = self.unwrap_cast(val)
                    if isinstance(vvar, IRVar):
                        facts.alias_escaped.add(vvar.name)
            elif isinstance(node, IRDesignation):
                dvar = self.unwrap_cast(node.value)
                if isinstance(dvar, IRVar):
                    facts.alias_escaped.add(dvar.name)
            elif isinstance(node, IRCommaExpr) and node.expressions:
                last_var = self.unwrap_cast(node.expressions[-1])
                if isinstance(last_var, IRVar):
                    facts.alias_escaped.add(last_var.name)
            elif isinstance(node, IRCall):
                if id(node) not in cleanup_rel_ids and isinstance(node.callee, str):
                    rel = self.release_expr_info(node)
                    if rel is not None:
                        facts.directly_released.add(rel[0])
                    elif any(tok in node.callee for tok in ("destroy", "clear", "_release", "free")) and node.args:
                        arg0 = self.unwrap_cast(node.args[0])
                        if isinstance(arg0, IRVar):
                            facts.directly_released.add(arg0.name)
        return facts

    def _optimize_function(self, fn: IRFunctionDef, summary: FieldModSummary) -> None:
        if fn.body is None:
            return
        facts = self._collect_var_facts(fn)
        elided_kept_slots: set[str] = set()
        elided_released_vars: set[str] = set()

        # Items a & b: elide redundant call-operand pins in statement lists and comma exprs
        for stmts in self._iter_statement_lists(fn.body):
            self._elide_pins_in_stmts(stmts, facts, summary, elided_kept_slots, elided_released_vars)
        for node in IRNode.walk_value(fn.body):
            if isinstance(node, IRStmtExpr) and isinstance(node.result, IRCommaExpr):
                self._elide_pins_in_comma(node.result, facts, summary, elided_kept_slots, elided_released_vars)

        # Item e: elide retain/release on unmutated non-escaping local aliases of parameters
        if isinstance(fn.body, IRBlock):
            for stmts in self._iter_statement_lists(fn.body):
                self._elide_local_param_aliases(stmts, facts, elided_kept_slots)

        if elided_kept_slots or elided_released_vars:
            self._strip_elided_slot_cleanups(fn.body, elided_kept_slots, elided_released_vars)

    def _nodes_modify_field(self, nodes: list[IRNode], field_name: str, summary: FieldModSummary) -> bool:
        for root in nodes:
            for node in IRNode.walk_value(root):
                if isinstance(node, IRAssign):
                    tgt = self.unwrap_cast(node.target)
                    if isinstance(tgt, IRFieldAccess) and (not field_name or tgt.field == field_name):
                        return True
                    if isinstance(tgt, (IRDeref, IRIndex)):
                        return True
                elif isinstance(node, IRBinOp) and node.op in _ASSIGNMENT_OPS:
                    tgt = self.unwrap_cast(node.left)
                    if isinstance(tgt, IRFieldAccess) and (not field_name or tgt.field == field_name):
                        return True
                    if isinstance(tgt, (IRDeref, IRIndex)):
                        return True
                elif isinstance(node, IRUnaryOp) and node.op in _INCDEC_OPS:
                    tgt = self.unwrap_cast(node.operand)
                    if isinstance(tgt, IRFieldAccess) and (not field_name or tgt.field == field_name):
                        return True
                    if isinstance(tgt, (IRDeref, IRIndex)):
                        return True
                elif isinstance(node, IRAddressOf):
                    inner = self.unwrap_cast(node.expr)
                    if isinstance(inner, IRFieldAccess) and (not field_name or inner.field == field_name):
                        return True
                    if isinstance(inner, (IRDeref, IRIndex)):
                        return True
                elif isinstance(node, IRCall):
                    if summary.call_may_modify_field(node, field_name):
                        return True
        return False

    def _elide_pins_in_stmts(
        self,
        stmts: list[IRNode],
        facts: FunctionFacts,
        summary: FieldModSummary,
        elided_kept_slots: set[str],
        elided_released_vars: set[str],
    ) -> None:
        operand_sources: dict[str, tuple[int, IRNode]] = {}
        to_remove: set[int] = set()

        for idx, st in enumerate(stmts):
            if isinstance(st, IRLabel):
                operand_sources.clear()
                continue
            assigned = self.extract_stmt_assign(st)
            if assigned is not None:
                lhs = self.unwrap_cast(assigned[0])
                if isinstance(lhs, IRVar) and lhs.name.startswith(_OPERAND_PREFIX):
                    operand_sources[lhs.name] = (idx, self.unwrap_cast(assigned[1]) or assigned[1])
                    continue

            ret = self.retain_stmt_info(st)
            if ret is None:
                continue
            retained_var, family = ret
            if not retained_var.startswith(_OPERAND_PREFIX):
                continue
            if idx + 1 >= len(stmts):
                continue
            nxt_assign = self.extract_stmt_assign(stmts[idx + 1])
            if nxt_assign is None:
                continue
            nxt_lhs = self.unwrap_cast(nxt_assign[0])
            nxt_rhs = self.unwrap_cast(nxt_assign[1])
            if not (
                isinstance(nxt_lhs, IRVar)
                and nxt_lhs.name.startswith(_KEPT_PREFIX)
                and isinstance(nxt_rhs, IRVar)
                and nxt_rhs.name == retained_var
            ):
                continue
            kept_name = nxt_lhs.name
            if kept_name in facts.escaped:
                continue
            src_entry = operand_sources.get(retained_var)
            if src_entry is None:
                continue
            src_idx, src = src_entry

            # Find the matching release of kept_name in the same statement list
            # without crossing any label.
            release_indices: list[int] = []
            rel_var_name: str | None = None
            normal_kept_uses = 0
            found_release = False
            j = idx + 2
            while j < len(stmts):
                sj = stmts[j]
                if isinstance(sj, IRLabel):
                    break
                triple = self.match_cleanup_triple(stmts, j)
                if triple is not None and triple[0] == kept_name and triple[1].startswith(_RELEASED_PREFIX):
                    if triple[2] != family:
                        break
                    rel_var_name = triple[1]
                    release_indices = [j, j + 1, j + 2]
                    normal_kept_uses = 2
                    found_release = True
                    break
                sj_assign = self.extract_stmt_assign(sj)
                if sj_assign is not None:
                    lhs_j = self.unwrap_cast(sj_assign[0])
                    rhs_j = self.unwrap_cast(sj_assign[1])
                    if isinstance(lhs_j, IRVar) and lhs_j.name == kept_name and self.is_null_literal(rhs_j):
                        release_indices.append(j)
                        normal_kept_uses += 1
                else:
                    rel_j = self.release_stmt_info(sj)
                    if rel_j is not None and rel_j[0] == kept_name:
                        if rel_j[1] != family:
                            break
                        release_indices.append(j)
                        normal_kept_uses += 1
                        found_release = True
                        break
                j += 1

            if not found_release or not release_indices:
                continue

            # Verify every use of kept_name in the whole function is accounted for
            # by: kept = operand (1) + normal release (normal_kept_uses) + matched unwind triples (2 each).
            unwind_triples = [t for t in facts.cleanup_triples.get(kept_name, ()) if t[0] != rel_var_name]
            if any(t[1] != family for t in unwind_triples):
                continue
            expected_kept_uses = 1 + normal_kept_uses + 2 * len(unwind_triples)
            if facts.var_use_counts.get(kept_name, 0) != expected_kept_uses:
                continue
            if rel_var_name is not None and (
                rel_var_name in facts.escaped or facts.var_use_counts.get(rel_var_name, 0) != 2
            ):
                continue

            is_item_a = False
            is_item_b = False
            if isinstance(src, IRVar):
                if facts.is_stable_var(src.name):
                    is_item_a = True
            elif isinstance(src, IRFieldAccess) and src.arrow:
                base = self.unwrap_cast(src.obj)
                if isinstance(base, IRVar) and facts.is_stable_var(base.name):
                    between = stmts[src_idx + 1 : idx] + stmts[idx + 2 : release_indices[0]]
                    if not self._nodes_modify_field(between, src.field, summary):
                        is_item_b = True

            if not (is_item_a or is_item_b):
                continue

            to_remove.add(idx)
            to_remove.add(idx + 1)
            to_remove.update(release_indices)
            elided_kept_slots.add(kept_name)
            if rel_var_name is not None:
                elided_released_vars.add(rel_var_name)
            if is_item_a:
                self._elided_pins += 1
            else:
                self._elided_field_borrows += 1

        if to_remove:
            stmts[:] = [s for i, s in enumerate(stmts) if i not in to_remove]

    def _elide_pins_in_comma(
        self,
        comma: IRCommaExpr,
        facts: FunctionFacts,
        summary: FieldModSummary,
        elided_kept_slots: set[str],
        elided_released_vars: set[str],
    ) -> None:
        """Elide redundant pins in an unflattened non-throwing IRCommaExpr boundary."""
        exprs = comma.expressions
        if len(exprs) < 5:
            return
        operand_sources: dict[str, tuple[int, IRNode]] = {}
        to_remove: set[int] = set()

        for idx, ex in enumerate(exprs[:-1]):
            if isinstance(ex, IRBinOp) and ex.op == "=":
                lhs = self.unwrap_cast(ex.left)
                if isinstance(lhs, IRVar) and lhs.name.startswith(_OPERAND_PREFIX):
                    operand_sources[lhs.name] = (idx, self.unwrap_cast(ex.right) or ex.right)
                    continue

            ret = self.retain_expr_info(ex)
            if ret is None:
                continue
            retained_var, family = ret
            if not retained_var.startswith(_OPERAND_PREFIX) or idx + 1 >= len(exprs) - 1:
                continue
            nxt = exprs[idx + 1]
            if not (isinstance(nxt, IRBinOp) and nxt.op == "="):
                continue
            nxt_lhs = self.unwrap_cast(nxt.left)
            nxt_rhs = self.unwrap_cast(nxt.right)
            if not (
                isinstance(nxt_lhs, IRVar)
                and nxt_lhs.name.startswith(_KEPT_PREFIX)
                and isinstance(nxt_rhs, IRVar)
                and nxt_rhs.name == retained_var
            ):
                continue
            kept_name = nxt_lhs.name
            if kept_name in facts.escaped:
                continue
            src_entry = operand_sources.get(retained_var)
            if src_entry is None:
                continue
            src_idx, src = src_entry

            # Match (rel = kept, kept = NULL, release*(rel)) before the final comma result
            release_indices: list[int] = []
            rel_var_name: str | None = None
            j = idx + 2
            while j + 2 < len(exprs) - 1:
                e0, e1, e2 = exprs[j], exprs[j + 1], exprs[j + 2]
                if isinstance(e0, IRBinOp) and e0.op == "=" and isinstance(e1, IRBinOp) and e1.op == "=":
                    l0, r0 = self.unwrap_cast(e0.left), self.unwrap_cast(e0.right)
                    l1, r1 = self.unwrap_cast(e1.left), self.unwrap_cast(e1.right)
                    rel = self.release_expr_info(e2)
                    if (
                        isinstance(l0, IRVar)
                        and l0.name.startswith(_RELEASED_PREFIX)
                        and isinstance(r0, IRVar)
                        and r0.name == kept_name
                        and isinstance(l1, IRVar)
                        and l1.name == kept_name
                        and self.is_null_literal(r1)
                        and rel is not None
                        and rel[0] == l0.name
                        and rel[1] == family
                    ):
                        rel_var_name = l0.name
                        release_indices = [j, j + 1, j + 2]
                        break
                j += 1

            if not release_indices or rel_var_name is None:
                continue

            unwind_triples = [t for t in facts.cleanup_triples.get(kept_name, ()) if t[0] != rel_var_name]
            if any(t[1] != family for t in unwind_triples):
                continue
            if facts.var_use_counts.get(kept_name, 0) != 3 + 2 * len(unwind_triples):
                continue
            if rel_var_name in facts.escaped or facts.var_use_counts.get(rel_var_name, 0) != 2:
                continue

            is_item_a = False
            is_item_b = False
            if isinstance(src, IRVar):
                if facts.is_stable_var(src.name):
                    is_item_a = True
            elif isinstance(src, IRFieldAccess) and src.arrow:
                base = self.unwrap_cast(src.obj)
                if isinstance(base, IRVar) and facts.is_stable_var(base.name):
                    between = exprs[src_idx + 1 : idx] + exprs[idx + 2 : release_indices[0]]
                    if not self._nodes_modify_field(between, src.field, summary):
                        is_item_b = True

            if not (is_item_a or is_item_b):
                continue

            to_remove.add(idx)
            to_remove.add(idx + 1)
            to_remove.update(release_indices)
            elided_kept_slots.add(kept_name)
            elided_released_vars.add(rel_var_name)
            if is_item_a:
                self._elided_pins += 1
            else:
                self._elided_field_borrows += 1

        if to_remove:
            comma.expressions = [e for i, e in enumerate(exprs) if i not in to_remove]

    def _elide_local_param_aliases(
        self,
        stmts: list[IRNode],
        facts: FunctionFacts,
        elided_slots: set[str],
    ) -> None:
        """Item e: elide retain and matched scope-exit releases on unmutated local param aliases."""
        to_remove: set[int] = set()
        for idx, st in enumerate(stmts):
            if not isinstance(st, IRVarDecl) or st.init is None or st.is_static or st.is_extern:
                continue
            local_name = st.name
            if not local_name or local_name.startswith("__btrc_"):
                continue
            init_var = self.unwrap_cast(st.init)
            if not isinstance(init_var, IRVar) or init_var.name not in facts.params:
                continue
            if not facts.is_stable_var(init_var.name):
                continue
            if not facts.is_stable_var(local_name) or local_name in facts.alias_escaped:
                continue
            if idx + 1 >= len(stmts):
                continue
            ret = self.retain_stmt_info(stmts[idx + 1])
            if ret is None or ret[0] != local_name:
                continue
            family = ret[1]
            triples = facts.cleanup_triples.get(local_name, ())
            if not triples or any(t[1] != family for t in triples):
                continue
            to_remove.add(idx + 1)
            elided_slots.add(local_name)
            self._elided_local_aliases += 1
        if to_remove:
            stmts[:] = [s for i, s in enumerate(stmts) if i not in to_remove]

    def _strip_elided_slot_cleanups(
        self,
        root: IRNode | None,
        elided_kept_slots: set[str],
        elided_released_vars: set[str],
    ) -> None:
        if root is None:
            return
        all_dead_vars = elided_kept_slots | elided_released_vars

        def rewrite_list(stmts: list[IRNode]) -> list[IRNode]:
            out: list[IRNode] = []
            i = 0
            while i < len(stmts):
                st = stmts[i]
                # Drop VarDecl for dead kept/released temps (keep actual local param aliases & call_result)
                if isinstance(st, IRVarDecl) and (
                    st.name in elided_released_vars
                    or (st.name in elided_kept_slots and st.name.startswith(_KEPT_PREFIX))
                ):
                    i += 1
                    continue
                # Drop matched 3-stmt cleanup triple (IRVarDecl or IRAssign/IRBinOp):
                # tmp = slot; slot = NULL; release*(tmp);
                triple = self.match_cleanup_triple(stmts, i)
                if triple is not None and triple[0] in elided_kept_slots:
                    i += 3
                    continue
                # Direct release of an elided slot or released temp
                rel = self.release_stmt_info(st)
                if rel is not None and rel[0] in all_dead_vars:
                    i += 1
                    continue
                # Direct NULL clear of an elided slot
                assigned = self.extract_stmt_assign(st)
                if assigned is not None:
                    lhs = self.unwrap_cast(assigned[0])
                    if isinstance(lhs, IRVar) and lhs.name in elided_kept_slots and self.is_null_literal(assigned[1]):
                        i += 1
                        continue
                self._strip_elided_slot_cleanups(st, elided_kept_slots, elided_released_vars)
                out.append(st)
                i += 1
            return out

        if isinstance(root, IRBlock):
            root.stmts = rewrite_list(root.stmts)
        elif isinstance(root, IRStmtExpr):
            root.stmts = rewrite_list(root.stmts)
            if root.result is not None:
                self._strip_elided_slot_cleanups(root.result, elided_kept_slots, elided_released_vars)
        elif isinstance(root, IRIf):
            self._strip_elided_slot_cleanups(root.condition, elided_kept_slots, elided_released_vars)
            self._strip_elided_slot_cleanups(root.then_block, elided_kept_slots, elided_released_vars)
            self._strip_elided_slot_cleanups(root.else_block, elided_kept_slots, elided_released_vars)
        elif isinstance(root, (IRWhile, IRDoWhile)):
            self._strip_elided_slot_cleanups(root.condition, elided_kept_slots, elided_released_vars)
            self._strip_elided_slot_cleanups(root.body, elided_kept_slots, elided_released_vars)
        elif isinstance(root, IRFor):
            self._strip_elided_slot_cleanups(root.init, elided_kept_slots, elided_released_vars)
            self._strip_elided_slot_cleanups(root.condition, elided_kept_slots, elided_released_vars)
            self._strip_elided_slot_cleanups(root.update, elided_kept_slots, elided_released_vars)
            self._strip_elided_slot_cleanups(root.body, elided_kept_slots, elided_released_vars)
        elif isinstance(root, IRSwitch):
            self._strip_elided_slot_cleanups(root.value, elided_kept_slots, elided_released_vars)
            for case in root.cases:
                self._strip_elided_slot_cleanups(case, elided_kept_slots, elided_released_vars)
        elif isinstance(root, IRCase):
            self._strip_elided_slot_cleanups(root.value, elided_kept_slots, elided_released_vars)
            root.body = rewrite_list(root.body)
        elif isinstance(root, IRExprStmt):
            self._strip_elided_slot_cleanups(root.expr, elided_kept_slots, elided_released_vars)
        elif isinstance(root, IRVarDecl):
            self._strip_elided_slot_cleanups(root.array_size, elided_kept_slots, elided_released_vars)
            self._strip_elided_slot_cleanups(root.init, elided_kept_slots, elided_released_vars)
        elif isinstance(root, IRAssign):
            self._strip_elided_slot_cleanups(root.target, elided_kept_slots, elided_released_vars)
            self._strip_elided_slot_cleanups(root.value, elided_kept_slots, elided_released_vars)
        elif isinstance(root, IRReturn):
            self._strip_elided_slot_cleanups(root.value, elided_kept_slots, elided_released_vars)
        elif isinstance(root, IRBinOp):
            self._strip_elided_slot_cleanups(root.left, elided_kept_slots, elided_released_vars)
            self._strip_elided_slot_cleanups(root.right, elided_kept_slots, elided_released_vars)
        elif isinstance(root, IRCommaExpr):
            for elem in root.expressions:
                self._strip_elided_slot_cleanups(elem, elided_kept_slots, elided_released_vars)
        elif isinstance(root, IRUnaryOp):
            self._strip_elided_slot_cleanups(root.operand, elided_kept_slots, elided_released_vars)
        elif isinstance(root, IRCall):
            if isinstance(root.callee, IRNode):
                self._strip_elided_slot_cleanups(root.callee, elided_kept_slots, elided_released_vars)
            for arg in root.args:
                self._strip_elided_slot_cleanups(arg, elided_kept_slots, elided_released_vars)
        elif isinstance(root, (IRCast, IRAddressOf, IRDeref)):
            self._strip_elided_slot_cleanups(root.expr, elided_kept_slots, elided_released_vars)
        elif isinstance(root, IRTernary):
            self._strip_elided_slot_cleanups(root.condition, elided_kept_slots, elided_released_vars)
            self._strip_elided_slot_cleanups(root.true_expr, elided_kept_slots, elided_released_vars)
            self._strip_elided_slot_cleanups(root.false_expr, elided_kept_slots, elided_released_vars)
        elif isinstance(root, IRIndex):
            self._strip_elided_slot_cleanups(root.obj, elided_kept_slots, elided_released_vars)
            self._strip_elided_slot_cleanups(root.index, elided_kept_slots, elided_released_vars)
        elif isinstance(root, IRFieldAccess):
            self._strip_elided_slot_cleanups(root.obj, elided_kept_slots, elided_released_vars)
        elif isinstance(root, IRSizeof):
            if isinstance(root.operand, IRNode):
                self._strip_elided_slot_cleanups(root.operand, elided_kept_slots, elided_released_vars)
        elif isinstance(root, IRInitializerList):
            for elem in root.elements:
                self._strip_elided_slot_cleanups(elem, elided_kept_slots, elided_released_vars)
        elif isinstance(root, IRCompoundLiteral):
            for _fname, val in root.fields:
                self._strip_elided_slot_cleanups(val, elided_kept_slots, elided_released_vars)
        elif isinstance(root, IRDesignation):
            self._strip_elided_slot_cleanups(root.index, elided_kept_slots, elided_released_vars)
            self._strip_elided_slot_cleanups(root.value, elided_kept_slots, elided_released_vars)
        elif isinstance(root, (IRObjectiveCAutoreleasePool, IRObjectiveCBlock)):
            self._strip_elided_slot_cleanups(root.body, elided_kept_slots, elided_released_vars)
        elif isinstance(root, IRObjectiveCExceptionBoundary):
            self._strip_elided_slot_cleanups(root.body, elided_kept_slots, elided_released_vars)
            self._strip_elided_slot_cleanups(root.failure, elided_kept_slots, elided_released_vars)
        elif isinstance(root, IRCxxExceptionBoundary):
            self._strip_elided_slot_cleanups(root.body, elided_kept_slots, elided_released_vars)
            self._strip_elided_slot_cleanups(root.failure, elided_kept_slots, elided_released_vars)
            self._strip_elided_slot_cleanups(root.allocation_failure, elided_kept_slots, elided_released_vars)
        elif isinstance(root, IRCxxDelete):
            self._strip_elided_slot_cleanups(root.value, elided_kept_slots, elided_released_vars)
        elif isinstance(root, (IRCxxNew, IRObjectiveCMessage)):
            if isinstance(root, IRObjectiveCMessage):
                self._strip_elided_slot_cleanups(root.receiver, elided_kept_slots, elided_released_vars)
            for arg in root.args:
                self._strip_elided_slot_cleanups(arg, elided_kept_slots, elided_released_vars)

    # -- item c: borrowed getter specialization ---------------------------------

    def _specialize_borrowed_getters(self, summary: FieldModSummary) -> None:
        """Item c: synthesize F__btrc_borrowed for static retaining getters when called non-escaping."""
        getter_candidates: dict[str, tuple[IRFunctionDef, str]] = {}
        existing_names = {fn.name for fn in self._module.function_defs}
        for fn in self._module.function_defs:
            if not fn.is_static or fn.body is None or not isinstance(fn.body, IRBlock):
                continue
            if not fn.params or not str(fn.return_type).endswith("*") or fn.name in summary.destructor_reachable:
                continue
            getter_field = self._matches_retaining_getter(fn)
            if getter_field is not None:
                getter_candidates[fn.name] = (fn, getter_field)

        if not getter_candidates:
            return

        synthesized: dict[str, IRFunctionDef] = {}
        for fn in list(self._module.function_defs):
            if fn.body is None or fn.name in summary.destructor_reachable:
                continue
            fn_callees = summary.callees.get(fn.name)
            if not fn_callees or fn_callees.isdisjoint(getter_candidates):
                continue
            facts = self._collect_var_facts(fn)
            elided_res_slots: set[str] = set()
            elided_res_rels: set[str] = set()
            for stmts in self._iter_statement_lists(fn.body):
                self._rewrite_borrowed_getter_calls(
                    stmts,
                    getter_candidates,
                    existing_names,
                    synthesized,
                    facts,
                    summary,
                    elided_res_slots,
                    elided_res_rels,
                )
            if elided_res_slots or elided_res_rels:
                self._strip_elided_slot_cleanups(fn.body, elided_res_slots, elided_res_rels)

        if synthesized:
            for name in sorted(synthesized.keys()):
                twin = synthesized[name]
                self._module.function_decls.append(
                    IRFunctionDecl(
                        name=twin.name,
                        return_type=twin.return_type,
                        params=deepcopy(twin.params),
                        is_static=twin.is_static,
                    )
                )
                self._module.function_defs.append(twin)

    @classmethod
    def _field_loaded_from_param(cls, expr: IRNode | None, param_name: str) -> str | None:
        """Return field name if ``expr`` loads ``param->F`` or ``param->F[...]``, else None."""
        cur = cls.unwrap_cast(expr)
        if isinstance(cur, IRIndex):
            cur = cls.unwrap_cast(cur.obj)
        if isinstance(cur, IRFieldAccess) and cur.arrow:
            base = cls.unwrap_cast(cur.obj)
            if isinstance(base, IRVar) and base.name == param_name:
                return cur.field
        return None

    @classmethod
    def _matches_retaining_getter(cls, fn: IRFunctionDef) -> str | None:
        """Return the loaded field name (or '' for NULL-only) if every non-NULL return in fn
        retains a field-loaded local temp directly before returning it; otherwise None."""
        if not isinstance(fn.body, IRBlock) or not fn.params:
            return None
        self_param = fn.params[0].name

        # Getter must not mutate state or call arbitrary functions (only ARC retain or error raise)
        for node in IRNode.walk_value(fn.body):
            if isinstance(node, IRCall):
                if not isinstance(node.callee, str):
                    return None
                if node.callee not in _ARC_RETAIN_HELPERS and node.callee != "__btrc_error_raise":
                    return None
            elif isinstance(node, IRAddressOf):
                inner = cls.unwrap_cast(node.expr)
                if isinstance(inner, (IRFieldAccess, IRDeref, IRIndex)):
                    return None

        # Recursively verify EVERY IRReturn across ALL nested statement lists
        retained_vars: set[str] = set()
        for stmts in cls._iter_statement_lists(fn.body):
            for idx, st in enumerate(stmts):
                if not isinstance(st, IRReturn):
                    continue
                if st.value is None or cls.is_null_literal(st.value):
                    continue
                ret_expr = cls.unwrap_cast(st.value)
                if not isinstance(ret_expr, IRVar):
                    return None
                if idx < 1:
                    return None
                prev_ret = cls.retain_stmt_info(stmts[idx - 1])
                if prev_ret is None or prev_ret[0] != ret_expr.name or prev_ret[1] != "arc":
                    return None
                retained_vars.add(ret_expr.name)

        if not retained_vars:
            return None

        # Check every value assigned/initialized to every returned temp comes from NULL
        # or one single field of self_param.
        loaded_field: str | None = None
        saw_source = False
        for node in IRNode.walk_value(fn.body):
            rhs: IRNode | None = None
            if isinstance(node, IRVarDecl) and node.name in retained_vars:
                if node.init is not None:
                    rhs = node.init
            elif isinstance(node, IRAssign):
                lhs = cls.unwrap_cast(node.target)
                if isinstance(lhs, IRVar) and lhs.name in retained_vars:
                    rhs = node.value
            elif isinstance(node, IRBinOp) and node.op in _ASSIGNMENT_OPS:
                lhs = cls.unwrap_cast(node.left)
                if isinstance(lhs, IRVar) and lhs.name in retained_vars:
                    if node.op != "=":
                        return None
                    rhs = node.right
            if rhs is None:
                continue
            saw_source = True
            if cls.is_null_literal(rhs):
                continue
            fld = cls._field_loaded_from_param(rhs, self_param)
            if fld is None:
                return None
            if loaded_field is None:
                loaded_field = fld
            elif loaded_field != fld:
                return None

        if not saw_source:
            return None
        return loaded_field or ""

    @classmethod
    def _make_borrowed_twin(cls, fn: IRFunctionDef, twin_name: str) -> IRFunctionDef:
        twin = deepcopy(fn)
        twin.name = twin_name
        if isinstance(twin.body, IRBlock):
            for stmts in cls._iter_statement_lists(twin.body):
                new_stmts: list[IRNode] = []
                for idx, st in enumerate(stmts):
                    if idx + 1 < len(stmts) and isinstance(stmts[idx + 1], IRReturn):
                        ret_val = cls.unwrap_cast(stmts[idx + 1].value)
                        ret_info = cls.retain_stmt_info(st)
                        if (
                            isinstance(ret_val, IRVar)
                            and ret_info is not None
                            and ret_info[0] == ret_val.name
                            and ret_info[1] == "arc"
                        ):
                            continue
                    new_stmts.append(st)
                stmts[:] = new_stmts
        return twin

    def _rewrite_borrowed_getter_calls(
        self,
        stmts: list[IRNode],
        getters: dict[str, tuple[IRFunctionDef, str]],
        existing_names: set[str],
        synthesized: dict[str, IRFunctionDef],
        facts: FunctionFacts,
        summary: FieldModSummary,
        elided_res_slots: set[str],
        elided_res_rels: set[str],
    ) -> None:
        to_remove: set[int] = set()
        for idx, st in enumerate(stmts):
            assigned = self.extract_stmt_assign(st)
            if assigned is None:
                continue
            lhs = self.unwrap_cast(assigned[0])
            call = assigned[1]
            if not (isinstance(lhs, IRVar) and isinstance(call, IRCall) and isinstance(call.callee, str)):
                continue
            if call.callee not in getters or not call.args:
                continue
            recv = self.unwrap_cast(call.args[0])
            if not isinstance(recv, IRVar) or not facts.is_stable_var(recv.name):
                continue
            res_name = lhs.name
            if not res_name.startswith(_CALL_RESULT_PREFIX) or res_name in facts.escaped:
                continue

            # Find matching ARC release of res_name in the same statement list without crossing labels
            rel_indices: list[int] = []
            rel_tmp: str | None = None
            j = idx + 1
            while j < len(stmts):
                sj = stmts[j]
                if isinstance(sj, IRLabel):
                    break
                triple = self.match_cleanup_triple(stmts, j)
                if triple is not None and triple[0] == res_name and triple[2] == "arc":
                    rel_tmp = triple[1]
                    rel_indices = [j, j + 1, j + 2]
                    break
                rel = self.release_stmt_info(sj)
                if rel is not None and rel[0] == res_name and rel[1] == "arc":
                    rel_indices = [j]
                    break
                # Stop if res_name is reassigned before release
                sj_assign = self.extract_stmt_assign(sj)
                if sj_assign is not None:
                    sj_lhs = self.unwrap_cast(sj_assign[0])
                    if isinstance(sj_lhs, IRVar) and sj_lhs.name == res_name:
                        break
                j += 1

            if not rel_indices:
                continue
            if any(t[1] != "arc" for t in facts.cleanup_triples.get(res_name, ())):
                continue

            # Ensure res_name never escapes (except its own matched cleanup / synthetic stmt_expr result)
            between = stmts[idx + 1 : rel_indices[0]]
            escapes = False
            for bnode in between:
                for node in IRNode.walk_value(bnode):
                    if (
                        isinstance(node, IRReturn)
                        and isinstance(self.unwrap_cast(node.value), IRVar)
                        and self.unwrap_cast(node.value).name == res_name
                    ):
                        escapes = True
                        break
                    if (
                        isinstance(node, IRVarDecl)
                        and node.init is not None
                        and isinstance(self.unwrap_cast(node.init), IRVar)
                        and self.unwrap_cast(node.init).name == res_name
                    ):
                        escapes = True
                        break
                    if (
                        isinstance(node, IRAssign)
                        and isinstance(self.unwrap_cast(node.value), IRVar)
                        and self.unwrap_cast(node.value).name == res_name
                    ):
                        escapes = True
                        break
                    if (
                        isinstance(node, IRBinOp)
                        and node.op == "="
                        and isinstance(self.unwrap_cast(node.right), IRVar)
                        and self.unwrap_cast(node.right).name == res_name
                    ):
                        escapes = True
                        break
                if escapes:
                    break
            if escapes:
                continue

            getter_fn, getter_field = getters[call.callee]
            if self._nodes_modify_field(between, getter_field, summary):
                continue

            twin_name = f"{call.callee}__btrc_borrowed"
            if twin_name not in synthesized and twin_name not in existing_names:
                synthesized[twin_name] = self._make_borrowed_twin(getter_fn, twin_name)
                existing_names.add(twin_name)
            call.callee = twin_name
            to_remove.update(rel_indices)
            elided_res_slots.add(res_name)
            if rel_tmp is not None:
                elided_res_rels.add(rel_tmp)
            self._elided_getters += 1

        if to_remove:
            stmts[:] = [s for i, s in enumerate(stmts) if i not in to_remove]
