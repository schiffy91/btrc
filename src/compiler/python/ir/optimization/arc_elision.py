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
    IRBlock,
    IRCall,
    IRCast,
    IRDeref,
    IRExprStmt,
    IRFieldAccess,
    IRFor,
    IRFunctionDef,
    IRIf,
    IRIndex,
    IRLiteral,
    IRModule,
    IRNode,
    IRReturn,
    IRStmtExpr,
    IRVar,
    IRVarDecl,
    IRWhile,
)

_RETAIN_HELPERS = frozenset({"__btrc_arc_retain", "__btrc_arc_retain_nonnull"})
_RELEASE_HELPERS = frozenset(
    {
        "__btrc_arc_release",
        "__btrc_arc_release_acyclic",
        "__btrc_arc_release_nonnull",
        "__btrc_arc_release_acyclic_nonnull",
    }
)
_TRY_RETAIN_PREFIX = "__btrc_arc_try_retain"
_KEPT_PREFIX = "__btrc_kept_operand_"
_OPERAND_PREFIX = "__btrc_call_operand_"
_RELEASED_PREFIX = "__btrc_released_operand_"


def _unwrap_cast(node: IRNode | None) -> IRNode | None:
    while isinstance(node, IRCast):
        node = node.expr
    return node


def _is_retain_call(stmt: IRNode) -> str | None:
    if not isinstance(stmt, IRExprStmt) or not isinstance(stmt.expr, IRCall):
        return None
    call = stmt.expr
    if call.callee not in _RETAIN_HELPERS or len(call.args) != 1:
        return None
    arg = _unwrap_cast(call.args[0])
    return arg.name if isinstance(arg, IRVar) else None


def _is_release_call(stmt: IRNode) -> str | None:
    if not isinstance(stmt, IRExprStmt) or not isinstance(stmt.expr, IRCall):
        return None
    call = stmt.expr
    if call.callee not in _RELEASE_HELPERS or not call.args:
        return None
    arg = _unwrap_cast(call.args[0])
    return arg.name if isinstance(arg, IRVar) else None


def _iter_children(node: IRNode):
    for val in vars(node).values():
        if isinstance(val, IRNode):
            yield val
        elif isinstance(val, list):
            for item in val:
                if isinstance(item, IRNode):
                    yield item


def _walk_nodes(root: IRNode | None):
    if root is None:
        return
    stack = [root]
    while stack:
        cur = stack.pop()
        yield cur
        children = list(_iter_children(cur))
        for ch in reversed(children):
            stack.append(ch)


