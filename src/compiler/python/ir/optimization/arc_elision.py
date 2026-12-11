"""Stage 5 ARC retain and release elision pass (items a-e).

Operates strictly on structured IR nodes inside IROptimizer.optimize after
ErrorEffectAnalysis / ErrorGuardPruner and before dead-declaration pruning and
temporary renumbering. Mirrors src/compiler/btrc/ir/optimization/ArcElision.btrc.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field

from ..nodes import (
    CType,
    IRAddressOf,
    IRAssign,
    IRBinOp,
    IRBlock,
    IRBreak,
    IRCall,
    IRCase,
    IRCast,
    IRCommaExpr,
    IRCompoundLiteral,
    IRContinue,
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
    IRFunctionRef,
    IRGlobalDecl,
    IRGoto,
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
    IRStructDef,
    IRSwitch,
    IRTernary,
    IRUnaryOp,
    IRVar,
    IRVarDecl,
    IRWhile,
)
from .loops import ElementAccessor, ElementAccessors, is_pure_scalar_call

_ARC_RETAIN_HELPERS = frozenset({"__btrc_arc_retain", "__btrc_arc_retain_nonnull", "__btrc_arc_retain_local"})
_STRING_RETAIN_HELPERS = frozenset({"__btrc_string_retain"})
_RETAIN_HELPERS = _ARC_RETAIN_HELPERS | _STRING_RETAIN_HELPERS
_ARC_RELEASE_HELPERS = frozenset(
    {
        "__btrc_arc_release",
        "__btrc_arc_release_acyclic",
        "__btrc_arc_release_acyclic_local",
        "__btrc_arc_release_stack",
        "__btrc_arc_release_nonnull",
        "__btrc_arc_release_acyclic_nonnull",
    }
)
_STRING_RELEASE_HELPERS = frozenset({"__btrc_string_release"})
_RELEASE_HELPERS = _ARC_RELEASE_HELPERS | _STRING_RELEASE_HELPERS
_SAFE_SINGLE_THREADED_EXTERNALS = frozenset(
    {
        "abort",
        "abs",
        "assert",
        "__assert_fail",
        "__assert_rtn",
        "_assert",
        "calloc",
        "ceil",
        "cos",
        "exit",
        "exp",
        "fabs",
        "fflush",
        "floor",
        "fmax",
        "fmin",
        "fprintf",
        "fputs",
        "free",
        "fwrite",
        "isinf",
        "isnan",
        "labs",
        "llabs",
        "log",
        "malloc",
        "memcmp",
        "memcpy",
        "memmove",
        "memset",
        "pow",
        "printf",
        "putchar",
        "puts",
        "realloc",
        "round",
        "sin",
        "snprintf",
        "sqrt",
        "strchr",
        "strcmp",
        "strlen",
        "strncmp",
        "strstr",
        "tan",
        "vsnprintf",
    }
)
_STACK_PROMO_MAX_FIELDS = 16
_STACK_PROMO_MAX_NESTED_FIELDS = 8
_STACK_OBJ_PREFIX = "__btrc_stack_obj_"
_SCOPE_RELEASED_PREFIX = "__btrc_scope_released_"
_STORAGE_RECEIVER_PREFIX = "__btrc_storage_receiver_"
_HANDOFF_PREFIX = "__btrc_call_result_handoff_"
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
    decl_counts: dict[str, int] = field(default_factory=dict)
    occupied: set[str] = field(default_factory=set)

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
    ui_destroy_fns: set[str] = field(default_factory=set)

    @staticmethod
    def _arc_release_is_hook_free(call: IRCall, ui_destroy_fns: set[str] = frozenset()) -> bool:
        """True only when an ARC release explicitly carries a descriptor with ``hook == NULL``
        and a destroy function that does not dispatch a deferred UI destructor."""
        if len(call.args) < 2:
            return False
        desc = ArcElisionPass.unwrap_cast(call.args[1])
        if isinstance(desc, IRAddressOf):
            desc = ArcElisionPass.unwrap_cast(desc.expr)
        if not isinstance(desc, IRCompoundLiteral):
            return False
        hook_null = False
        for field_name, field_value in desc.fields:
            if field_name == "destroy":
                if isinstance(field_value, IRFunctionRef) and field_value.name in ui_destroy_fns:
                    return False
            elif field_name == "hook":
                hook_null = ArcElisionPass.is_null_literal(field_value)
        return hook_null

    @classmethod
    def _is_non_mutating_helper(cls, callee: str, call: IRCall, ui_destroy_fns: set[str] = frozenset()) -> bool:
        if callee in _RETAIN_HELPERS or callee in _STRING_RELEASE_HELPERS:
            return True
        if callee in _ARC_RELEASE_HELPERS:
            return cls._arc_release_is_hook_free(call, ui_destroy_fns)
        if callee in _PURE_BTRC_HELPERS or is_pure_scalar_call(callee):
            return True
        return callee.startswith(("__btrc_div", "__btrc_mod"))

    @classmethod
    def build(cls, module: IRModule, accessors: dict[str, ElementAccessor]) -> FieldModSummary:
        summary = cls()
        defined = {fn.name for fn in module.function_defs if fn.body is not None}
        for fn in module.function_defs:
            if fn.name.endswith("_destroy") and f"{fn.name}_impl" in defined:
                summary.ui_destroy_fns.add(fn.name)
        reverse_callees: dict[str, set[str]] = {name: set() for name in defined}

        for fn in module.function_defs:
            if fn.body is None:
                continue
            fields: set[str] = set()
            calls: set[str] = set()
            opaque = False
            if fn.name in accessors:
                # A checked element accessor stores at most one element of its
                # collection's data and changes no field.
                summary.direct_fields[fn.name] = fields
                summary.callees[fn.name] = calls
                continue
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
                    if cls._is_non_mutating_helper(callee, node, summary.ui_destroy_fns):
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
        if self._is_non_mutating_helper(callee, call, self.ui_destroy_fns):
            return False
        if callee not in self.closed_fields:
            return True
        if callee in self.closed_opaque:
            return True
        if not field_name:
            return bool(self.closed_fields[callee])
        return field_name in self.closed_fields[callee]


class ArcElisionPass:
    """Stage 5 ARC optimization pass (pin/borrow/alias elision, stack promotion, thread-local ARC)."""

    def __init__(self, module: IRModule, accessors: dict[str, ElementAccessor] | None = None) -> None:
        self._module = module
        self._accessors = ElementAccessors.collect(module) if accessors is None else accessors
        self._summary: FieldModSummary | None = None
        self._elided_pins = 0
        self._elided_field_borrows = 0
        self._elided_getters = 0
        self._elided_local_aliases = 0
        self._stack_promoted = 0
        self._local_arc_ops = 0

    @property
    def stats(self) -> dict[str, int]:
        return {
            "pins": self._elided_pins,
            "field_borrows": self._elided_field_borrows,
            "borrowed_getters": self._elided_getters,
            "local_aliases": self._elided_local_aliases,
            "stack_promoted": self._stack_promoted,
            "local_arc_ops": self._local_arc_ops,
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
        summary = FieldModSummary.build(self._module, self._accessors)
        self._summary = summary
        for fn in self._module.function_defs:
            if fn.body is None:
                continue
            if fn.role == "native_adapter":
                self._normalize_native_cleanup_casts(fn)
            if fn.name in summary.destructor_reachable:
                continue
            self._optimize_function(fn, summary)
        self._specialize_borrowed_getters(summary)
        self._promote_stack_allocations(summary)
        self._rewrite_thread_local_arc(summary)
        return self._module

    @staticmethod
    def _is_hook_or_destructor(fn: IRFunctionDef) -> bool:
        if (
            fn.name.endswith("_destroy")
            or fn.name.endswith("_destroy_impl")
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
        params = {p.name for p in fn.params}
        facts = FunctionFacts(params=params, occupied=set(params))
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
                facts.occupied.add(node.name)
            elif isinstance(node, IRVarDecl):
                facts.decl_counts[node.name] = facts.decl_counts.get(node.name, 0) + 1
                facts.occupied.add(node.name)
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

    def nodes_modify_field(self, nodes: list[IRNode], field_name: str) -> bool:
        """Whether ``nodes`` may change ``field_name`` of any object, by the summary ``run`` built."""

        if self._summary is None:
            raise ValueError("internal compiler error: ARC field summary read before the pass ran")
        return self._nodes_modify_field(nodes, field_name, self._summary)

    def _stable_field_chain(self, src: IRFieldAccess, facts: FunctionFacts) -> list[str] | None:
        """The fields of ``base->f1->...->fn`` from a stable base variable, or None."""

        fields: list[str] = []
        node: IRNode | None = src
        while isinstance(node, IRFieldAccess) and node.arrow:
            fields.append(node.field)
            node = self.unwrap_cast(node.obj)
        if isinstance(node, IRVar) and facts.is_stable_var(node.name):
            return fields
        return None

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
                chain = self._stable_field_chain(src, facts)
                if chain is not None:
                    between = stmts[src_idx + 1 : idx] + stmts[idx + 2 : release_indices[0]]
                    if not any(self._nodes_modify_field(between, name, summary) for name in chain):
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
                chain = self._stable_field_chain(src, facts)
                if chain is not None:
                    between = exprs[src_idx + 1 : idx] + exprs[idx + 2 : release_indices[0]]
                    if not any(self._nodes_modify_field(between, name, summary) for name in chain):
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

    # -- native adapter cleanup cast normalization ------------------------------

    def _normalize_native_cleanup_casts(self, fn: IRFunctionDef) -> None:
        """Insert explicit cast on native_adapter unwind cleanup loads whose slot
        has a different C type (e.g. ``const void*`` typedef into ``struct __btrc_native_*``)."""
        if fn.body is None:
            return
        local_types: dict[str, str] = {param.name: param.c_type.text for param in fn.params}
        for node in IRNode.walk_value(fn.body):
            if isinstance(node, IRVarDecl):
                t = node.c_type.text
                if node.name in local_types and local_types[node.name] != t:
                    local_types[node.name] = ""
                elif node.name not in local_types:
                    local_types[node.name] = t
        for stmts in self._iter_statement_lists(fn.body):
            for st in stmts:
                if (
                    isinstance(st, IRVarDecl)
                    and st.name.startswith(_SCOPE_RELEASED_PREFIX)
                    and st.c_type.text.startswith("struct __btrc_native_")
                    and isinstance(st.init, IRVar)
                ):
                    src_type = local_types.get(st.init.name, "")
                    if src_type and src_type != st.c_type.text:
                        st.init = IRCast(target_type=CType(text=st.c_type.text), expr=st.init)

    # -- C type spelling helpers ------------------------------------------------

    @staticmethod
    def _is_c_ident(text: str) -> bool:
        if not text:
            return False
        first = text[0]
        if not (("A" <= first <= "Z") or ("a" <= first <= "z") or first == "_"):
            return False
        return all("A" <= ch <= "Z" or "a" <= ch <= "z" or "0" <= ch <= "9" or ch == "_" for ch in text[1:])

    @staticmethod
    def _extract_c_identifiers(text: str) -> list[str]:
        tokens: list[str] = []
        n = len(text)
        i = 0
        while i < n:
            ch = text[i]
            if ("A" <= ch <= "Z") or ("a" <= ch <= "z") or ch == "_":
                start = i
                i += 1
                while i < n:
                    c = text[i]
                    if ("A" <= c <= "Z") or ("a" <= c <= "z") or ("0" <= c <= "9") or c == "_":
                        i += 1
                    else:
                        break
                tokens.append(text[start:i])
            else:
                i += 1
        return tokens

    @classmethod
    def _strip_class_ptr_type(cls, text: str) -> str:
        s = text.strip()
        if not s.endswith("*"):
            return ""
        s = s[:-1].strip()
        if s.endswith(" const"):
            s = s[:-6].strip()
        while s.startswith("const "):
            s = s[6:].strip()
        if s.startswith("struct "):
            s = s[7:].strip()
        return s if cls._is_c_ident(s) else ""

    @classmethod
    def _strip_class_value_type(cls, text: str) -> str:
        s = text.strip()
        if s.endswith(" const"):
            s = s[:-6].strip()
        while s.startswith("const "):
            s = s[6:].strip()
        if s.startswith("struct "):
            s = s[7:].strip()
        return s if cls._is_c_ident(s) else ""

    # -- escape-analysis stack promotion ----------------------------------------

    @classmethod
    def _collect_non_loop_blocks(cls, root: IRNode | None) -> list[IRBlock]:
        """Collect IRBlocks reachable without entering any loop, switch, or stmt-expr."""
        blocks: list[IRBlock] = []
        if not isinstance(root, IRBlock):
            return blocks
        stack: list[IRNode] = [root]
        while stack:
            cur = stack.pop()
            if isinstance(cur, IRBlock):
                blocks.append(cur)
                for st in reversed(cur.stmts):
                    if isinstance(st, (IRBlock, IRIf)):
                        stack.append(st)
            elif isinstance(cur, IRIf):
                if cur.else_block is not None:
                    stack.append(cur.else_block)
                if cur.then_block is not None:
                    stack.append(cur.then_block)
        return blocks

    @staticmethod
    def _has_user_label(root: IRNode) -> bool:
        for node in IRNode.walk_value(root):
            if isinstance(node, IRLabel) and not node.name.startswith("__btrc_"):
                return True
        return False

    @staticmethod
    def _collect_decl_counts_and_occupied(fn: IRFunctionDef) -> tuple[dict[str, int], set[str]]:
        decl_counts: dict[str, int] = {}
        occupied: set[str] = {p.name for p in fn.params}
        if fn.body is None:
            return decl_counts, occupied
        for node in IRNode.walk_value(fn.body):
            if isinstance(node, IRVarDecl):
                decl_counts[node.name] = decl_counts.get(node.name, 0) + 1
                occupied.add(node.name)
            elif isinstance(node, IRVar):
                occupied.add(node.name)
        return decl_counts, occupied

    @classmethod
    def _collect_alias_temp_assignments(
        cls,
        root: IRNode,
        ignored_stmt_ids: set[int],
    ) -> dict[str, list[IRNode]]:
        """Collect non-NULL RHS values assigned to compiler operand/storage-receiver temps in ``root``."""
        assignments: dict[str, list[IRNode]] = {}

        def visit(node: IRNode | None) -> None:
            if node is None or id(node) in ignored_stmt_ids:
                return
            if isinstance(node, IRVarDecl):
                if (
                    node.name.startswith((_OPERAND_PREFIX, _STORAGE_RECEIVER_PREFIX))
                    and node.init is not None
                    and not cls.is_null_literal(node.init)
                ):
                    assignments.setdefault(node.name, []).append(node.init)
                visit(node.init)
                return
            if isinstance(node, IRAssign):
                lhs = cls.unwrap_cast(node.target)
                if (
                    isinstance(lhs, IRVar)
                    and lhs.name.startswith((_OPERAND_PREFIX, _STORAGE_RECEIVER_PREFIX))
                    and not cls.is_null_literal(node.value)
                ):
                    assignments.setdefault(lhs.name, []).append(node.value)
                visit(node.target)
                visit(node.value)
                return
            if isinstance(node, IRBinOp) and node.op in _ASSIGNMENT_OPS:
                lhs = cls.unwrap_cast(node.left)
                if (
                    isinstance(lhs, IRVar)
                    and lhs.name.startswith((_OPERAND_PREFIX, _STORAGE_RECEIVER_PREFIX))
                    and (node.op != "=" or not cls.is_null_literal(node.right))
                ):
                    assignments.setdefault(lhs.name, []).append(node.right if node.op == "=" else node)
                visit(node.left)
                visit(node.right)
                return
            if isinstance(node, (IRBlock, IRStmtExpr)):
                for st in node.stmts:
                    visit(st)
                if isinstance(node, IRStmtExpr):
                    visit(node.result)
                return
            if isinstance(node, IRCase):
                visit(node.value)
                for st in node.body:
                    visit(st)
                return
            if isinstance(node, IRIf):
                visit(node.condition)
                visit(node.then_block)
                visit(node.else_block)
                return
            if isinstance(node, (IRWhile, IRDoWhile)):
                visit(node.condition)
                visit(node.body)
                return
            if isinstance(node, IRFor):
                visit(node.init)
                visit(node.condition)
                visit(node.update)
                visit(node.body)
                return
            if isinstance(node, IRSwitch):
                visit(node.value)
                for c in node.cases:
                    visit(c)
                return
            if isinstance(node, IRExprStmt):
                visit(node.expr)
                return
            if isinstance(node, IRReturn):
                visit(node.value)
                return
            if isinstance(node, IRBinOp):
                visit(node.left)
                visit(node.right)
                return
            if isinstance(node, IRCommaExpr):
                for e in node.expressions:
                    visit(e)
                return
            if isinstance(node, IRUnaryOp):
                visit(node.operand)
                return
            if isinstance(node, IRCall):
                if isinstance(node.callee, IRNode):
                    visit(node.callee)
                for a in node.args:
                    visit(a)
                return
            if isinstance(node, (IRCast, IRAddressOf, IRDeref)):
                visit(node.expr)
                return
            if isinstance(node, IRTernary):
                visit(node.condition)
                visit(node.true_expr)
                visit(node.false_expr)
                return
            if isinstance(node, IRIndex):
                visit(node.obj)
                visit(node.index)
                return
            if isinstance(node, IRFieldAccess):
                visit(node.obj)
                return
            if isinstance(node, IRInitializerList):
                for e in node.elements:
                    visit(e)
                return
            if isinstance(node, IRCompoundLiteral):
                for _fn, val in node.fields:
                    visit(val)
                return
            if isinstance(node, IRDesignation):
                visit(node.index)
                visit(node.value)

        visit(root)
        return assignments

    @staticmethod
    def _resolve_safe_alias_temps(
        assignments: dict[str, list[IRNode]],
        target: str,
        facts: FunctionFacts,
    ) -> set[str]:
        group: set[str] = {target}
        aliases: set[str] = set()
        if not assignments:
            return aliases
        changed = True
        while changed:
            changed = False
            for name in sorted(assignments):
                if name in aliases or name in facts.escaped or name in facts.directly_released:
                    continue
                rhs_list = assignments[name]
                if rhs_list and all(isinstance(r, IRVar) and r.name in group for r in rhs_list):
                    aliases.add(name)
                    group.add(name)
                    changed = True
        return aliases

    @classmethod
    def _collect_safe_alias_temps(
        cls,
        root: IRNode,
        target: str,
        facts: FunctionFacts,
        ignored_stmt_ids: set[int],
    ) -> set[str]:
        """Return compiler temps (``__btrc_call_operand_*`` / ``__btrc_storage_receiver_*``)
        whose every non-NULL assignment in ``root`` copies directly from ``target`` or another safe alias."""
        assignments = cls._collect_alias_temp_assignments(root, ignored_stmt_ids)
        return cls._resolve_safe_alias_temps(assignments, target, facts)

    @classmethod
    def _node_escapes_group(
        cls,
        node: IRNode | None,
        role: str,
        group: set[str],
        safe_aliases: set[str],
        class_name: str,
        defined_fns: dict[str, IRFunctionDef],
        ignored_stmt_ids: set[int],
        non_escaping_params: set[tuple[str, int]] | None,
        deps: set[tuple[str, int]] | None,
    ) -> bool:
        """Return True if any variable in ``group`` is used in an escaping position."""
        if node is None or id(node) in ignored_stmt_ids:
            return False
        if isinstance(node, IRVar):
            if node.name not in group:
                return False
            if role in ("field_obj", "condition", "binop_cmp", "unary_not", "expr_stmt", "void_cast", "assign_value"):
                return False
            return not (role == "assign_target" and node.name in safe_aliases)
        if isinstance(node, (IRBlock, IRStmtExpr)):
            for st in node.stmts:
                if cls._node_escapes_group(
                    st,
                    "other",
                    group,
                    safe_aliases,
                    class_name,
                    defined_fns,
                    ignored_stmt_ids,
                    non_escaping_params,
                    deps,
                ):
                    return True
            if isinstance(node, IRStmtExpr):
                return cls._node_escapes_group(
                    node.result,
                    "other",
                    group,
                    safe_aliases,
                    class_name,
                    defined_fns,
                    ignored_stmt_ids,
                    non_escaping_params,
                    deps,
                )
            return False
        if isinstance(node, IRCase):
            if cls._node_escapes_group(
                node.value,
                "other",
                group,
                safe_aliases,
                class_name,
                defined_fns,
                ignored_stmt_ids,
                non_escaping_params,
                deps,
            ):
                return True
            for st in node.body:
                if cls._node_escapes_group(
                    st,
                    "other",
                    group,
                    safe_aliases,
                    class_name,
                    defined_fns,
                    ignored_stmt_ids,
                    non_escaping_params,
                    deps,
                ):
                    return True
            return False
        if isinstance(node, IRExprStmt):
            return cls._node_escapes_group(
                node.expr,
                "expr_stmt",
                group,
                safe_aliases,
                class_name,
                defined_fns,
                ignored_stmt_ids,
                non_escaping_params,
                deps,
            )
        if isinstance(node, IRVarDecl):
            init_role = "assign_value" if node.name in safe_aliases else "other"
            return cls._node_escapes_group(
                node.array_size,
                "other",
                group,
                safe_aliases,
                class_name,
                defined_fns,
                ignored_stmt_ids,
                non_escaping_params,
                deps,
            ) or cls._node_escapes_group(
                node.init,
                init_role,
                group,
                safe_aliases,
                class_name,
                defined_fns,
                ignored_stmt_ids,
                non_escaping_params,
                deps,
            )
        if isinstance(node, IRAssign):
            is_safe_alias_copy = isinstance(node.target, IRVar) and node.target.name in safe_aliases
            t_role = "assign_target" if is_safe_alias_copy else "other"
            v_role = "assign_value" if is_safe_alias_copy else "other"
            return cls._node_escapes_group(
                node.target,
                t_role,
                group,
                safe_aliases,
                class_name,
                defined_fns,
                ignored_stmt_ids,
                non_escaping_params,
                deps,
            ) or cls._node_escapes_group(
                node.value,
                v_role,
                group,
                safe_aliases,
                class_name,
                defined_fns,
                ignored_stmt_ids,
                non_escaping_params,
                deps,
            )
        if isinstance(node, IRBinOp):
            if node.op == "=":
                is_safe_alias_copy = isinstance(node.left, IRVar) and node.left.name in safe_aliases
                l_role = "assign_target" if is_safe_alias_copy else "other"
                r_role = "assign_value" if is_safe_alias_copy else "other"
            elif node.op in ("==", "!=", "&&", "||"):
                l_role = r_role = "binop_cmp"
            else:
                l_role = r_role = "other"
            return cls._node_escapes_group(
                node.left,
                l_role,
                group,
                safe_aliases,
                class_name,
                defined_fns,
                ignored_stmt_ids,
                non_escaping_params,
                deps,
            ) or cls._node_escapes_group(
                node.right,
                r_role,
                group,
                safe_aliases,
                class_name,
                defined_fns,
                ignored_stmt_ids,
                non_escaping_params,
                deps,
            )
        if isinstance(node, IRUnaryOp):
            op_role = "unary_not" if node.op == "!" else "other"
            return cls._node_escapes_group(
                node.operand,
                op_role,
                group,
                safe_aliases,
                class_name,
                defined_fns,
                ignored_stmt_ids,
                non_escaping_params,
                deps,
            )
        if isinstance(node, IRFieldAccess):
            obj_role = "field_obj" if (node.arrow and role != "addr_expr") else "other"
            return cls._node_escapes_group(
                node.obj,
                obj_role,
                group,
                safe_aliases,
                class_name,
                defined_fns,
                ignored_stmt_ids,
                non_escaping_params,
                deps,
            )
        if isinstance(node, IRAddressOf):
            return cls._node_escapes_group(
                node.expr,
                "addr_expr",
                group,
                safe_aliases,
                class_name,
                defined_fns,
                ignored_stmt_ids,
                non_escaping_params,
                deps,
            )
        if isinstance(node, IRCast):
            cast_role = "void_cast" if node.target_type.text.strip() == "void" else "other"
            return cls._node_escapes_group(
                node.expr,
                cast_role,
                group,
                safe_aliases,
                class_name,
                defined_fns,
                ignored_stmt_ids,
                non_escaping_params,
                deps,
            )
        if isinstance(node, IRCall):
            if isinstance(node.callee, IRNode):
                if cls._node_escapes_group(
                    node.callee,
                    "other",
                    group,
                    safe_aliases,
                    class_name,
                    defined_fns,
                    ignored_stmt_ids,
                    non_escaping_params,
                    deps,
                ):
                    return True
            callee_fn = defined_fns.get(node.callee) if isinstance(node.callee, str) else None
            for arg_idx, arg in enumerate(node.args):
                if (
                    callee_fn is not None
                    and arg_idx < len(callee_fn.params)
                    and cls._strip_class_ptr_type(callee_fn.params[arg_idx].c_type.text) == class_name
                    and isinstance(arg, IRVar)
                    and arg.name in group
                ):
                    if deps is not None:
                        deps.add((callee_fn.name, arg_idx))
                    elif non_escaping_params is None or (callee_fn.name, arg_idx) not in non_escaping_params:
                        return True
                elif cls._node_escapes_group(
                    arg,
                    "other",
                    group,
                    safe_aliases,
                    class_name,
                    defined_fns,
                    ignored_stmt_ids,
                    non_escaping_params,
                    deps,
                ):
                    return True
            return False
        if isinstance(node, IRIf):
            return (
                cls._node_escapes_group(
                    node.condition,
                    "condition",
                    group,
                    safe_aliases,
                    class_name,
                    defined_fns,
                    ignored_stmt_ids,
                    non_escaping_params,
                    deps,
                )
                or cls._node_escapes_group(
                    node.then_block,
                    "other",
                    group,
                    safe_aliases,
                    class_name,
                    defined_fns,
                    ignored_stmt_ids,
                    non_escaping_params,
                    deps,
                )
                or cls._node_escapes_group(
                    node.else_block,
                    "other",
                    group,
                    safe_aliases,
                    class_name,
                    defined_fns,
                    ignored_stmt_ids,
                    non_escaping_params,
                    deps,
                )
            )
        if isinstance(node, (IRWhile, IRDoWhile)):
            return cls._node_escapes_group(
                node.condition,
                "condition",
                group,
                safe_aliases,
                class_name,
                defined_fns,
                ignored_stmt_ids,
                non_escaping_params,
                deps,
            ) or cls._node_escapes_group(
                node.body,
                "other",
                group,
                safe_aliases,
                class_name,
                defined_fns,
                ignored_stmt_ids,
                non_escaping_params,
                deps,
            )
        if isinstance(node, IRFor):
            return (
                cls._node_escapes_group(
                    node.init,
                    "other",
                    group,
                    safe_aliases,
                    class_name,
                    defined_fns,
                    ignored_stmt_ids,
                    non_escaping_params,
                    deps,
                )
                or cls._node_escapes_group(
                    node.condition,
                    "condition",
                    group,
                    safe_aliases,
                    class_name,
                    defined_fns,
                    ignored_stmt_ids,
                    non_escaping_params,
                    deps,
                )
                or cls._node_escapes_group(
                    node.update,
                    "other",
                    group,
                    safe_aliases,
                    class_name,
                    defined_fns,
                    ignored_stmt_ids,
                    non_escaping_params,
                    deps,
                )
                or cls._node_escapes_group(
                    node.body,
                    "other",
                    group,
                    safe_aliases,
                    class_name,
                    defined_fns,
                    ignored_stmt_ids,
                    non_escaping_params,
                    deps,
                )
            )
        if isinstance(node, IRTernary):
            return (
                cls._node_escapes_group(
                    node.condition,
                    "condition",
                    group,
                    safe_aliases,
                    class_name,
                    defined_fns,
                    ignored_stmt_ids,
                    non_escaping_params,
                    deps,
                )
                or cls._node_escapes_group(
                    node.true_expr,
                    "other",
                    group,
                    safe_aliases,
                    class_name,
                    defined_fns,
                    ignored_stmt_ids,
                    non_escaping_params,
                    deps,
                )
                or cls._node_escapes_group(
                    node.false_expr,
                    "other",
                    group,
                    safe_aliases,
                    class_name,
                    defined_fns,
                    ignored_stmt_ids,
                    non_escaping_params,
                    deps,
                )
            )
        if isinstance(node, IRSwitch):
            if cls._node_escapes_group(
                node.value,
                "other",
                group,
                safe_aliases,
                class_name,
                defined_fns,
                ignored_stmt_ids,
                non_escaping_params,
                deps,
            ):
                return True
            return any(
                cls._node_escapes_group(
                    c,
                    "other",
                    group,
                    safe_aliases,
                    class_name,
                    defined_fns,
                    ignored_stmt_ids,
                    non_escaping_params,
                    deps,
                )
                for c in node.cases
            )
        if isinstance(node, IRReturn):
            return cls._node_escapes_group(
                node.value,
                "other",
                group,
                safe_aliases,
                class_name,
                defined_fns,
                ignored_stmt_ids,
                non_escaping_params,
                deps,
            )
        if isinstance(node, IRCommaExpr):
            return any(
                cls._node_escapes_group(
                    e,
                    "other",
                    group,
                    safe_aliases,
                    class_name,
                    defined_fns,
                    ignored_stmt_ids,
                    non_escaping_params,
                    deps,
                )
                for e in node.expressions
            )
        if isinstance(node, IRDeref):
            return cls._node_escapes_group(
                node.expr,
                "other",
                group,
                safe_aliases,
                class_name,
                defined_fns,
                ignored_stmt_ids,
                non_escaping_params,
                deps,
            )
        if isinstance(node, IRIndex):
            return cls._node_escapes_group(
                node.obj,
                "other",
                group,
                safe_aliases,
                class_name,
                defined_fns,
                ignored_stmt_ids,
                non_escaping_params,
                deps,
            ) or cls._node_escapes_group(
                node.index,
                "other",
                group,
                safe_aliases,
                class_name,
                defined_fns,
                ignored_stmt_ids,
                non_escaping_params,
                deps,
            )
        if isinstance(node, IRSizeof):
            if isinstance(node.operand, IRNode):
                return cls._node_escapes_group(
                    node.operand,
                    "other",
                    group,
                    safe_aliases,
                    class_name,
                    defined_fns,
                    ignored_stmt_ids,
                    non_escaping_params,
                    deps,
                )
            return False
        if isinstance(node, IRInitializerList):
            return any(
                cls._node_escapes_group(
                    e,
                    "other",
                    group,
                    safe_aliases,
                    class_name,
                    defined_fns,
                    ignored_stmt_ids,
                    non_escaping_params,
                    deps,
                )
                for e in node.elements
            )
        if isinstance(node, IRCompoundLiteral):
            return any(
                cls._node_escapes_group(
                    val,
                    "other",
                    group,
                    safe_aliases,
                    class_name,
                    defined_fns,
                    ignored_stmt_ids,
                    non_escaping_params,
                    deps,
                )
                for _f, val in node.fields
            )
        if isinstance(node, IRDesignation):
            return cls._node_escapes_group(
                node.index,
                "other",
                group,
                safe_aliases,
                class_name,
                defined_fns,
                ignored_stmt_ids,
                non_escaping_params,
                deps,
            ) or cls._node_escapes_group(
                node.value,
                "other",
                group,
                safe_aliases,
                class_name,
                defined_fns,
                ignored_stmt_ids,
                non_escaping_params,
                deps,
            )
        if isinstance(node, (IRObjectiveCAutoreleasePool, IRObjectiveCBlock)):
            return cls._node_escapes_group(
                node.body,
                "other",
                group,
                safe_aliases,
                class_name,
                defined_fns,
                ignored_stmt_ids,
                non_escaping_params,
                deps,
            )
        if isinstance(node, IRObjectiveCExceptionBoundary):
            return cls._node_escapes_group(
                node.body,
                "other",
                group,
                safe_aliases,
                class_name,
                defined_fns,
                ignored_stmt_ids,
                non_escaping_params,
                deps,
            ) or cls._node_escapes_group(
                node.failure,
                "other",
                group,
                safe_aliases,
                class_name,
                defined_fns,
                ignored_stmt_ids,
                non_escaping_params,
                deps,
            )
        if isinstance(node, IRCxxExceptionBoundary):
            return (
                cls._node_escapes_group(
                    node.body,
                    "other",
                    group,
                    safe_aliases,
                    class_name,
                    defined_fns,
                    ignored_stmt_ids,
                    non_escaping_params,
                    deps,
                )
                or cls._node_escapes_group(
                    node.failure,
                    "other",
                    group,
                    safe_aliases,
                    class_name,
                    defined_fns,
                    ignored_stmt_ids,
                    non_escaping_params,
                    deps,
                )
                or cls._node_escapes_group(
                    node.allocation_failure,
                    "other",
                    group,
                    safe_aliases,
                    class_name,
                    defined_fns,
                    ignored_stmt_ids,
                    non_escaping_params,
                    deps,
                )
            )
        if isinstance(node, IRCxxDelete):
            return cls._node_escapes_group(
                node.value,
                "other",
                group,
                safe_aliases,
                class_name,
                defined_fns,
                ignored_stmt_ids,
                non_escaping_params,
                deps,
            )
        if isinstance(node, (IRCxxNew, IRObjectiveCMessage)):
            if isinstance(node, IRObjectiveCMessage) and cls._node_escapes_group(
                node.receiver,
                "other",
                group,
                safe_aliases,
                class_name,
                defined_fns,
                ignored_stmt_ids,
                non_escaping_params,
                deps,
            ):
                return True
            return any(
                cls._node_escapes_group(
                    a,
                    "other",
                    group,
                    safe_aliases,
                    class_name,
                    defined_fns,
                    ignored_stmt_ids,
                    non_escaping_params,
                    deps,
                )
                for a in node.args
            )
        return False

    def _compute_non_escaping_params(
        self,
        defined_fns: dict[str, IRFunctionDef],
        summary: FieldModSummary,
    ) -> set[tuple[str, int]]:
        """Greatest fixed point of (fn_name, param_index) pairs whose pointer parameter never escapes."""
        candidates: set[tuple[str, int]] = set()
        param_deps: dict[tuple[str, int], set[tuple[str, int]]] = {}
        empty_ignored: set[int] = set()
        for fn in self._module.function_defs:
            if fn.body is None or fn.name in summary.destructor_reachable or fn.role != "":
                continue
            class_params: list[tuple[int, str, str]] = []
            for p_idx, param in enumerate(fn.params):
                cls_name = self._strip_class_ptr_type(param.c_type.text)
                if cls_name:
                    class_params.append((p_idx, param.name, cls_name))
            if not class_params:
                continue
            facts = self._collect_var_facts(fn)
            decl_counts = facts.decl_counts
            used_params: list[tuple[int, str, str]] = []
            for p_idx, pname, cls_name in class_params:
                if (
                    pname in facts.escaped
                    or pname in facts.non_cleanup_assigned
                    or pname in facts.directly_released
                    or decl_counts.get(pname, 0) > 0
                ):
                    continue
                if facts.var_use_counts.get(pname, 0) == 0:
                    key = (fn.name, p_idx)
                    candidates.add(key)
                    param_deps[key] = set()
                else:
                    used_params.append((p_idx, pname, cls_name))
            if not used_params:
                continue
            assignments = self._collect_alias_temp_assignments(fn.body, empty_ignored)
            for p_idx, pname, cls_name in used_params:
                safe_aliases = self._resolve_safe_alias_temps(assignments, pname, facts)
                deps: set[tuple[str, int]] = set()
                if not self._node_escapes_group(
                    fn.body,
                    "other",
                    {pname} | safe_aliases,
                    safe_aliases,
                    cls_name,
                    defined_fns,
                    empty_ignored,
                    None,
                    deps,
                ):
                    key = (fn.name, p_idx)
                    candidates.add(key)
                    param_deps[key] = deps

        changed = True
        while changed:
            changed = False
            for key in list(candidates):
                if any(dep not in candidates for dep in param_deps[key]):
                    candidates.remove(key)
                    changed = True
        return candidates

    def _collect_stack_promotable_classes(
        self,
        defined_fns: dict[str, IRFunctionDef],
        struct_by_name: dict[str, IRStructDef],
        global_by_name: dict[str, IRGlobalDecl],
        non_escaping_params: set[tuple[str, int]],
    ) -> dict[str, tuple[IRFunctionDef, IRFunctionDef, IRGlobalDecl]]:
        """Return ``cls_name -> (fn_new, fn_destroy, arc_type_global)`` for classes eligible for stack promotion."""
        result: dict[str, tuple[IRFunctionDef, IRFunctionDef, IRGlobalDecl]] = {}
        for fn in self._module.function_defs:
            if fn.body is None or not fn.name.endswith("_new") or fn.name.startswith("__btrc_"):
                continue
            cls_name = fn.name[:-4]
            if not self._is_c_ident(cls_name) or cls_name in result:
                continue
            if (
                fn.role != ""
                or fn.may_throw
                or fn.error_exit != ""
                or fn.error_state != ""
                or not isinstance(fn.body, IRBlock)
                or len(fn.body.stmts) != 3
                or self._strip_class_ptr_type(fn.return_type.text) != cls_name
            ):
                continue
            # Verify exact compiler-generated calloc + init + return shape
            s0, s1, s2 = fn.body.stmts
            if not (
                isinstance(s0, IRVarDecl)
                and s0.name == "self"
                and self._strip_class_ptr_type(s0.c_type.text) == cls_name
            ):
                continue
            s0_init = self.unwrap_cast(s0.init)
            if not (isinstance(s0_init, IRCall) and s0_init.callee == "__btrc_safe_calloc" and len(s0_init.args) == 2):
                continue
            if not (
                isinstance(s1, IRExprStmt)
                and isinstance(s1.expr, IRCall)
                and s1.expr.callee == f"{cls_name}_init"
                and s1.expr.unwind == ""
                and len(s1.expr.args) == 1 + len(fn.params)
            ):
                continue
            init_arg0 = self.unwrap_cast(s1.expr.args[0])
            if not (isinstance(init_arg0, IRVar) and init_arg0.name == "self"):
                continue
            args_match = True
            for k, param in enumerate(fn.params):
                ak = self.unwrap_cast(s1.expr.args[k + 1])
                if not (isinstance(ak, IRVar) and ak.name == param.name):
                    args_match = False
                    break
            if not args_match:
                continue
            if not (
                isinstance(s2, IRReturn)
                and isinstance(self.unwrap_cast(s2.value), IRVar)
                and self.unwrap_cast(s2.value).name == "self"
            ):
                continue

            # Verify Class_init is non-throwing and does not escape self
            fn_init = defined_fns.get(f"{cls_name}_init")
            if (
                fn_init is None
                or not isinstance(fn_init.body, IRBlock)
                or fn_init.role != ""
                or fn_init.may_throw
                or fn_init.error_exit != ""
                or fn_init.return_type.text != "void"
                or len(fn_init.params) != 1 + len(fn.params)
                or self._strip_class_ptr_type(fn_init.params[0].c_type.text) != cls_name
                or (fn_init.name, 0) not in non_escaping_params
            ):
                continue
            init_has_error = False
            for node in IRNode.walk_value(fn_init.body):
                if isinstance(node, IRCall) and (node.unwind != "" or node.callee == "__btrc_error_raise"):
                    init_has_error = True
                    break
            if init_has_error:
                continue

            # Verify Class_destroy ends with free(self) and has no early returns or other free(self)
            fn_destroy = defined_fns.get(f"{cls_name}_destroy")
            if (
                fn_destroy is None
                or fn_destroy.role != "destroy"
                or not isinstance(fn_destroy.body, IRBlock)
                or len(fn_destroy.params) != 1
                or len(fn_destroy.body.stmts) < 2
            ):
                continue
            d_stmts = fn_destroy.body.stmts
            if not (isinstance(d_stmts[0], IRVarDecl) and d_stmts[0].name == "self"):
                continue
            d_last = d_stmts[-1]
            if not (
                isinstance(d_last, IRExprStmt)
                and isinstance(d_last.expr, IRCall)
                and d_last.expr.callee == "free"
                and len(d_last.expr.args) == 1
                and isinstance(self.unwrap_cast(d_last.expr.args[0]), IRVar)
                and self.unwrap_cast(d_last.expr.args[0]).name == "self"
            ):
                continue
            destroy_bad = False
            for st in d_stmts[:-1]:
                for node in IRNode.walk_value(st):
                    if isinstance(node, IRReturn):
                        destroy_bad = True
                        break
                    if isinstance(node, IRCall) and node.callee in (
                        "__btrc_weak_detach",
                        "btrc_weak_store",
                        "btrc_destroy_on_ui_thread",
                    ):
                        destroy_bad = True
                        break
                    if (
                        isinstance(node, IRCall)
                        and node.callee == "free"
                        and len(node.args) == 1
                        and isinstance(self.unwrap_cast(node.args[0]), IRVar)
                        and self.unwrap_cast(node.args[0]).name == "self"
                    ):
                        destroy_bad = True
                        break
                if destroy_bad:
                    break
            if destroy_bad:
                continue

            # Verify struct definition is bounded and non-polymorphic
            struct_def = struct_by_name.get(cls_name)
            if (
                struct_def is None
                or struct_def.is_union
                or not (1 <= len(struct_def.fields) <= _STACK_PROMO_MAX_FIELDS)
                or struct_def.fields[0].name != "__arc"
                or struct_def.fields[0].c_type.text != "__btrc_arc_header"
            ):
                continue
            struct_ok = True
            for fld in struct_def.fields:
                if fld.array_size is not None or fld.is_unsized_array or fld.name in ("__vtable", "vtable"):
                    struct_ok = False
                    break
                nested_name = self._strip_class_value_type(fld.c_type.text)
                if nested_name and nested_name != "__btrc_arc_header" and nested_name in struct_by_name:
                    nested_s = struct_by_name[nested_name]
                    if (
                        nested_s.is_union
                        or len(nested_s.fields) > _STACK_PROMO_MAX_NESTED_FIELDS
                        or any(nf.array_size is not None or nf.is_unsized_array for nf in nested_s.fields)
                    ):
                        struct_ok = False
                        break
            if not struct_ok:
                continue

            # Verify ARC descriptor is acyclic and implements zero interfaces
            desc = global_by_name.get(f"__btrc_{cls_name}_arc_type")
            if (
                desc is None
                or desc.c_type.text != "const __btrc_arc_type"
                or not isinstance(desc.init, IRInitializerList)
                or len(desc.init.elements) != 7
                or not self.is_null_literal(desc.init.elements[0])
                or not isinstance(desc.init.elements[1], IRFunctionRef)
                or desc.init.elements[1].name != f"{cls_name}_destroy"
                or not isinstance(desc.init.elements[6], IRLiteral)
                or desc.init.elements[6].text != "0"
            ):
                continue
            if (
                f"{cls_name}__btrc_destroy_stack" in defined_fns
                or f"__btrc_{cls_name}_arc_type_stack" in global_by_name
            ):
                continue
            result[cls_name] = (fn, fn_destroy, desc)
        return result

    @classmethod
    def _collect_full_cleanup_triples(
        cls,
        root: IRNode,
        params: set[str],
    ) -> dict[str, list[tuple[IRNode, IRNode, IRNode, str, IRCall]]]:
        triples: dict[str, list[tuple[IRNode, IRNode, IRNode, str, IRCall]]] = {}
        for stmts in cls._iter_statement_lists(root):
            idx = 0
            while idx < len(stmts):
                matched = cls.match_cleanup_triple(stmts, idx)
                if matched is not None:
                    slot_name, tmp_name, _family = matched
                    if slot_name not in params:
                        s0, s1, s2 = stmts[idx], stmts[idx + 1], stmts[idx + 2]
                        if isinstance(s2, IRExprStmt) and isinstance(s2.expr, IRCall):
                            triples.setdefault(slot_name, []).append((s0, s1, s2, tmp_name, s2.expr))
                            idx += 3
                            continue
                idx += 1
        return triples

    @classmethod
    def _update_cleanup_destroy_target(
        cls,
        triples: list[tuple[IRNode, IRNode, IRNode, str, IRCall]],
        stack_destroy_name: str,
    ) -> None:
        for _s0, _s1, _s2, _tmp, call in triples:
            call.callee = "__btrc_arc_release_stack"
            if call.helper_ref == "__btrc_arc_release_acyclic":
                call.helper_ref = "__btrc_arc_release_stack"
            if len(call.args) < 2:
                continue
            desc = cls.unwrap_cast(call.args[1])
            if isinstance(desc, IRAddressOf):
                desc = cls.unwrap_cast(desc.expr)
            if isinstance(desc, IRCompoundLiteral):
                desc.fields = [
                    (fname, IRFunctionRef(name=stack_destroy_name) if fname == "destroy" else val)
                    for fname, val in desc.fields
                ]

    @staticmethod
    def _expr_contains_var(expr: IRNode | None, names: set[str]) -> bool:
        if expr is None:
            return False
        return any(isinstance(node, IRVar) and node.name in names for node in IRNode.walk_value(expr))

    @staticmethod
    def _call_args_safe_for_stack_promo(args: list[IRNode], forbidden_vars: set[str]) -> bool:
        for arg in args:
            for node in IRNode.walk_value(arg):
                if isinstance(node, IRStmtExpr):
                    return False
                if isinstance(node, IRCall) and node.unwind != "":
                    return False
                if isinstance(node, IRVar) and node.name in forbidden_vars:
                    return False
        return True

    @staticmethod
    def _is_straight_line_stmt(stmt: IRNode) -> bool:
        for node in IRNode.walk_value(stmt):
            if isinstance(
                node,
                (
                    IRLabel,
                    IRGoto,
                    IRIf,
                    IRSwitch,
                    IRCase,
                    IRWhile,
                    IRDoWhile,
                    IRFor,
                    IRReturn,
                    IRBreak,
                    IRContinue,
                ),
            ):
                return False
            if isinstance(node, IRCall) and node.unwind != "":
                return False
        return True

    @classmethod
    def _make_stack_destroy_fn(cls, fn_destroy: IRFunctionDef, stack_destroy_name: str) -> IRFunctionDef:
        twin = deepcopy(fn_destroy)
        twin.name = stack_destroy_name
        twin.is_static = True
        twin.archive_export = False
        param0_name = twin.params[0].name
        kept_stmts = list(twin.body.stmts[:-1])
        uses_self = any(
            isinstance(node, IRVar) and node.name == "self" for st in kept_stmts[1:] for node in IRNode.walk_value(st)
        )
        if len(kept_stmts) <= 1 or not uses_self:
            twin.body = IRBlock(stmts=[IRExprStmt(expr=IRVar(name=param0_name))])
        else:
            twin.body = IRBlock(stmts=kept_stmts)
        return twin

    @staticmethod
    def _make_stack_descriptor(desc: IRGlobalDecl, cls_name: str, stack_destroy_name: str) -> IRGlobalDecl:
        elements = deepcopy(desc.init.elements)
        elements[1] = IRFunctionRef(name=stack_destroy_name)
        return IRGlobalDecl(
            c_type=CType(text="const __btrc_arc_type"),
            name=f"__btrc_{cls_name}_arc_type_stack",
            init=IRInitializerList(elements=elements),
            is_static=True,
        )

    def _build_stack_promo_stmts(
        self,
        cls_name: str,
        stack_name: str,
        ptr_name: str,
        is_decl: bool,
        orig_args: list[IRNode],
    ) -> list[IRNode]:
        stack_decl = IRVarDecl(
            c_type=CType(text=cls_name),
            name=stack_name,
            init=IRInitializerList(elements=[IRLiteral(text="0")]),
        )
        addr = IRAddressOf(expr=IRVar(name=stack_name))
        if is_decl:
            ptr_stmt: IRNode = IRVarDecl(c_type=CType(text=f"{cls_name}*"), name=ptr_name, init=addr)
        else:
            ptr_stmt = IRAssign(target=IRVar(name=ptr_name), value=addr)
        init_call = IRExprStmt(expr=IRCall(callee=f"{cls_name}_init", args=[IRVar(name=ptr_name), *orig_args]))
        set_type = IRAssign(
            target=IRFieldAccess(
                obj=IRFieldAccess(obj=IRVar(name=ptr_name), field="__arc", arrow=True),
                field="type",
                arrow=False,
            ),
            value=IRAddressOf(expr=IRVar(name=f"__btrc_{cls_name}_arc_type_stack")),
        )
        return [stack_decl, ptr_stmt, init_call, set_type]

    def _promote_stack_allocations(self, summary: FieldModSummary) -> None:
        """Promote non-escaping acyclic local class allocations from heap calloc/free to stack storage."""
        defined_fns = {fn.name: fn for fn in self._module.function_defs if fn.body is not None}
        struct_by_name = {s.name: s for s in self._module.struct_defs}
        global_by_name = {g.name: g for g in self._module.global_decls}
        non_escaping_params = self._compute_non_escaping_params(defined_fns, summary)
        promotable = self._collect_stack_promotable_classes(
            defined_fns, struct_by_name, global_by_name, non_escaping_params
        )
        if not promotable:
            return

        promotable_new_names = {f"{cls}_new" for cls in promotable}
        promoted_classes: set[str] = set()
        for fn in self._module.function_defs:
            if fn.body is None or not isinstance(fn.body, IRBlock) or fn.name in summary.destructor_reachable:
                continue
            non_loop_blocks = self._collect_non_loop_blocks(fn.body)
            has_candidate = False
            for block in non_loop_blocks:
                for st in block.stmts:
                    if isinstance(st, IRVarDecl) and isinstance(st.init, IRCall):
                        if isinstance(st.init.callee, str) and st.init.callee in promotable_new_names:
                            has_candidate = True
                            break
                    else:
                        assigned = self.extract_stmt_assign(st)
                        if (
                            assigned is not None
                            and isinstance(assigned[1], IRCall)
                            and isinstance(assigned[1].callee, str)
                            and assigned[1].callee in promotable_new_names
                        ):
                            has_candidate = True
                            break
                if has_candidate:
                    break
            if not has_candidate or self._has_user_label(fn.body):
                continue
            facts = self._collect_var_facts(fn)
            decl_counts = facts.decl_counts
            occupied = facts.occupied
            full_triples = self._collect_full_cleanup_triples(fn.body, facts.params)
            stack_counter = 1

            for block in non_loop_blocks:
                stmts = block.stmts
                new_stmts: list[IRNode] = []
                idx = 0
                changed_block = False
                while idx < len(stmts):
                    st = stmts[idx]
                    matched_shape = 0
                    cls_name = ""
                    local_name = ""
                    call_node: IRCall | None = None
                    res_name = ""
                    res_is_decl = False
                    res_triples: list[tuple[IRNode, IRNode, IRNode, str, IRCall]] = []
                    local_decl_stmt: IRNode | None = None

                    if (
                        isinstance(st, IRVarDecl)
                        and not st.is_static
                        and not st.is_extern
                        and not st.is_volatile
                        and not st.effective_is_volatile
                        and not st.is_register
                        and st.name
                        and not st.name.startswith("__btrc_")
                        and isinstance(st.init, IRCall)
                        and isinstance(st.init.callee, str)
                        and st.init.callee.endswith("_new")
                    ):
                        cand_cls = st.init.callee[:-4]
                        if cand_cls in promotable and self._strip_class_ptr_type(st.c_type.text) == cand_cls:
                            matched_shape = 1
                            cls_name = cand_cls
                            local_name = st.name
                            call_node = st.init
                            local_decl_stmt = st
                    else:
                        cand_res = ""
                        cand_call: IRCall | None = None
                        cand_is_decl = False
                        if (
                            isinstance(st, IRVarDecl)
                            and st.name.startswith(_CALL_RESULT_PREFIX)
                            and not st.name.startswith(_HANDOFF_PREFIX)
                            and isinstance(st.init, IRCall)
                            and isinstance(st.init.callee, str)
                            and st.init.callee.endswith("_new")
                        ):
                            cand_res = st.name
                            cand_call = st.init
                            cand_is_decl = True
                        else:
                            assigned = self.extract_stmt_assign(st)
                            if assigned is not None:
                                lhs = self.unwrap_cast(assigned[0])
                                if (
                                    isinstance(lhs, IRVar)
                                    and lhs.name.startswith(_CALL_RESULT_PREFIX)
                                    and not lhs.name.startswith(_HANDOFF_PREFIX)
                                    and isinstance(assigned[1], IRCall)
                                    and isinstance(assigned[1].callee, str)
                                    and assigned[1].callee.endswith("_new")
                                ):
                                    cand_res = lhs.name
                                    cand_call = assigned[1]
                                    cand_is_decl = False

                        if cand_res and cand_call is not None and cand_res not in facts.escaped:
                            cand_cls = cand_call.callee[:-4]
                            if cand_cls in promotable:
                                j = idx + 1
                                while j + 2 < len(stmts):
                                    sj = stmts[j]
                                    a_handoff = self.extract_stmt_assign(sj)
                                    a_clear = self.extract_stmt_assign(stmts[j + 1])
                                    decl_x = stmts[j + 2]
                                    if a_handoff is not None and a_clear is not None and isinstance(decl_x, IRVarDecl):
                                        hlhs = self.unwrap_cast(a_handoff[0])
                                        hrhs = self.unwrap_cast(a_handoff[1])
                                        clhs = self.unwrap_cast(a_clear[0])
                                        dx_init = self.unwrap_cast(decl_x.init)
                                        if (
                                            isinstance(hlhs, IRVar)
                                            and hlhs.name.startswith(_HANDOFF_PREFIX)
                                            and isinstance(hrhs, IRVar)
                                            and hrhs.name == cand_res
                                            and isinstance(clhs, IRVar)
                                            and clhs.name == cand_res
                                            and self.is_null_literal(a_clear[1])
                                            and not decl_x.is_static
                                            and not decl_x.is_extern
                                            and not decl_x.is_volatile
                                            and not decl_x.effective_is_volatile
                                            and not decl_x.is_register
                                            and decl_x.name
                                            and not decl_x.name.startswith("__btrc_")
                                            and self._strip_class_ptr_type(decl_x.c_type.text) == cand_cls
                                            and isinstance(dx_init, IRVar)
                                            and dx_init.name == hlhs.name
                                            and hlhs.name not in facts.escaped
                                            and facts.var_use_counts.get(hlhs.name, 0) == 2
                                        ):
                                            rt = full_triples.get(cand_res, [])
                                            expected_res_uses = (2 if cand_is_decl else 3) + 2 * len(rt)
                                            if facts.var_use_counts.get(cand_res, 0) == expected_res_uses and all(
                                                t[4].callee == "__btrc_arc_release_acyclic"
                                                and t[3] not in facts.escaped
                                                for t in rt
                                            ):
                                                matched_shape = 2
                                                cls_name = cand_cls
                                                local_name = decl_x.name
                                                call_node = cand_call
                                                res_name = cand_res
                                                res_is_decl = cand_is_decl
                                                res_triples = rt
                                                local_decl_stmt = decl_x
                                            break
                                    if not self._is_straight_line_stmt(sj) or self._expr_contains_var(sj, {cand_res}):
                                        break
                                    j += 1

                    can_promote = False
                    x_triples: list[tuple[IRNode, IRNode, IRNode, str, IRCall]] = []
                    if matched_shape != 0 and call_node is not None and local_decl_stmt is not None:
                        forbidden = {local_name} if matched_shape == 1 else {local_name, res_name}
                        x_triples = full_triples.get(local_name, [])
                        if (
                            call_node.unwind == ""
                            and self._call_args_safe_for_stack_promo(call_node.args, forbidden)
                            and decl_counts.get(local_name, 0) == 1
                            and local_name not in facts.params
                            and local_name not in facts.escaped
                            and local_name not in facts.non_cleanup_assigned
                            and local_name not in facts.directly_released
                            and len(x_triples) >= 1
                            and all(
                                t[3].startswith(_SCOPE_RELEASED_PREFIX)
                                and t[4].callee == "__btrc_arc_release_acyclic"
                                and t[3] not in facts.escaped
                                and facts.var_use_counts.get(t[3], 0) == (1 if isinstance(t[0], IRVarDecl) else 2)
                                for t in x_triples
                            )
                        ):
                            ignored_ids: set[int] = {id(local_decl_stmt)}
                            for s0, s1, s2, _tmp, _rcall in x_triples:
                                ignored_ids.add(id(s0))
                                ignored_ids.add(id(s1))
                                ignored_ids.add(id(s2))
                            safe_aliases = self._collect_safe_alias_temps(fn.body, local_name, facts, ignored_ids)
                            if not self._node_escapes_group(
                                fn.body,
                                "other",
                                {local_name} | safe_aliases,
                                safe_aliases,
                                cls_name,
                                defined_fns,
                                ignored_ids,
                                non_escaping_params,
                                None,
                            ):
                                can_promote = True

                    if can_promote and call_node is not None:
                        stack_name = f"{_STACK_OBJ_PREFIX}{stack_counter}"
                        while stack_name in occupied:
                            stack_counter += 1
                            stack_name = f"{_STACK_OBJ_PREFIX}{stack_counter}"
                        stack_counter += 1
                        occupied.add(stack_name)

                        stack_destroy_name = f"{cls_name}__btrc_destroy_stack"
                        if matched_shape == 1:
                            new_stmts.extend(
                                self._build_stack_promo_stmts(cls_name, stack_name, local_name, True, call_node.args)
                            )
                        else:
                            new_stmts.extend(
                                self._build_stack_promo_stmts(
                                    cls_name, stack_name, res_name, res_is_decl, call_node.args
                                )
                            )
                            self._update_cleanup_destroy_target(res_triples, stack_destroy_name)
                        self._update_cleanup_destroy_target(x_triples, stack_destroy_name)
                        promoted_classes.add(cls_name)
                        self._stack_promoted += 1
                        changed_block = True
                        idx += 1
                        continue

                    new_stmts.append(st)
                    idx += 1

                if changed_block:
                    block.stmts = new_stmts

        if not promoted_classes:
            return

        # Synthesize Class__btrc_destroy_stack and __btrc_Class_arc_type_stack in deterministic sorted order.
        for cls_name in sorted(promoted_classes):
            _fn_new, fn_destroy, desc = promotable[cls_name]
            stack_destroy_name = f"{cls_name}__btrc_destroy_stack"
            destroy_twin = self._make_stack_destroy_fn(fn_destroy, stack_destroy_name)
            self._module.function_decls.append(
                IRFunctionDecl(
                    name=destroy_twin.name,
                    return_type=destroy_twin.return_type,
                    params=deepcopy(destroy_twin.params),
                    is_static=True,
                )
            )
            self._module.function_defs.append(destroy_twin)
            self._module.global_decls.append(self._make_stack_descriptor(desc, cls_name, stack_destroy_name))

        # Prune any static Class_new that now has zero remaining references (avoids -Werror=unused-function).
        static_new_names = {f"{cls_name}_new" for cls_name in promoted_classes if promotable[cls_name][0].is_static}
        if static_new_names:
            still_referenced: set[str] = set()
            for root in (*self._module.function_defs, *self._module.global_decls, *self._module.objective_c_classes):
                if isinstance(root, IRFunctionDef) and root.name in static_new_names:
                    continue
                for node in IRNode.walk_value(root):
                    if isinstance(node, IRCall) and isinstance(node.callee, str) and node.callee in static_new_names:
                        still_referenced.add(node.callee)
                    elif isinstance(node, IRFunctionRef) and node.name in static_new_names:
                        still_referenced.add(node.name)
            dead_news = static_new_names - still_referenced
            if dead_news:
                self._module.function_defs = [f for f in self._module.function_defs if f.name not in dead_news]
                self._module.function_decls = [d for d in self._module.function_decls if d.name not in dead_news]

    # -- thread-escape analysis and non-atomic thread-local refcounts -----------

    def _module_eligible_for_thread_local_arc(self, defined_fns: dict[str, IRFunctionDef]) -> bool:
        if not any(name in defined_fns for name in ("main", "btrc_main")):
            return False
        if (
            self._module.error_definitions
            or self._module.archive_error_clauses
            or self._module.native_units
            or self._module.objective_c_classes
        ):
            return False
        for fn in self._module.function_defs:
            if fn.role in ("foreign_entry", "native_adapter"):
                return False
        for g in self._module.global_decls:
            if g.is_extern:
                return False
        for fn in self._module.function_defs:
            if fn.body is None:
                continue
            for node in IRNode.walk_value(fn.body):
                if isinstance(node, IRCall) and isinstance(node.callee, str):
                    callee = node.callee
                    if (
                        callee not in defined_fns
                        and not callee.startswith("__btrc_")
                        and callee not in _SAFE_SINGLE_THREADED_EXTERNALS
                    ):
                        return False
        return True

    @classmethod
    def _check_type_for_abnormal_class_mention(
        cls,
        c_type_text: str,
        is_volatile: bool,
        candidates: set[str],
        escaping: set[str],
        *,
        allow_value: bool,
    ) -> None:
        tokens = cls._extract_c_identifiers(c_type_text)
        has_atomic = "_Atomic" in tokens or "volatile" in tokens
        for tok in tokens:
            if tok not in candidates:
                continue
            if is_volatile or has_atomic:
                escaping.add(tok)
                continue
            ptr_cls = cls._strip_class_ptr_type(c_type_text)
            if ptr_cls == tok:
                continue
            if allow_value and cls._strip_class_value_type(c_type_text) == tok:
                continue
            escaping.add(tok)

    @classmethod
    def _expr_candidate_class(
        cls,
        expr: IRNode | None,
        var_class: dict[str, str],
        stack_val_class: dict[str, str],
        defined_fns: dict[str, IRFunctionDef],
        candidates: set[str],
    ) -> str:
        if expr is None:
            return ""
        if isinstance(expr, IRVar):
            c = var_class.get(expr.name, "")
            return c if c in candidates else ""
        if isinstance(expr, IRCall) and isinstance(expr.callee, str):
            callee_fn = defined_fns.get(expr.callee)
            if callee_fn is not None:
                c = cls._strip_class_ptr_type(callee_fn.return_type.text)
                return c if c in candidates else ""
            return ""
        if isinstance(expr, IRCast):
            c = cls._strip_class_ptr_type(expr.target_type.text)
            return c if c in candidates else ""
        if isinstance(expr, IRAddressOf) and isinstance(expr.expr, IRVar):
            c = stack_val_class.get(expr.expr.name, "")
            return c if c in candidates else ""
        if isinstance(expr, IRTernary):
            tc = cls._expr_candidate_class(expr.true_expr, var_class, stack_val_class, defined_fns, candidates)
            if tc:
                return tc
            return cls._expr_candidate_class(expr.false_expr, var_class, stack_val_class, defined_fns, candidates)
        if isinstance(expr, IRCommaExpr) and expr.expressions:
            return cls._expr_candidate_class(expr.expressions[-1], var_class, stack_val_class, defined_fns, candidates)
        return ""

    @classmethod
    def _mark_subtree_candidate_classes(
        cls,
        root: IRNode | None,
        var_class: dict[str, str],
        stack_val_class: dict[str, str],
        defined_fns: dict[str, IRFunctionDef],
        candidates: set[str],
        escaping: set[str],
        *,
        under_addr_of: bool = False,
    ) -> None:
        if root is None:
            return
        if isinstance(root, IRFieldAccess) and not under_addr_of:
            return
        c = cls._expr_candidate_class(root, var_class, stack_val_class, defined_fns, candidates)
        if c:
            escaping.add(c)
        if isinstance(root, IRAddressOf):
            cls._mark_subtree_candidate_classes(
                root.expr, var_class, stack_val_class, defined_fns, candidates, escaping, under_addr_of=True
            )
            return
        if isinstance(root, IRFieldAccess):
            cls._mark_subtree_candidate_classes(
                root.obj, var_class, stack_val_class, defined_fns, candidates, escaping, under_addr_of=True
            )
            return
        if isinstance(root, (IRCast, IRDeref)):
            cls._mark_subtree_candidate_classes(
                root.expr, var_class, stack_val_class, defined_fns, candidates, escaping, under_addr_of=under_addr_of
            )
            return
        if isinstance(root, IRBinOp):
            cls._mark_subtree_candidate_classes(
                root.left, var_class, stack_val_class, defined_fns, candidates, escaping
            )
            cls._mark_subtree_candidate_classes(
                root.right, var_class, stack_val_class, defined_fns, candidates, escaping
            )
            return
        if isinstance(root, IRUnaryOp):
            cls._mark_subtree_candidate_classes(
                root.operand, var_class, stack_val_class, defined_fns, candidates, escaping
            )
            return
        if isinstance(root, IRTernary):
            cls._mark_subtree_candidate_classes(
                root.condition, var_class, stack_val_class, defined_fns, candidates, escaping
            )
            cls._mark_subtree_candidate_classes(
                root.true_expr, var_class, stack_val_class, defined_fns, candidates, escaping
            )
            cls._mark_subtree_candidate_classes(
                root.false_expr, var_class, stack_val_class, defined_fns, candidates, escaping
            )
            return
        if isinstance(root, IRCommaExpr):
            for elem in root.expressions:
                cls._mark_subtree_candidate_classes(elem, var_class, stack_val_class, defined_fns, candidates, escaping)
            return
        if isinstance(root, IRCall):
            if isinstance(root.callee, IRNode):
                cls._mark_subtree_candidate_classes(
                    root.callee, var_class, stack_val_class, defined_fns, candidates, escaping
                )
            for arg in root.args:
                cls._mark_subtree_candidate_classes(arg, var_class, stack_val_class, defined_fns, candidates, escaping)
            return
        if isinstance(root, IRIndex):
            cls._mark_subtree_candidate_classes(
                root.obj, var_class, stack_val_class, defined_fns, candidates, escaping, under_addr_of=under_addr_of
            )
            cls._mark_subtree_candidate_classes(
                root.index, var_class, stack_val_class, defined_fns, candidates, escaping
            )
            return
        if isinstance(root, IRInitializerList):
            for elem in root.elements:
                cls._mark_subtree_candidate_classes(elem, var_class, stack_val_class, defined_fns, candidates, escaping)
            return
        if isinstance(root, IRCompoundLiteral):
            for _fname, val in root.fields:
                cls._mark_subtree_candidate_classes(val, var_class, stack_val_class, defined_fns, candidates, escaping)
            return
        if isinstance(root, IRDesignation):
            cls._mark_subtree_candidate_classes(
                root.value, var_class, stack_val_class, defined_fns, candidates, escaping
            )
            return
        if isinstance(root, IRStmtExpr):
            for st in root.stmts:
                for sub in IRNode.walk_value(st):
                    sc = cls._expr_candidate_class(sub, var_class, stack_val_class, defined_fns, candidates)
                    if sc:
                        escaping.add(sc)
            cls._mark_subtree_candidate_classes(
                root.result, var_class, stack_val_class, defined_fns, candidates, escaping
            )

    def _rewrite_thread_local_arc(self, summary: FieldModSummary) -> None:
        """Rewrite retain/release on provably thread-local acyclic classes to non-atomic helpers."""
        defined_fns = {fn.name: fn for fn in self._module.function_defs if fn.body is not None}
        if not self._module_eligible_for_thread_local_arc(defined_fns):
            return

        candidates: set[str] = set()
        for g in self._module.global_decls:
            if (
                g.c_type.text == "const __btrc_arc_type"
                and g.name.startswith("__btrc_")
                and g.name.endswith("_arc_type")
                and isinstance(g.init, IRInitializerList)
                and len(g.init.elements) == 7
                and self.is_null_literal(g.init.elements[0])
                and isinstance(g.init.elements[6], IRLiteral)
                and g.init.elements[6].text == "0"
            ):
                cls_name = g.name[len("__btrc_") : -len("_arc_type")]
                if self._is_c_ident(cls_name) and f"{cls_name}_destroy_impl" not in defined_fns:
                    fn_destroy = defined_fns.get(f"{cls_name}_destroy")
                    has_weak_or_ui = (
                        fn_destroy is not None
                        and fn_destroy.body is not None
                        and any(
                            isinstance(n, IRCall) and n.callee in ("__btrc_weak_detach", "btrc_destroy_on_ui_thread")
                            for n in IRNode.walk_value(fn_destroy.body)
                        )
                    )
                    if not has_weak_or_ui:
                        candidates.add(cls_name)
        if not candidates:
            return

        escaping: set[str] = set()

        # 1. Any class appearing in a global variable (other than ARC type descriptors) escapes.
        for g in self._module.global_decls:
            if g.c_type.text == "const __btrc_arc_type":
                continue
            for tok in self._extract_c_identifiers(g.c_type.text):
                if tok in candidates:
                    escaping.add(tok)
            for root in (g.init, g.array_size):
                if root is None:
                    continue
                for node in IRNode.walk_value(root):
                    if isinstance(node, IRCall) and isinstance(node.callee, str) and node.callee.endswith("_new"):
                        c = node.callee[:-4]
                        if c in candidates:
                            escaping.add(c)

        # 2. Any class appearing in ANY struct or tagged-union field (covers spawn envs, lambdas,
        # Mutex, Channel, Atomic, queues, collections, and heap-owned ARC edges) escapes.
        for s in self._module.struct_defs:
            for fld in s.fields:
                for tok in self._extract_c_identifiers(fld.c_type.text):
                    if tok in candidates:
                        escaping.add(tok)
        for tu in self._module.tagged_union_defs:
            for variant in tu.variants:
                for fld in variant.fields:
                    for tok in self._extract_c_identifiers(fld.c_type.text):
                        if tok in candidates:
                            escaping.add(tok)

        # 3. Inspect every function body for casts, &ptr, static locals, indirect/external/edge calls,
        # or implicit pointer conversions that could let a candidate class cross a thread boundary.
        fn_var_classes: dict[str, dict[str, str]] = {}
        for fn in self._module.function_defs:
            self._check_type_for_abnormal_class_mention(
                fn.return_type.text, False, candidates, escaping, allow_value=False
            )
            var_class: dict[str, str] = {}
            stack_val_class: dict[str, str] = {}
            for p in fn.params:
                self._check_type_for_abnormal_class_mention(
                    p.c_type.text, p.is_volatile or p.effective_is_volatile, candidates, escaping, allow_value=False
                )
                pc = self._strip_class_ptr_type(p.c_type.text)
                if pc in candidates:
                    var_class[p.name] = pc
            if fn.body is None:
                continue
            if fn.role in ("destroy", "destructor_hook", "visit"):
                continue
            for node in IRNode.walk_value(fn.body):
                if isinstance(node, IRVarDecl):
                    if node.is_static or node.is_extern:
                        for tok in self._extract_c_identifiers(node.c_type.text):
                            if tok in candidates:
                                escaping.add(tok)
                        continue
                    self._check_type_for_abnormal_class_mention(
                        node.c_type.text,
                        node.is_volatile
                        or node.effective_is_volatile
                        or node.array_size is not None
                        or node.is_unsized_array,
                        candidates,
                        escaping,
                        allow_value=True,
                    )
                    pc = self._strip_class_ptr_type(node.c_type.text)
                    vc = self._strip_class_value_type(node.c_type.text)
                    if node.name in var_class:
                        if var_class[node.name] != pc:
                            if var_class[node.name] in candidates:
                                escaping.add(var_class[node.name])
                            if pc in candidates:
                                escaping.add(pc)
                            var_class[node.name] = ""
                    elif pc in candidates:
                        var_class[node.name] = pc
                    if vc in candidates:
                        stack_val_class[node.name] = vc
            fn_var_classes[fn.name] = var_class

            safe_arc_arg_casts: set[int] = set()
            for node in IRNode.walk_value(fn.body):
                if (
                    isinstance(node, IRCall)
                    and node.callee
                    in (
                        "__btrc_arc_retain",
                        "__btrc_arc_release_acyclic",
                        "__btrc_arc_retain_local",
                        "__btrc_arc_release_acyclic_local",
                        "__btrc_arc_release_stack",
                    )
                    and node.args
                    and isinstance(node.args[0], IRCast)
                ):
                    safe_arc_arg_casts.add(id(node.args[0]))

            for node in IRNode.walk_value(fn.body):
                if isinstance(node, IRAddressOf):
                    inner = self.unwrap_cast(node.expr)
                    if isinstance(inner, IRVar) and var_class.get(inner.name, "") in candidates:
                        escaping.add(var_class[inner.name])
                elif isinstance(node, IRCast):
                    if id(node) in safe_arc_arg_casts:
                        continue
                    src_c = self._expr_candidate_class(node.expr, var_class, stack_val_class, defined_fns, candidates)
                    dst_c = self._strip_class_ptr_type(node.target_type.text)
                    if src_c and dst_c != src_c and node.target_type.text.strip() != "void":
                        escaping.add(src_c)
                elif isinstance(node, IRReturn) and node.value is not None:
                    src_c = self._expr_candidate_class(node.value, var_class, stack_val_class, defined_fns, candidates)
                    if src_c and self._strip_class_ptr_type(fn.return_type.text) != src_c:
                        escaping.add(src_c)
                elif isinstance(node, IRVarDecl) and node.init is not None:
                    src_c = self._expr_candidate_class(node.init, var_class, stack_val_class, defined_fns, candidates)
                    if src_c and self._strip_class_ptr_type(node.c_type.text) != src_c:
                        escaping.add(src_c)
                elif isinstance(node, IRAssign):
                    src_c = self._expr_candidate_class(node.value, var_class, stack_val_class, defined_fns, candidates)
                    if src_c:
                        tgt = self.unwrap_cast(node.target)
                        if not (isinstance(tgt, IRVar) and var_class.get(tgt.name, "") == src_c):
                            escaping.add(src_c)
                elif isinstance(node, IRBinOp) and node.op == "=":
                    src_c = self._expr_candidate_class(node.right, var_class, stack_val_class, defined_fns, candidates)
                    if src_c:
                        tgt = self.unwrap_cast(node.left)
                        if not (isinstance(tgt, IRVar) and var_class.get(tgt.name, "") == src_c):
                            escaping.add(src_c)
                elif isinstance(node, IRCall):
                    if not isinstance(node.callee, str):
                        for arg in node.args:
                            self._mark_subtree_candidate_classes(
                                arg, var_class, stack_val_class, defined_fns, candidates, escaping
                            )
                    elif node.callee in (
                        "__btrc_arc_retain",
                        "__btrc_arc_release_acyclic",
                        "__btrc_arc_retain_local",
                        "__btrc_arc_release_acyclic_local",
                        "__btrc_arc_release_stack",
                    ):
                        for arg in node.args[1:]:
                            self._mark_subtree_candidate_classes(
                                arg, var_class, stack_val_class, defined_fns, candidates, escaping
                            )
                    elif node.callee in defined_fns:
                        callee_fn = defined_fns[node.callee]
                        for i, arg in enumerate(node.args):
                            src_c = self._expr_candidate_class(arg, var_class, stack_val_class, defined_fns, candidates)
                            if src_c and (
                                i >= len(callee_fn.params)
                                or self._strip_class_ptr_type(callee_fn.params[i].c_type.text) != src_c
                            ):
                                escaping.add(src_c)
                    else:
                        for arg in node.args:
                            self._mark_subtree_candidate_classes(
                                arg, var_class, stack_val_class, defined_fns, candidates, escaping
                            )
                elif isinstance(node, IRInitializerList):
                    for elem in node.elements:
                        c = self._expr_candidate_class(elem, var_class, stack_val_class, defined_fns, candidates)
                        if c:
                            escaping.add(c)
                elif isinstance(node, IRCompoundLiteral):
                    for _fname, val in node.fields:
                        c = self._expr_candidate_class(val, var_class, stack_val_class, defined_fns, candidates)
                        if c:
                            escaping.add(c)
                elif isinstance(node, IRDesignation):
                    c = self._expr_candidate_class(node.value, var_class, stack_val_class, defined_fns, candidates)
                    if c:
                        escaping.add(c)

        thread_local = candidates - escaping
        if not thread_local:
            return

        # 4. Rewrite retain/release_acyclic calls on thread-local classes to non-atomic _local helpers.
        for fn in self._module.function_defs:
            if fn.body is None or fn.name in summary.destructor_reachable:
                continue
            var_class = fn_var_classes.get(fn.name)
            if not var_class:
                continue
            for node in IRNode.walk_value(fn.body):
                if not isinstance(node, IRCall) or not isinstance(node.callee, str) or not node.args:
                    continue
                if node.callee == "__btrc_arc_retain" and len(node.args) == 1:
                    arg0 = self.unwrap_cast(node.args[0])
                    if isinstance(arg0, IRVar) and var_class.get(arg0.name, "") in thread_local:
                        node.callee = "__btrc_arc_retain_local"
                        if node.helper_ref == "__btrc_arc_retain":
                            node.helper_ref = "__btrc_arc_retain_local"
                        self._local_arc_ops += 1
                elif node.callee == "__btrc_arc_release_acyclic":
                    arg0 = self.unwrap_cast(node.args[0])
                    if isinstance(arg0, IRVar) and var_class.get(arg0.name, "") in thread_local:
                        node.callee = "__btrc_arc_release_acyclic_local"
                        if node.helper_ref == "__btrc_arc_release_acyclic":
                            node.helper_ref = "__btrc_arc_release_acyclic_local"
                        self._local_arc_ops += 1