@dataclass
class FieldModSummary:
    """Conservative interprocedural summary of mutated fields and opaque calls."""

    direct_fields: dict[str, set[str]] = field(default_factory=dict)
    opaque_funcs: set[str] = field(default_factory=set)
    callees: dict[str, set[str]] = field(default_factory=dict)
    closed_fields: dict[str, set[str]] = field(default_factory=dict)
    closed_opaque: set[str] = field(default_factory=set)

    @classmethod
    def build(cls, module: IRModule) -> FieldModSummary:
        summary = cls()
        defined = {fn.name for fn in module.function_defs if fn.body is not None}
        for fn in module.function_defs:
            if fn.body is None:
                continue
            fields: set[str] = set()
            calls: set[str] = set()
            opaque = False
            for node in _walk_nodes(fn.body):
                if isinstance(node, IRAssign):
                    tgt = _unwrap_cast(node.target)
                    if isinstance(tgt, IRFieldAccess):
                        fields.add(tgt.field)
                    elif isinstance(tgt, (IRDeref, IRIndex)):
                        opaque = True
                elif isinstance(node, IRCall):
                    callee = node.callee
                    if not isinstance(callee, str):
                        opaque = True
                        continue
                    if callee in _RETAIN_HELPERS or callee in _RELEASE_HELPERS:
                        continue
                    if callee == "__btrc_arc_replace_edge":
                        opaque = True
                    elif callee in defined:
                        calls.add(callee)
                    elif callee.startswith("__btrc_"):
                        if "replace" in callee or "clear" in callee or "destroy" in callee or "free" in callee:
                            opaque = True
                    else:
                        opaque = True
            summary.direct_fields[fn.name] = fields
            summary.callees[fn.name] = calls
            if opaque:
                summary.opaque_funcs.add(fn.name)

        # Fixed-point closure over call graph
        for name in defined:
            summary.closed_fields[name] = set(summary.direct_fields.get(name, set()))
            if name in summary.opaque_funcs:
                summary.closed_opaque.add(name)

        changed = True
        while changed:
            changed = False
            for name in sorted(defined):
                for callee in summary.callees.get(name, ()):
                    if callee in summary.closed_opaque and name not in summary.closed_opaque:
                        summary.closed_opaque.add(name)
                        changed = True
                    cfields = summary.closed_fields.get(callee)
                    if cfields and not cfields.issubset(summary.closed_fields[name]):
                        summary.closed_fields[name].update(cfields)
                        changed = True
        return summary

    def call_may_modify_field(self, callee: str, field_name: str) -> bool:
        if callee in _RETAIN_HELPERS or callee in _RELEASE_HELPERS:
            return False
        if callee not in self.closed_fields:
            return True
        if callee in self.closed_opaque:
            return True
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

    def run(self) -> IRModule:
        summary = FieldModSummary.build(self._module)
        for fn in self._module.function_defs:
            if fn.body is None or self._is_hook_or_destructor(fn):
                continue
            self._optimize_function(fn, summary)
        self._specialize_borrowed_getters(summary)
        return self._module

    @staticmethod
    def _is_hook_or_destructor(fn: IRFunctionDef) -> bool:
        if fn.name.endswith("_destroy") or fn.name.endswith("___del__") or "__btrc_arc_" in fn.name:
            return True
        if fn.body is None:
            return False
        for node in _walk_nodes(fn.body):
            if isinstance(node, IRCall) and isinstance(node.callee, str) and node.callee.startswith(_TRY_RETAIN_PREFIX):
                return True
        return False

    def _collect_var_facts(self, fn: IRFunctionDef) -> tuple[set[str], set[str], set[str]]:
        """Return (escaped_vars, assigned_vars, param_names)."""
        params = {p.name for p in fn.params}
        escaped: set[str] = set()
        assigned: set[str] = set()
        if fn.body is None:
            return escaped, assigned, params
        for node in _walk_nodes(fn.body):
            if isinstance(node, IRAddressOf):
                inner = _unwrap_cast(node.expr)
                if isinstance(inner, IRVar):
                    escaped.add(inner.name)
            elif isinstance(node, IRAssign):
                tgt = _unwrap_cast(node.target)
                if isinstance(tgt, IRVar):
                    assigned.add(tgt.name)
        return escaped, assigned, params

    def _optimize_function(self, fn: IRFunctionDef, summary: FieldModSummary) -> None:
        if fn.body is None:
            return
        escaped, assigned, params = self._collect_var_facts(fn)
        elided_kept_slots: set[str] = set()
        elided_released_vars: set[str] = set()

        # Items a & b: elide redundant pins in IRStmtExpr call boundaries
        for node in _walk_nodes(fn.body):
            if isinstance(node, IRStmtExpr):
                self._elide_stmt_expr_pins(
                    node, escaped, assigned, params, summary, elided_kept_slots, elided_released_vars
                )

        # Item e: elide retain/release on unmutated non-escaping local aliases of parameters
        if isinstance(fn.body, IRBlock):
            self._elide_local_param_aliases(fn.body, escaped, assigned, params, elided_kept_slots)

        if elided_kept_slots or elided_released_vars:
            self._strip_elided_slot_cleanups(fn.body, elided_kept_slots, elided_released_vars)

    def _stmts_modify_field(self, stmts: list[IRNode], field_name: str, summary: FieldModSummary) -> bool:
        for st in stmts:
            for node in _walk_nodes(st):
                if isinstance(node, IRAssign):
                    tgt = _unwrap_cast(node.target)
                    if isinstance(tgt, IRFieldAccess) and tgt.field == field_name:
                        return True
                    if isinstance(tgt, (IRDeref, IRIndex)):
                        return True
                elif isinstance(node, IRCall):
                    if (not isinstance(node.callee, str) or (not isinstance(node.callee, str) or (not isinstance(node.callee, str) or (not isinstance(node.callee, str) or summary.call_may_modify_field(node.callee, field_name))))):
                        return True
        return False

    def _elide_stmt_expr_pins(
        self,
        stmt_expr: IRStmtExpr,
        escaped: set[str],
        assigned: set[str],
        params: set[str],
        summary: FieldModSummary,
        elided_kept_slots: set[str],
        elided_released_vars: set[str],
    ) -> None:
        stmts = stmt_expr.stmts
        operand_sources: dict[str, IRNode] = {}
        for st in stmts:
            if isinstance(st, IRAssign) and isinstance(st.target, IRVar):
                if st.target.name.startswith(_OPERAND_PREFIX):
                    operand_sources[st.target.name] = _unwrap_cast(st.value) or st.value

        to_remove: set[int] = set()
        for idx, st in enumerate(stmts):
            retained_var = _is_retain_call(st)
            if retained_var is None or not retained_var.startswith(_OPERAND_PREFIX):
                continue
            if idx + 1 >= len(stmts):
                continue
            next_st = stmts[idx + 1]
            if not (
                isinstance(next_st, IRAssign)
                and isinstance(next_st.target, IRVar)
                and next_st.target.name.startswith(_KEPT_PREFIX)
                and isinstance(_unwrap_cast(next_st.value), IRVar)
                and _unwrap_cast(next_st.value).name == retained_var
            ):
                continue
            kept_name = next_st.target.name
            src = operand_sources.get(retained_var)
            if src is None:
                continue

            # Find the matching release of kept_name in the same IRStmtExpr
            release_indices: list[int] = []
            rel_var_name: str | None = None
            last_idx = idx + 1
            for j in range(idx + 2, len(stmts)):
                sj = stmts[j]
                if (
                    isinstance(sj, IRAssign)
                    and isinstance(sj.target, IRVar)
                    and sj.target.name.startswith(_RELEASED_PREFIX)
                    and isinstance(_unwrap_cast(sj.value), IRVar)
                    and _unwrap_cast(sj.value).name == kept_name
                ):
                    rel_var_name = sj.target.name
                    release_indices.append(j)
                    last_idx = j
                elif (
                    isinstance(sj, IRAssign)
                    and isinstance(sj.target, IRVar)
                    and sj.target.name == kept_name
                    and (isinstance(_unwrap_cast(sj.value), IRLiteral) and _unwrap_cast(sj.value).text == "NULL")
                ) or (rel_var_name is not None and _is_release_call(sj) == rel_var_name) or _is_release_call(sj) == kept_name:
                    release_indices.append(j)
                    last_idx = j

            if not release_indices:
                continue

            is_item_a = False
            is_item_b = False
            if isinstance(src, IRVar):
                vname = src.name
                if vname not in escaped and (vname not in assigned or vname in params):
                    is_item_a = True
            elif isinstance(src, IRFieldAccess) and src.arrow and isinstance(_unwrap_cast(src.obj), IRVar):
                base_name = _unwrap_cast(src.obj).name
                if base_name not in escaped and (base_name not in assigned or base_name in params):
                    between = stmts[idx + 2 : last_idx]
                    if not self._stmts_modify_field(between, src.field, summary):
                        is_item_b = True

            if not (is_item_a or is_item_b):
                continue

            to_remove.add(idx)
            to_remove.add(idx + 1)
            to_remove.update(release_indices)
            elided_kept_slots.add(kept_name)
            if rel_var_name:
                elided_released_vars.add(rel_var_name)
            if is_item_a:
                self._elided_pins += 1
            else:
                self._elided_field_borrows += 1

        if to_remove:
            stmt_expr.stmts = [s for i, s in enumerate(stmts) if i not in to_remove]

    def _elide_local_param_aliases(
        self,
        block: IRBlock,
        escaped: set[str],
        assigned: set[str],
        params: set[str],
        elided_slots: set[str],
    ) -> None:
        stmts = block.stmts
        to_remove: set[int] = set()
        for idx, st in enumerate(stmts):
            if not isinstance(st, IRVarDecl) or st.init is None:
                continue
            init_var = _unwrap_cast(st.init)
            if not isinstance(init_var, IRVar) or init_var.name not in params:
                continue
            local_name = st.name
            if local_name in escaped or local_name in assigned or init_var.name in escaped or init_var.name in assigned:
                continue
            if idx + 1 >= len(stmts) or _is_retain_call(stmts[idx + 1]) != local_name:
                continue
            # Ensure local_name never escapes via return or field store
            escapes_value = False
            for node in _walk_nodes(block):
                if isinstance(node, IRReturn) and isinstance(_unwrap_cast(node.value), IRVar) and _unwrap_cast(node.value).name == local_name:
                    escapes_value = True
                    break
                if isinstance(node, IRAssign) and isinstance(_unwrap_cast(node.value), IRVar) and _unwrap_cast(node.value).name == local_name:
                    if not (isinstance(node.target, IRVar) and node.target.name.startswith("__btrc_scope_released")):
                        escapes_value = True
                        break
            if escapes_value:
                continue
            to_remove.add(idx + 1)
            elided_slots.add(local_name)
            self._elided_local_aliases += 1
        if to_remove:
            block.stmts = [s for i, s in enumerate(stmts) if i not in to_remove]

    def _strip_elided_slot_cleanups(
        self,
        root: IRNode,
        elided_kept_slots: set[str],
        elided_released_vars: set[str],
    ) -> None:
        all_dead_vars = elided_kept_slots | elided_released_vars

        def rewrite_list(stmts: list[IRNode]) -> list[IRNode]:
            out: list[IRNode] = []
            i = 0
            while i < len(stmts):
                st = stmts[i]
                # Drop VarDecl for dead kept/released temps (keep actual local param aliases)
                if isinstance(st, IRVarDecl) and (
                    st.name in elided_released_vars
                    or (st.name in elided_kept_slots and st.name.startswith(_KEPT_PREFIX))
                ):
                    i += 1
                    continue
                # Drop unwind release block pattern:
                # tmp = slot; slot = NULL; __btrc_arc_release*(tmp, ...);
                if (
                    isinstance(st, IRAssign)
                    and isinstance(st.target, IRVar)
                    and isinstance(_unwrap_cast(st.value), IRVar)
                    and _unwrap_cast(st.value).name in elided_kept_slots
                    and st.target.name.startswith("__btrc_")
                ):
                    tmp_name = st.target.name
                    slot_name = _unwrap_cast(st.value).name
                    if (
                        i + 2 < len(stmts)
                        and isinstance(stmts[i + 1], IRAssign)
                        and isinstance(stmts[i + 1].target, IRVar)
                        and stmts[i + 1].target.name == slot_name
                        and (isinstance(_unwrap_cast(stmts[i + 1].value), IRLiteral) and _unwrap_cast(stmts[i + 1].value).text == "NULL")
                        and _is_release_call(stmts[i + 2]) == tmp_name
                    ):
                        i += 3
                        continue
                # Direct release of an elided slot
                if _is_release_call(st) in all_dead_vars:
                    i += 1
                    continue
                if isinstance(st, IRAssign) and isinstance(st.target, IRVar) and st.target.name in elided_kept_slots and (isinstance(_unwrap_cast(st.value), IRLiteral) and _unwrap_cast(st.value).text == "NULL"):
                    i += 1
                    continue
                self._strip_elided_slot_cleanups(st, elided_kept_slots, elided_released_vars)
                out.append(st)
                i += 1
            return out

        if isinstance(root, (IRBlock, IRStmtExpr)):
            root.stmts = rewrite_list(root.stmts)
        elif isinstance(root, IRIf):
            if root.then_block is not None:
                self._strip_elided_slot_cleanups(root.then_block, elided_kept_slots, elided_released_vars)
            if root.else_block is not None:
                self._strip_elided_slot_cleanups(root.else_block, elided_kept_slots, elided_released_vars)
        elif isinstance(root, (IRWhile, IRFor)):
            if root.body is not None:
                self._strip_elided_slot_cleanups(root.body, elided_kept_slots, elided_released_vars)

    def _specialize_borrowed_getters(self, summary: FieldModSummary) -> None:
        """Item c: synthesize F__btrc_borrowed for static retaining getters when called non-escaping."""
        getter_candidates: dict[str, IRFunctionDef] = {}
        existing_names = {fn.name for fn in self._module.function_defs}
        for fn in self._module.function_defs:
            if not fn.is_static or fn.body is None or not isinstance(fn.body, IRBlock):
                continue
            if not fn.params or not str(fn.return_type).endswith("*"):
                continue
            if self._matches_retaining_getter(fn):
                getter_candidates[fn.name] = fn

        if not getter_candidates:
            return

        synthesized: dict[str, IRFunctionDef] = {}
        for fn in list(self._module.function_defs):
            if fn.body is None or self._is_hook_or_destructor(fn):
                continue
            escaped, assigned, params = self._collect_var_facts(fn)
            for node in _walk_nodes(fn.body):
                if not isinstance(node, IRStmtExpr):
                    continue
                self._rewrite_borrowed_getter_calls(
                    node, getter_candidates, existing_names, synthesized, escaped, assigned, params, summary
                )

        if synthesized:
            for name in sorted(synthesized.keys()):
                self._module.function_defs.append(synthesized[name])

    @staticmethod
    def _matches_retaining_getter(fn: IRFunctionDef) -> bool:
        """True if every return in fn retains a local temp directly before returning it."""
        if not isinstance(fn.body, IRBlock):
            return False
        stmts = fn.body.stmts
        found = False
        for idx, st in enumerate(stmts):
            if isinstance(st, IRReturn) and isinstance(_unwrap_cast(st.value), IRVar):
                ret_name = _unwrap_cast(st.value).name
                if idx >= 1 and _is_retain_call(stmts[idx - 1]) == ret_name:
                    found = True
                else:
                    return False
        return found

    @staticmethod
    def _make_borrowed_twin(fn: IRFunctionDef, twin_name: str) -> IRFunctionDef:
        twin = deepcopy(fn)
        twin.name = twin_name
        if isinstance(twin.body, IRBlock):
            new_stmts: list[IRNode] = []
            stmts = twin.body.stmts
            for idx, st in enumerate(stmts):
                if (
                    idx + 1 < len(stmts)
                    and isinstance(stmts[idx + 1], IRReturn)
                    and isinstance(_unwrap_cast(stmts[idx + 1].value), IRVar)
                    and _is_retain_call(st) == _unwrap_cast(stmts[idx + 1].value).name
                ):
                    continue
                new_stmts.append(st)
            twin.body.stmts = new_stmts
        return twin

    def _rewrite_borrowed_getter_calls(
        self,
        stmt_expr: IRStmtExpr,
        getters: dict[str, IRFunctionDef],
        existing_names: set[str],
        synthesized: dict[str, IRFunctionDef],
        escaped: set[str],
        assigned: set[str],
        params: set[str],
        summary: FieldModSummary,
    ) -> None:
        stmts = stmt_expr.stmts
        to_remove: set[int] = set()
        for idx, st in enumerate(stmts):
            if not (isinstance(st, IRAssign) and isinstance(st.target, IRVar) and isinstance(st.value, IRCall)):
                continue
            call = st.value
            if call.callee not in getters or not call.args:
                continue
            recv = _unwrap_cast(call.args[0])
            if not isinstance(recv, IRVar):
                continue
            if recv.name in escaped or (recv.name in assigned and recv.name not in params):
                continue
            res_name = st.target.name
            if not res_name.startswith("__btrc_call_result_"):
                continue
            # Look for release of res_name inside the same IRStmtExpr
            rel_idx = -1
            for j in range(idx + 1, len(stmts)):
                if _is_release_call(stmts[j]) == res_name:
                    rel_idx = j
                    break
            if rel_idx < 0:
                continue
            # Conservative check: no mutating call between getter and release
            if self._stmts_modify_field(stmts[idx + 1 : rel_idx], "data", summary):
                continue
            twin_name = f"{call.callee}__btrc_borrowed"
            if twin_name not in synthesized and twin_name not in existing_names:
                synthesized[twin_name] = self._make_borrowed_twin(getters[call.callee], twin_name)
                existing_names.add(twin_name)
            call.callee = twin_name
            to_remove.add(rel_idx)
            self._elided_getters += 1
        if to_remove:
            stmt_expr.stmts = [s for i, s in enumerate(stmts) if i not in to_remove]
