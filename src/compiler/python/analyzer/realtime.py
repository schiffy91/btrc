"""Transitive, fail-closed realtime-effect analysis."""

from __future__ import annotations

import dataclasses
import os
from collections.abc import Mapping
from dataclasses import dataclass, field

from src.compiler.python.abi.hosted import HOSTED_ABI
from src.compiler.python.frontend.native.models import NativeHeaderSource
from src.compiler.python.frontend.sources import CompilerStdlibSource
from src.compiler.python.runtime.catalog import RuntimeHelperCatalog
from src.compiler.python.syntax.ast import generated as ast

from .flow import JumpScopeIndex
from .program import AnalysisSession, DeclarationIndex
from .types import TypeSystem


@dataclass(frozen=True, slots=True)
class RealtimeEffect:
    """One source operation that is forbidden on a realtime call path."""

    category: str
    operation: str
    line: int
    col: int
    source_file: str | None


@dataclass(frozen=True, slots=True)
class RealtimeEdge:
    """One statically resolved source call."""

    target: str
    line: int
    col: int


RealtimeEvent = RealtimeEffect | RealtimeEdge


@dataclass(slots=True)
class RealtimeCallable:
    key: str
    label: str
    declaration: ast.FunctionDecl | ast.MethodDecl | ast.PropertyDecl
    body: ast.Block | None
    source_file: str | None
    local_names: frozenset[str]
    address_taken_names: frozenset[str] = frozenset()
    events: list[RealtimeEvent] = field(default_factory=list)
    # After its first effect a callable's verdict and witness are fixed; see
    # _effect.
    settled: bool = False


@dataclass(frozen=True, slots=True)
class RealtimeWitness:
    effect: RealtimeEffect
    path: tuple[RealtimeEdge, ...] = ()


@dataclass(slots=True)
class RealtimeLoopGuard:
    names: frozenset[str]
    site: ast.CForStmt
    violated: bool = False


class RealtimeAnalyzer:
    """Prove every ``@realtime`` root's complete reachable source call graph."""

    _COLLECTION_TYPES = frozenset({"Array", "List", "Map", "Set", "Vector"})
    _ALLOCATION_CALLS = frozenset({"malloc", "calloc", "realloc", "aligned_alloc", "free", "strdup", "strndup"})
    _LOCK_CALLS = frozenset(
        {
            "pthread_mutex_lock",
            "pthread_mutex_trylock",
            "pthread_mutex_unlock",
            "pthread_cond_wait",
            "pthread_cond_signal",
        }
    )
    _LOG_CALLS = frozenset({"print", "printf", "fprintf", "vprintf", "vfprintf", "syslog"})
    _BLOCKING_CALLS = frozenset({"sleep", "usleep", "nanosleep", "wait", "waitpid", "pthread_join", "thrd_join"})
    _IO_CALLS = frozenset(
        {
            "open",
            "close",
            "read",
            "write",
            "pread",
            "pwrite",
            "fopen",
            "fclose",
            "fread",
            "fwrite",
            "socket",
            "accept",
            "connect",
            "recv",
            "send",
        }
    )

    def __init__(
        self,
        session: AnalysisSession,
        index: DeclarationIndex,
        runtime: RuntimeHelperCatalog,
    ) -> None:
        self.session = session
        self.index = index
        self.runtime = runtime
        self.hosted = HOSTED_ABI
        self.callables: dict[str, RealtimeCallable] = {}
        self._declaration_keys: dict[int, str] = {}
        self._property_keys: dict[tuple[str, str, str], str] = {}
        self._loop_guards: list[RealtimeLoopGuard] = []
        self._jump_root: ast.Block | None = None
        self._jump_indexes: dict[int, JumpScopeIndex] = {}
        self._external_blocking_effects: Mapping[str, str] = {}

    def analyze(
        self,
        program: ast.Program,
        *,
        external_blocking_effects: Mapping[str, str] | None = None,
    ) -> frozenset[str]:
        """Return the callable keys proven free of every forbidden effect."""

        self._external_blocking_effects = external_blocking_effects or {}
        if not self._has_realtime_root(program):
            return frozenset()
        self._index_callables(program)
        for callable_ in self.callables.values():
            self._scan_callable(callable_)
        summaries = self._fixed_point()
        for callable_ in self.callables.values():
            if not (
                getattr(callable_.declaration, "is_realtime", False)
                or getattr(callable_.declaration, "dsp_mode", "") == "elementwise"
            ):
                continue
            witness = summaries.get(callable_.key)
            if witness is not None:
                self._report(callable_, witness)
        return frozenset(key for key in self.callables if key not in summaries)

    @staticmethod
    def _has_realtime_root(program: ast.Program) -> bool:
        for declaration in program.declarations:
            if isinstance(declaration, ast.FunctionDecl) and (
                declaration.is_realtime or declaration.dsp_mode == "elementwise"
            ):
                return True
            if isinstance(declaration, ast.ClassDecl) and any(
                isinstance(member, ast.MethodDecl) and (member.is_realtime or member.dsp_mode == "elementwise")
                for member in declaration.members
            ):
                return True
        return False

    def _index_callables(self, program: ast.Program) -> None:
        for declaration in program.declarations:
            source_file = getattr(declaration, "source_file", None)
            if isinstance(declaration, ast.FunctionDecl):
                if id(declaration.body) in self.session.unreached_stdlib_bodies:
                    continue
                self._add_callable(
                    f"function:{declaration.name}",
                    declaration.name,
                    declaration,
                    declaration.body,
                    source_file,
                )
            elif isinstance(declaration, ast.ClassDecl):
                if declaration.is_aspect:
                    continue
                for member in declaration.members:
                    if isinstance(member, ast.MethodDecl):
                        if id(member.body) in self.session.unreached_stdlib_bodies:
                            continue
                        label = f"{declaration.name}.{member.name}"
                        self._add_callable(f"method:{label}", label, member, member.body, source_file)
                    elif isinstance(member, ast.PropertyDecl):
                        if member.has_getter and id(member.getter_body) not in self.session.unreached_stdlib_bodies:
                            self._add_property_callable(
                                declaration.name, member, "get", member.getter_body, source_file
                            )
                        if member.has_setter and id(member.setter_body) not in self.session.unreached_stdlib_bodies:
                            self._add_property_callable(
                                declaration.name, member, "set", member.setter_body, source_file
                            )

    def _add_property_callable(self, owner, declaration, kind, body, source_file) -> None:
        key = f"property:{owner}.{declaration.name}:{kind}"
        label = f"{owner}.{declaration.name}.{kind}"
        self._property_keys[(owner, declaration.name, kind)] = key
        self._add_callable(key, label, declaration, body, source_file, property_accessor=True)

    def _add_callable(
        self,
        key,
        label,
        declaration,
        body,
        source_file,
        *,
        property_accessor=False,
    ) -> None:
        local_names = {parameter.name for parameter in getattr(declaration, "params", ())}
        address_taken_names: set[str] = set()
        if property_accessor and key.endswith(":set"):
            local_names.add("value")
        if body is not None:
            for node in self._walk(body):
                if isinstance(node, ast.VarDeclStmt):
                    local_names.add(node.name)
                elif isinstance(node, ast.UnaryExpr) and node.op == "&" and isinstance(node.operand, ast.Identifier):
                    address_taken_names.add(node.operand.name)
        callable_ = RealtimeCallable(
            key=key,
            label=label,
            declaration=declaration,
            body=body,
            source_file=source_file,
            local_names=frozenset(local_names),
            address_taken_names=frozenset(address_taken_names),
        )
        self.callables[key] = callable_
        self._declaration_keys[id(declaration)] = key

    def _scan_callable(self, callable_: RealtimeCallable) -> None:
        declaration = callable_.declaration
        if isinstance(declaration, ast.PropertyDecl) and self._managed_type(declaration.type):
            kind = "setter" if callable_.key.endswith(":set") else "getter"
            self._effect(callable_, "ARC", f"managed property {kind}", declaration)
        if isinstance(declaration, ast.MethodDecl) and declaration.is_constructor:
            self._effect(callable_, "allocation", "constructor entry", declaration)
        if getattr(declaration, "gpu", None) is not None:
            self._effect(callable_, "runtime", "GPU dispatch", declaration)
        if not isinstance(declaration, ast.PropertyDecl):
            declared_blocking = getattr(declaration, "ui_effect", "") or self._external_blocking_effects.get(
                callable_.label, ""
            )
            if declared_blocking:
                self._effect(
                    callable_,
                    "blocking",
                    f"@blocking({declared_blocking}) '{callable_.label}()'",
                    declaration,
                )
                return
        if not isinstance(declaration, ast.PropertyDecl) and callable_.body is None:
            source = getattr(declaration, "source_file", None)
            contract = source.call_contract if isinstance(source, NativeHeaderSource) else None
            if contract is None or not contract.realtime_safe:
                self._effect(callable_, "unknown", "bodyless or abstract callable", declaration)
            else:
                self._external_call(callable_, declaration.name, declaration, reviewed_native=True)
            return
        for parameter in getattr(declaration, "params", ()):
            if self._managed_type(parameter.type):
                self._effect(callable_, "ARC", f"managed parameter '{parameter.name}'", parameter)
        return_type = getattr(declaration, "return_type", None)
        if return_type is not None and self._managed_type(return_type):
            self._effect(callable_, "ARC", "managed return type", return_type)
        if callable_.body is not None:
            self._jump_root = callable_.body
            self._visit(callable_, callable_.body)
            self._jump_root = None

    def _visit(self, callable_: RealtimeCallable, node, *, callee=False, assignment_target=False) -> None:
        if node is None or isinstance(node, (str, int, float, bool)):
            return
        if isinstance(node, (list, tuple)):
            for item in node:
                self._visit(callable_, item)
            return
        if isinstance(node, ast.TypeExpr):
            return

        if isinstance(node, ast.GotoStmt):
            if self._jump_root is not None:
                key = id(self._jump_root)
                if key not in self._jump_indexes:
                    self._jump_indexes[key] = JumpScopeIndex.build(self._jump_root)
                if self._jump_indexes[key].is_backward(node):
                    self._effect(callable_, "blocking", f"backward goto '{node.name}'", node)
            return
        if isinstance(node, ast.WhileStmt):
            self._effect(callable_, "blocking", "unproven while loop", node)
            self._visit(callable_, node.condition)
            self._visit(callable_, node.body)
            return
        if isinstance(node, ast.DoWhileStmt):
            self._effect(callable_, "blocking", "unproven do-while loop", node)
            self._visit(callable_, node.body)
            self._visit(callable_, node.condition)
            return
        if isinstance(node, ast.CForStmt):
            canonical = self._canonical_c_for(node, callable_)
            if canonical is None:
                self._effect(callable_, "blocking", "unproven C-style loop", node)
                self._visit(callable_, node.init)
                self._visit(callable_, node.condition)
                self._visit(callable_, node.update)
                self._visit(callable_, node.body)
                return
            protected_names, induction, step = canonical
            self._visit(callable_, induction)
            # The other declarators run before the loop. Each may declare the
            # bound but never write, or take the address of, the induction
            # variable or a bound declared before it.
            violated = False
            for declaration in node.init.declarations:
                if declaration is induction:
                    continue
                initializer = RealtimeLoopGuard(protected_names - {declaration.name}, node, violated=violated)
                self._loop_guards.append(initializer)
                try:
                    self._visit(callable_, declaration)
                finally:
                    self._loop_guards.pop()
                violated = initializer.violated
            self._visit(callable_, node.condition)
            self._visit(callable_, step)
            guard = RealtimeLoopGuard(protected_names, node, violated=violated)
            self._loop_guards.append(guard)
            try:
                # Every other update operand runs each iteration, so like the
                # body it may write neither the induction variable nor its bound.
                for update in self._for_update_operands(node.update):
                    if update is not step:
                        self._visit(callable_, update)
                self._visit(callable_, node.body)
            finally:
                self._loop_guards.pop()
            if not guard.violated:
                self.session.realtime_bounded_loop_ids.add(id(node))
            return
        if isinstance(node, ast.CallExpr):
            self._visit(callable_, node.callee, callee=True)
            for argument in node.args:
                self._visit(callable_, argument)
            self._visit_omitted_defaults(callable_, node)
            self._call_event(callable_, node)
            return
        if isinstance(node, ast.NewExpr):
            for argument in node.args:
                self._visit(callable_, argument)
            self._effect(callable_, "allocation", f"new {node.type.base}", node)
            return
        if isinstance(node, ast.AssignExpr):
            self._guard_mutation(callable_, node.target)
            if isinstance(node.target, ast.FieldAccessExpr):
                self._visit(callable_, node.target.obj)
                if node.op != "=":
                    self._property_event(callable_, node.target, "get")
            elif isinstance(node.target, ast.IndexExpr):
                self._visit(callable_, node.target.obj)
                self._visit(callable_, node.target.index)
                if node.op != "=":
                    self._index_event(callable_, node.target, "get")
            else:
                self._visit(callable_, node.target, assignment_target=True)
            self._visit(callable_, node.value)
            if node.op != "=":
                overloaded = self._operator_event(callable_, node.target, node.op[:-1], node, right=node.value)
                if not overloaded and node.op in {"/=", "%="}:
                    self._checked_division(
                        callable_,
                        node.op[:-1],
                        self.session.node_types.get(id(node.target)),
                        self.session.node_types.get(id(node.value)),
                        node,
                    )
            if isinstance(node.target, ast.FieldAccessExpr):
                self._property_event(callable_, node.target, "set")
            elif isinstance(node.target, ast.IndexExpr):
                self._index_event(callable_, node.target, "set")
            value_type = self.session.node_types.get(id(node.value))
            if self._managed_type(value_type):
                self._effect(callable_, "ARC", "managed assignment", node)
            return
        if isinstance(node, ast.FieldAccessExpr):
            self._visit(callable_, node.obj)
            if not callee:
                if not assignment_target:
                    self._value_effect(callable_, node, f"field '{node.field}'")
                self._property_event(callable_, node, "set" if assignment_target else "get")
            return
        if isinstance(node, ast.CastExpr):
            self._visit(callable_, node.expr)
            if not assignment_target:
                self._value_effect(callable_, node, "cast result", fallback=node.target_type)
            return
        if isinstance(node, ast.Identifier):
            if not callee and not assignment_target:
                self._value_effect(callable_, node, f"identifier '{node.name}'")
            return
        if isinstance(node, ast.VarDeclStmt):
            self._guard_mutation_name(callable_, node.name)
            self._visit(callable_, node.initializer)
            declared_type = node.type or self.session.node_types.get(id(node.initializer))
            if self._managed_type(declared_type):
                self._effect(callable_, "ARC", f"managed local '{node.name}'", node)
            return
        if isinstance(node, ast.ReturnStmt):
            self._visit(callable_, node.value)
            if self._managed_type(self.session.node_types.get(id(node.value))):
                self._effect(callable_, "ARC", "managed return value", node)
            return
        if isinstance(node, ast.ForInStmt):
            self._effect(callable_, "blocking", "unproven for-in loop", node)
            self._visit(callable_, node.iterable)
            self._iteration_events(callable_, node)
            self._visit(callable_, node.body)
            return
        if isinstance(node, ast.UnaryExpr) and node.op in {"++", "--"}:
            self._guard_mutation(callable_, node.operand)
            if isinstance(node.operand, ast.FieldAccessExpr):
                self._visit(callable_, node.operand.obj)
                self._property_event(callable_, node.operand, "get")
                self._property_event(callable_, node.operand, "set")
            elif isinstance(node.operand, ast.IndexExpr):
                self._visit(callable_, node.operand.obj)
                self._visit(callable_, node.operand.index)
                self._index_event(callable_, node.operand, "get")
                self._index_event(callable_, node.operand, "set")
            else:
                self._visit(callable_, node.operand)
            return
        if isinstance(node, ast.StringConcat):
            self._effect(callable_, "strings", "string value", node)
            return
        if isinstance(node, (ast.StringLiteral, ast.FStringLiteral)):
            self._effect(callable_, "strings", "string value", node)
        elif isinstance(node, (ast.ListLiteral, ast.MapLiteral)):
            self._effect(callable_, "collections", type(node).__name__, node)
        elif isinstance(node, ast.LambdaExpr):
            self._effect(callable_, "allocation", "closure construction", node)
            previous = self._jump_root
            self._jump_root = node.body.body if isinstance(node.body, ast.LambdaBlock) else None
            try:
                self._visit_children(callable_, node)
            finally:
                self._jump_root = previous
            return
        elif isinstance(node, ast.SpawnExpr):
            self._effect(callable_, "blocking", "thread spawn", node)
        elif isinstance(node, (ast.TryCatchStmt, ast.ThrowStmt)):
            self._effect(callable_, "exceptions", type(node).__name__, node)
        elif isinstance(node, (ast.DeleteStmt, ast.KeepStmt, ast.ReleaseStmt)):
            self._effect(callable_, "ARC", type(node).__name__, node)
        elif isinstance(node, ast.ParallelForStmt):
            self._effect(callable_, "blocking", "parallel for", node)
        elif isinstance(node, ast.BinaryExpr):
            self._visit(callable_, node.left)
            self._visit(callable_, node.right)
            overloaded = self._operator_event(callable_, node.left, node.op, node, right=node.right)
            left_type = self.session.node_types.get(id(node.left))
            right_type = self.session.node_types.get(id(node.right))
            if not overloaded and node.op in {"/", "%"}:
                self._checked_division(callable_, node.op, left_type, right_type, node)
            elif self._string_type(left_type) or self._string_type(right_type):
                self._effect(callable_, "strings", f"string '{node.op}' operator", node)
            elif self._collection_type(left_type) or self._collection_type(right_type):
                self._effect(callable_, "collections", f"collection '{node.op}' operator", node)
            return
        elif isinstance(node, ast.UnaryExpr):
            if node.op == "&":
                self._guard_mutation(callable_, node.operand)
            self._visit(callable_, node.operand)
            self._operator_event(callable_, node.operand, node.op, node, unary=True)
            return
        elif isinstance(node, ast.IndexExpr):
            self._visit(callable_, node.obj)
            self._visit(callable_, node.index)
            self._index_event(callable_, node, "set" if assignment_target else "get")
            return

        self._visit_children(callable_, node)

    def _visit_children(self, callable_, node) -> None:
        if dataclasses.is_dataclass(node):
            for node_field in dataclasses.fields(node):
                if node_field.name in {"line", "col", "source_file"}:
                    continue
                self._visit(callable_, getattr(node, node_field.name))

    def _visit_omitted_defaults(self, callable_: RealtimeCallable, call: ast.CallExpr) -> None:
        declaration = self._direct_declaration(call, callable_)
        if declaration is None:
            return
        parameters = list(getattr(declaration, "params", ()))
        names = list(call.arg_names or ())
        names.extend("" for _ in range(len(call.args) - len(names)))
        supplied: set[int] = set()
        positional = 0
        for name in names:
            if name:
                for index, parameter in enumerate(parameters):
                    if parameter.name == name:
                        supplied.add(index)
                        break
            elif positional < len(parameters):
                supplied.add(positional)
                positional += 1
        for index, parameter in enumerate(parameters):
            if index not in supplied and parameter.default is not None:
                self._visit(callable_, parameter.default)

    def _direct_declaration(self, call: ast.CallExpr, callable_: RealtimeCallable):
        callee = call.callee
        if isinstance(callee, ast.Identifier):
            # Globals are read when analyzed: registration fills the index after construction.
            if callee.name in callable_.local_names or callee.name in self.index.global_declarations:
                return None
            return self.index.function_table.get(callee.name)
        if isinstance(callee, ast.FieldAccessExpr):
            resolved = self._method_target(callee)
            return resolved[1] if resolved is not None else None
        return None

    def _call_event(self, callable_: RealtimeCallable, call: ast.CallExpr) -> None:
        callee = call.callee
        if self._realtime_function_type(self.session.node_types.get(id(callee))):
            return
        if isinstance(callee, ast.Identifier):
            name = callee.name
            if name in callable_.local_names or name in self.index.global_declarations:
                self._effect(callable_, "unknown", f"indirect call through '{name}'", call)
                return
            if id(call) in self.session.gpu_value_call_ids:
                # Built-in value constructors and functions are pure runtime helpers.
                return
            declaration = self.index.function_table.get(name)
            if declaration is not None and id(call) not in self.session.hosted_call_ids:
                self._source_call(callable_, declaration, call)
                return
            if self.runtime.intrinsic_realtime_effect(name, "constructor") == "safe":
                return
            if name in self.index.class_table:
                self._effect(callable_, "allocation", f"constructor call '{name}'", call)
                return
            self._external_call(callable_, name, call)
            return
        if isinstance(callee, ast.FieldAccessExpr):
            receiver = self.session.node_types.get(id(callee.obj))
            if receiver is not None and self.runtime.intrinsic_realtime_effect(receiver.base, callee.field) == "safe":
                return
            if receiver is not None and receiver.base in self._COLLECTION_TYPES:
                self._effect(callable_, "collections", f"{receiver.base}.{callee.field}()", call)
                return
            if receiver is not None and receiver.base == "string":
                self._effect(callable_, "strings", f"string.{callee.field}()", call)
                return
            if receiver is not None and receiver.base == "Mutex":
                self._effect(callable_, "locks", f"Mutex.{callee.field}()", call)
                return
            resolved = self._method_target(callee)
            if resolved is not None:
                self._source_call(callable_, resolved[1], call)
                return
            self._effect(callable_, "unknown", f"unresolved member call '{callee.field}'", call)
            return
        self._effect(callable_, "unknown", "indirect callable value", call)

    def _realtime_function_type(self, type_expr, seen=()) -> bool:
        if type_expr is None:
            return False
        base = getattr(type_expr, "base", "")
        if base == "__realtime_fn_ptr":
            return bool(not type_expr.pointer_depth and not type_expr.is_array and type_expr.generic_args)
        if base in seen:
            return False
        alias = self.index.typedef_table.get(base)
        return self._realtime_function_type(alias, (*seen, base)) if alias is not None else False

    def _source_call(self, callable_: RealtimeCallable, declaration, call) -> None:
        target = self._declaration_keys.get(id(declaration))
        if target is None:
            self._effect(callable_, "unknown", f"unindexed source call '{declaration.name}'", call)
            return
        self._edge(callable_, target, call)

    def _checked_division(self, callable_, operator: str, left_type, right_type, node) -> None:
        """Integer `/` and every `%` exit on a zero divisor; a floating quotient is plain IEEE division."""
        if operator == "/" and (TypeSystem.is_floating_type(left_type) or TypeSystem.is_floating_type(right_type)):
            return
        self._effect(callable_, "runtime", f"checked '{operator}' operator", node)

    def _operator_event(self, callable_, operand, operator, site, *, unary=False, right=None) -> bool:
        receiver = self.session.node_types.get(id(operand))
        right_type = self.session.node_types.get(id(right)) if right is not None else None
        if receiver is None and right_type is None:
            return False
        declaration = None
        if receiver is not None:
            info = self.index.class_table.get(receiver.base)
            if info is not None:
                if unary:
                    if operator == "-":
                        declaration = info.methods.get("op_neg") or info.methods.get("__neg__")
                else:
                    alg_base = {"+": "op_add", "-": "op_sub", "*": "op_mul", "/": "op_div"}.get(operator)
                    if alg_base is not None:
                        candidates = [
                            m
                            for m in info.methods.values()
                            if m.access != "class"
                            and (
                                m.name == alg_base
                                or (
                                    m.name.startswith(f"{alg_base}__")
                                    and not m.name.startswith(f"{alg_base}__static__")
                                )
                            )
                            and len(m.params) == 1
                        ]
                        if len(candidates) == 1:
                            declaration = candidates[0]
                        elif len(candidates) > 1 and right_type is not None:
                            for m in candidates:
                                if m.params[0].type.base == right_type.base:
                                    declaration = m
                                    break
                            if declaration is None:
                                declaration = candidates[0]
                    if declaration is None:
                        dunder = {
                            "+": "__add__",
                            "-": "__sub__",
                            "*": "__mul__",
                            "/": "__div__",
                            "%": "__mod__",
                            "==": "__eq__",
                            "!=": "__ne__",
                            "<": "__lt__",
                            ">": "__gt__",
                            "<=": "__le__",
                            ">=": "__ge__",
                        }.get(operator)
                        if dunder:
                            declaration = info.methods.get(dunder)
        if declaration is None and not unary and right_type is not None:
            rinfo = self.index.class_table.get(right_type.base)
            alg_base = {"+": "op_add", "-": "op_sub", "*": "op_mul", "/": "op_div"}.get(operator)
            if rinfo is not None and alg_base is not None:
                static_prefix = f"{alg_base}__static__"
                for m in rinfo.methods.values():
                    if m.access == "class" and m.name.startswith(static_prefix) and len(m.params) == 2:
                        if receiver is not None and m.params[0].type.base == receiver.base:
                            declaration = m
                            break
                if declaration is None and operator in {"+", "*"}:
                    for m in rinfo.methods.values():
                        if (
                            m.access != "class"
                            and (
                                m.name == alg_base
                                or (
                                    m.name.startswith(f"{alg_base}__")
                                    and not m.name.startswith(f"{alg_base}__static__")
                                )
                            )
                            and len(m.params) == 1
                            and (receiver is None or m.params[0].type.base == receiver.base)
                        ):
                            declaration = m
                            break
        if declaration is None:
            return False
        self._source_call(callable_, declaration, site)
        return True

    def _index_event(self, callable_, index: ast.IndexExpr, kind: str) -> None:
        indexed_type = self.session.node_types.get(id(index.obj))
        if self._collection_type(indexed_type):
            self._effect(callable_, "collections", "collection indexing", index)
            return
        if self._string_type(indexed_type):
            self._effect(callable_, "strings", "string indexing", index)
            return
        if indexed_type is None:
            return
        info = self.index.class_table.get(indexed_type.base)
        declaration = info.methods.get(kind) if info is not None else None
        if declaration is not None:
            self._source_call(callable_, declaration, index)

    def _iteration_events(self, callable_, loop: ast.ForInStmt) -> None:
        iterable_type = self.session.node_types.get(id(loop.iterable))
        if iterable_type is None:
            return
        if self._collection_type(iterable_type):
            self._effect(callable_, "collections", "collection iteration", loop)
            return
        if self._string_type(iterable_type):
            self._effect(callable_, "strings", "string iteration", loop)
            return
        info = self.index.class_table.get(iterable_type.base)
        if info is None:
            return
        method_names = ["iterLen", "iterGet"]
        if loop.var_name2:
            method_names.append("iterValueAt")
        for method_name in method_names:
            declaration = info.methods.get(method_name)
            if declaration is not None:
                self._source_call(callable_, declaration, loop)

    @staticmethod
    def _for_update_operands(update) -> list:
        """A for update's operands: a comma expression's elements, or the one expression."""
        if update is None:
            return []
        return list(update.elements) if isinstance(update, ast.CommaExpr) else [update]

    def _canonical_c_for(
        self, loop: ast.CForStmt, callable_: RealtimeCallable
    ) -> tuple[frozenset[str], ast.VarDeclStmt, object] | None:
        """Prove ``for (T i = literal, ...; i < bound; ..., i++, ...)`` bounded.

        The induction variable is the declarator the condition compares; the
        update must step it exactly once in the condition's direction. Returns
        the protected names, the induction declaration and its step.
        """
        if not isinstance(loop.init, ast.ForInitVar):
            return None
        declarations = {
            declaration.name: declaration
            for declaration in loop.init.declarations
            if isinstance(declaration, ast.VarDeclStmt)
        }
        condition = loop.condition
        if not isinstance(condition, ast.BinaryExpr) or condition.op not in {"<", ">"}:
            return None
        # Either side may name the induction variable; with a declarator on
        # each side, the one the update steps is it.
        for name, bound, direction in (
            (condition.left, condition.right, "++" if condition.op == "<" else "--"),
            (condition.right, condition.left, "--" if condition.op == "<" else "++"),
        ):
            if isinstance(name, ast.Identifier) and name.name in declarations:
                proven = self._canonical_induction(callable_, loop, declarations[name.name], bound, direction)
                if proven is not None:
                    return proven
        return None

    def _canonical_induction(
        self,
        callable_: RealtimeCallable,
        loop: ast.CForStmt,
        declaration: ast.VarDeclStmt,
        bound,
        direction: str,
    ) -> tuple[frozenset[str], ast.VarDeclStmt, object] | None:
        if not isinstance(declaration.initializer, ast.IntLiteral):
            return None
        induction_type = declaration.type or self.session.node_types.get(id(declaration.initializer))
        if not self._integral_scalar(induction_type):
            return None

        induction_range = self._integral_range(induction_type)
        if induction_range is None:
            return None
        ind_min, ind_max = induction_range
        start_val = declaration.initializer.value
        if start_val < ind_min or start_val > ind_max:
            return None

        protected = {declaration.name}
        if isinstance(bound, ast.Identifier):
            bound_type = self.session.node_types.get(id(bound))
            bound_range = self._integral_range(bound_type)
            if (
                bound.name == declaration.name
                or bound.name not in callable_.local_names
                or bound.name in callable_.address_taken_names
                or bound_range is None
            ):
                return None
            bound_min, bound_max = bound_range
            if direction == "++" and bound_max > ind_max:
                return None
            if direction == "--" and bound_min < ind_min:
                return None
            protected.add(bound.name)
        elif isinstance(bound, ast.IntLiteral):
            bound_val = bound.value
            if direction == "++" and start_val < bound_val and bound_val > ind_max:
                return None
            if direction == "--" and start_val > bound_val and bound_val < ind_min:
                return None
        else:
            return None

        steps = [
            update
            for update in self._for_update_operands(loop.update)
            if isinstance(update, ast.UnaryExpr)
            and update.op == direction
            and isinstance(update.operand, ast.Identifier)
            and update.operand.name == declaration.name
        ]
        if len(steps) != 1:
            return None
        return frozenset(protected), declaration, steps[0]

    def _integral_range(self, type_expr, seen=()) -> tuple[int, int] | None:
        """Conservative guaranteed [min, max] range for a scalar integral type."""
        if not self._integral_scalar(type_expr, seen):
            return None
        if type_expr.base in self.index.typedef_table:
            return self._integral_range(self.index.typedef_table[type_expr.base], (*seen, type_expr.base))
        ranges = {
            "char": (0, 127),
            "signed char": (-128, 127),
            "int8_t": (-128, 127),
            "unsigned char": (0, 255),
            "uint8_t": (0, 255),
            "byte": (0, 255),
            "short": (-32768, 32767),
            "short int": (-32768, 32767),
            "signed short": (-32768, 32767),
            "signed short int": (-32768, 32767),
            "int16_t": (-32768, 32767),
            "unsigned short": (0, 65535),
            "unsigned short int": (0, 65535),
            "uint16_t": (0, 65535),
            "int": (-2147483648, 2147483647),
            "signed": (-2147483648, 2147483647),
            "signed int": (-2147483648, 2147483647),
            "int32_t": (-2147483648, 2147483647),
            "unsigned": (0, 4294967295),
            "unsigned int": (0, 4294967295),
            "uint": (0, 4294967295),
            "uint32_t": (0, 4294967295),
            "long": (-2147483648, 2147483647),
            "long int": (-2147483648, 2147483647),
            "signed long": (-2147483648, 2147483647),
            "signed long int": (-2147483648, 2147483647),
            "unsigned long": (0, 4294967295),
            "unsigned long int": (0, 4294967295),
            "long long": (-9223372036854775808, 9223372036854775807),
            "long long int": (-9223372036854775808, 9223372036854775807),
            "signed long long": (-9223372036854775808, 9223372036854775807),
            "signed long long int": (-9223372036854775808, 9223372036854775807),
            "int64_t": (-9223372036854775808, 9223372036854775807),
            "ssize_t": (-9223372036854775808, 9223372036854775807),
            "ptrdiff_t": (-9223372036854775808, 9223372036854775807),
            "intptr_t": (-9223372036854775808, 9223372036854775807),
            "intmax_t": (-9223372036854775808, 9223372036854775807),
            "unsigned long long": (0, 18446744073709551615),
            "unsigned long long int": (0, 18446744073709551615),
            "uint64_t": (0, 18446744073709551615),
            "size_t": (0, 18446744073709551615),
            "uintptr_t": (0, 18446744073709551615),
            "uintmax_t": (0, 18446744073709551615),
        }
        return ranges.get(type_expr.base)

    def _integral_scalar(self, type_expr, seen=()) -> bool:
        if type_expr is None or type_expr.base in seen:
            return False
        alias = self.index.typedef_table.get(type_expr.base)
        if alias is not None:
            return self._integral_scalar(alias, (*seen, type_expr.base))
        return bool(
            type_expr.pointer_depth == 0
            and not type_expr.is_array
            and not type_expr.generic_args
            and type_expr.base != "bool"
            and type_expr.base not in self.index.enum_table
            and not type_expr.base.startswith("enum ")
            and TypeSystem.is_numeric_type(type_expr)
            and not TypeSystem.is_floating_type(type_expr)
        )

    def _guard_mutation(self, callable_: RealtimeCallable, expression) -> None:
        if isinstance(expression, ast.Identifier):
            self._guard_mutation_name(callable_, expression.name)

    def _guard_mutation_name(self, callable_: RealtimeCallable, name: str) -> None:
        for guard in reversed(self._loop_guards):
            if name not in guard.names:
                continue
            if not guard.violated:
                self._effect(callable_, "blocking", "unproven C-style loop", guard.site)
            guard.violated = True

    def _value_effect(self, callable_: RealtimeCallable, node, operation: str, *, fallback=None) -> None:
        type_expr = self.session.node_types.get(id(node)) or fallback
        category = self._value_category(type_expr)
        if category is None:
            return
        value_kind = {"strings": "string", "collections": "collection", "ARC": "managed"}[category]
        self._effect(callable_, category, f"{value_kind} {operation}", node)

    def _value_category(self, type_expr) -> str | None:
        if self._string_type(type_expr):
            return "strings"
        if self._collection_type(type_expr):
            return "collections"
        if self._managed_type(type_expr):
            return "ARC"
        return None

    def _collection_type(self, type_expr) -> bool:
        return type_expr is not None and type_expr.base in self._COLLECTION_TYPES

    @staticmethod
    def _string_type(type_expr) -> bool:
        return type_expr is not None and type_expr.base == "string"

    def _method_target(self, callee: ast.FieldAccessExpr):
        owner = None
        if isinstance(callee.obj, ast.GenericTypeRef) and callee.obj.type.base in self.index.class_table:
            owner = callee.obj.type.base
        elif isinstance(callee.obj, ast.Identifier) and callee.obj.name in self.index.class_table:
            owner = callee.obj.name
        else:
            receiver = self.session.node_types.get(id(callee.obj))
            if receiver is not None and receiver.base in self.index.class_table:
                owner = receiver.base
        if owner is None:
            return None
        info = self.index.class_table[owner]
        declaration = info.methods.get(callee.field)
        if declaration is None:
            return None
        declared_owner = info.method_owners.get(callee.field, owner)
        return declared_owner, declaration

    def _property_event(self, callable_: RealtimeCallable, access: ast.FieldAccessExpr, kind: str) -> None:
        owner = None
        if isinstance(access.obj, ast.GenericTypeRef) and access.obj.type.base in self.index.class_table:
            owner = access.obj.type.base
        elif isinstance(access.obj, ast.Identifier) and access.obj.name in self.index.class_table:
            owner = access.obj.name
        else:
            receiver = self.session.node_types.get(id(access.obj))
            if receiver is not None and receiver.base in self.index.class_table:
                owner = receiver.base
        if owner is None:
            return
        info = self.index.class_table[owner]
        if access.field not in info.properties and access.field not in info.static_properties:
            return
        declared_owner = info.property_owners.get(access.field, owner)
        target = self._property_keys.get((declared_owner, access.field, kind))
        if target is None:
            self._effect(callable_, "unknown", f"unresolved property {kind} '{access.field}'", access)
        else:
            self._edge(callable_, target, access)

    def _external_call(self, callable_: RealtimeCallable, name: str, node, *, reviewed_native=False) -> None:
        if name in self._ALLOCATION_CALLS:
            category = "allocation"
        elif name in self._LOCK_CALLS:
            category = "locks"
        elif name in self._LOG_CALLS:
            category = "logging"
        elif name in self._BLOCKING_CALLS:
            category = "blocking"
        elif name in self._IO_CALLS:
            category = "I/O"
        elif self.runtime.contains(name):
            category = self._catalog_category(self.runtime.definition(name).realtime_effect)
        elif self.hosted.function_owned_name(name):
            category = self._catalog_category(self.hosted.realtime_effect(name))
        elif name == "len":
            category = "collections"
        else:
            category = "safe" if reviewed_native else "unknown"
        if category != "safe":
            self._effect(callable_, category, f"external call '{name}()'", node)

    @staticmethod
    def _catalog_category(effect: str) -> str:
        return {"arc": "ARC", "io": "I/O"}.get(effect, effect)

    def _managed_type(self, type_expr, seen=()) -> bool:
        if type_expr is None:
            return False
        base = getattr(type_expr, "base", "")
        if base in seen:
            return False
        info = self.index.class_table.get(base)
        if info is not None and info.native_invocation:
            return False
        if (
            base == "string"
            or base in self._COLLECTION_TYPES
            or base in self.index.class_table
            or base in self.index.interface_table
        ):
            return True
        alias = self.index.typedef_table.get(base)
        if alias is not None:
            return self._managed_type(alias, (*seen, base))
        struct = self.index.struct_table.get(base)
        if struct is not None:
            return any(self._managed_type(field.type, (*seen, base)) for field in TypeSystem.record_fields(struct))
        rich_enum = self.index.rich_enum_table.get(base)
        if rich_enum is not None:
            return any(
                self._managed_type(parameter.type, (*seen, base))
                for variant in rich_enum.variants
                for parameter in variant.params
            )
        return any(self._managed_type(argument, (*seen, base)) for argument in getattr(type_expr, "generic_args", ()))

    def _edge(self, callable_: RealtimeCallable, target: str, node) -> None:
        if not callable_.settled:
            callable_.events.append(RealtimeEdge(target, node.line, node.col))

    def _effect(self, callable_: RealtimeCallable, category: str, operation: str, node) -> None:
        # After a callable's first effect nothing it does changes a verdict:
        # it is unsafe, and a witness search returns at that effect before any
        # later event. A cycle through one of its later calls leaves every
        # member reaching an effect by earlier calls, so unsafe all the same.
        # Later events are dropped; the self-hosted compiler also records less.
        if callable_.settled:
            return
        callable_.settled = True
        callable_.events.append(
            RealtimeEffect(
                category,
                operation,
                getattr(node, "line", 0),
                getattr(node, "col", 0),
                callable_.source_file,
            )
        )

    def _fixed_point(self) -> dict[str, RealtimeWitness]:
        unsafe = self._recursive_callables() | {
            key
            for key, callable_ in self.callables.items()
            if any(isinstance(event, RealtimeEffect) for event in callable_.events)
        }
        changed = True
        while changed:
            changed = False
            for key, callable_ in self.callables.items():
                if key in unsafe:
                    continue
                if any(isinstance(event, RealtimeEdge) and event.target in unsafe for event in callable_.events):
                    unsafe.add(key)
                    changed = True
        summaries = {}
        for key in self.callables:
            if key in unsafe:
                witness = self._first_witness(key, unsafe, frozenset())
                if witness is None:
                    raise RuntimeError(f"realtime fixed-point lost witness for {key}")
                summaries[key] = witness
        return summaries

    def _recursive_callables(self) -> set[str]:
        # A callable is recursive exactly when its strongly connected component
        # has multiple members or a self-edge. Iterative Kosaraju traversals
        # bound work to O(V + E), including convergent DAGs and deep call chains.
        graph = {
            key: tuple(
                event.target
                for event in callable_.events
                if isinstance(event, RealtimeEdge) and event.target in self.callables
            )
            for key, callable_ in self.callables.items()
        }
        incoming: dict[str, list[str]] = {key: [] for key in graph}
        for key, targets in graph.items():
            for target in targets:
                incoming[target].append(key)

        visited: set[str] = set()
        finished: list[str] = []
        for key in graph:
            if key in visited:
                continue
            visited.add(key)
            stack = [(key, iter(graph[key]))]
            while stack:
                current, targets = stack[-1]
                target = next(targets, None)
                if target is None:
                    finished.append(current)
                    stack.pop()
                elif target not in visited:
                    visited.add(target)
                    stack.append((target, iter(graph[target])))

        recursive: set[str] = set()
        visited.clear()
        for key in reversed(finished):
            if key in visited:
                continue
            visited.add(key)
            members = []
            pending = [key]
            while pending:
                current = pending.pop()
                members.append(current)
                for caller in incoming[current]:
                    if caller not in visited:
                        visited.add(caller)
                        pending.append(caller)
            if len(members) > 1 or key in graph[key]:
                recursive.update(members)
        return recursive

    def _first_witness(self, key, unsafe, visiting) -> RealtimeWitness | None:
        if key in visiting:
            return None
        visiting = visiting | {key}
        callable_ = self.callables[key]
        for event in callable_.events:
            if isinstance(event, RealtimeEffect):
                return RealtimeWitness(event)
            if event.target not in unsafe:
                continue
            if event.target in visiting:
                effect = RealtimeEffect(
                    "blocking",
                    "recursive call cycle",
                    event.line,
                    event.col,
                    callable_.source_file,
                )
                return RealtimeWitness(effect, (event,))
            downstream = self._first_witness(event.target, unsafe, visiting)
            if downstream is not None:
                return RealtimeWitness(downstream.effect, (event, *downstream.path))
        return None

    def _report(self, root: RealtimeCallable, witness: RealtimeWitness) -> None:
        labels = [root.label]
        for edge in witness.path:
            target = self.callables.get(edge.target)
            labels.append(target.label if target is not None else edge.target)
        effect = witness.effect
        message = (
            f"@realtime callable '{root.label}' reaches forbidden {effect.category} "
            f"operation '{effect.operation}' via {' -> '.join(labels)}"
        )
        with self.session.source(effect.source_file):
            self.session.error(message, effect.line, effect.col)

    @classmethod
    def _walk(cls, value):
        if value is None or isinstance(value, (str, int, float, bool, ast.TypeExpr)):
            return
        if isinstance(value, (list, tuple)):
            for item in value:
                yield from cls._walk(item)
            return
        yield value
        if dataclasses.is_dataclass(value):
            for node_field in dataclasses.fields(value):
                if node_field.name in {"line", "col", "source_file"}:
                    continue
                yield from cls._walk(getattr(value, node_field.name))


class UiEffectAnalyzer:
    """Transitive UI-thread effect proof for ``@ui`` roots and interface callbacks."""

    _BLOCKING_IO_CALLS = frozenset(
        {
            "open",
            "openat",
            "read",
            "write",
            "pread",
            "pwrite",
            "fsync",
            "fdatasync",
            "stat",
            "lstat",
            "fstat",
            "readdir",
            "opendir",
            "fopen",
            "fread",
            "fwrite",
            "fflush",
            "connect",
            "accept",
            "recv",
            "recvfrom",
            "recvmsg",
            "send",
            "sendto",
            "sendmsg",
            "getaddrinfo",
            "__btrc_fopen_utf8",
            "__btrc_posix_dir_open",
            "__btrc_posix_flock",
            "__btrc_win_fs_open_path",
            "__btrc_win_fs_open_at",
            "__btrc_win_fs_read_at",
            "__btrc_win_fs_flush",
            "__btrc_win_fs_lock",
        }
    )
    _GPU_WAIT_CALLS = frozenset({"btrc_gpu_fence_wait", "btrc_gpu_device_wait_idle"})
    _THREAD_WAIT_CALLS = frozenset(
        {
            "sleep",
            "usleep",
            "nanosleep",
            "pthread_join",
            "thrd_join",
            "pthread_cond_wait",
            "pthread_cond_timedwait",
            "pthread_mutex_lock",
            "sem_wait",
            "Sleep",
            "WaitForSingleObject",
            "WaitForMultipleObjects",
        }
    )
    _PROCESS_SPAWN_CALLS = frozenset(
        {
            "fork",
            "vfork",
            "forkpty",
            "execv",
            "execve",
            "execvp",
            "posix_spawn",
            "posix_spawnp",
            "wait",
            "waitpid",
            "wait4",
            "system",
            "popen",
            "__btrc_posix_spawn_cloexec",
            "__btrc_posix_wait4",
            "__btrc_win_bg_start",
            "__btrc_win_bg_reap",
            "__btrc_win_bg_kill_and_reap",
        }
    )

    def __init__(self, session: AnalysisSession, index: DeclarationIndex) -> None:
        self.session = session
        self.index = index
        self.callables: dict[str, RealtimeCallable] = {}
        self._declaration_keys: dict[int, str] = {}
        self._property_keys: dict[tuple[str, str, str], str] = {}
        self._ui_roots: set[str] = set()
        self._interface_ui_methods: set[tuple[str, str]] = set()
        self._interface_implementors: dict[tuple[str, str], list[str]] = {}
        self._override_implementors: dict[tuple[str, str], list[str]] = {}
        self._current_owner: str = ""
        self._external_blocking_effects: Mapping[str, str] = {}

    def analyze(
        self,
        program: ast.Program,
        *,
        report_escapes: bool = False,
        warn_unmarked_blocking: bool = False,
        error_unmarked_blocking: bool = False,
        exported_package_files: frozenset[str] = frozenset(),
        collect_blocking_effects: bool = False,
        external_blocking_effects: Mapping[str, str] | None = None,
    ) -> dict[str, str]:
        self._external_blocking_effects = external_blocking_effects or {}
        if report_escapes:
            self._report_ui_escapes(program)
        self._collect_interface_ui_methods()
        check_unmarked = warn_unmarked_blocking or error_unmarked_blocking
        has_custom_effects = any(
            bool(ann.forbids or ann.requires_caller) for ann in self.index.annotation_table.values()
        )
        if (
            not self._has_ui_root(program)
            and not check_unmarked
            and not collect_blocking_effects
            and not has_custom_effects
        ):
            return {}
        self._index_callables(program)
        self._index_dispatch_tables(program)
        for callable_ in self.callables.values():
            self._scan_callable(callable_)
        unsafe, summaries = self._fixed_point()
        for key, callable_ in self.callables.items():
            if key not in self._ui_roots:
                continue
            witness = summaries.get(key)
            if witness is not None:
                self._report(callable_, witness)
        if has_custom_effects:
            self._check_custom_effects(program, unsafe)
        if check_unmarked:
            self._report_unmarked_blocking(
                unsafe,
                exported_package_files=exported_package_files,
                as_error=error_unmarked_blocking,
            )
        inferred: dict[str, str] = {}
        if collect_blocking_effects or check_unmarked:
            for key, callable_ in self.callables.items():
                if key not in unsafe:
                    continue
                if isinstance(callable_.declaration, ast.PropertyDecl):
                    continue
                witness = self._first_witness(key, unsafe, frozenset())
                if witness is not None:
                    inferred[callable_.label] = witness.effect.category
        return inferred

    def _callable_custom_tags(self, callable_: RealtimeCallable, class_decorators: dict[str, set[str]]) -> set[str]:
        decl = callable_.declaration
        tags: set[str] = set()
        for dec in getattr(decl, "decorators", ()):
            if dec.name != "skip":
                tags.add(dec.name)
        if callable_.key.startswith("method:"):
            owner = callable_.label.split(".", 1)[0]
            tags.update(class_decorators.get(owner, ()))
        if getattr(decl, "is_ui", False) or callable_.key in self._ui_roots:
            tags.add("ui")
        if getattr(decl, "is_realtime", False):
            tags.add("realtime")
        if getattr(decl, "is_nothrow", False):
            tags.add("noThrow")
            tags.add("nothrow")
        if getattr(decl, "is_noalloc", False):
            tags.add("noalloc")
        if getattr(decl, "ui_effect", ""):
            tags.add("blocking")
            tags.add(f"blocking:{decl.ui_effect}")
        return tags

    def _match_forbidden_effect(
        self,
        cur_key: str,
        cur: RealtimeCallable,
        *,
        blocking_category: str | None = None,
        forbidden_tag: str | None = None,
        callable_tags: dict[str, set[str]] | None = None,
    ) -> RealtimeEffect | None:
        if blocking_category is not None:
            return next(
                (e for e in cur.events if isinstance(e, RealtimeEffect) and e.category == blocking_category),
                None,
            )
        if forbidden_tag is not None and callable_tags is not None and forbidden_tag in callable_tags.get(cur_key, ()):
            return RealtimeEffect(
                forbidden_tag,
                cur.label,
                cur.declaration.line,
                cur.declaration.col,
                cur.source_file,
            )
        return None

    def _find_effect_path(
        self,
        root_key: str,
        *,
        blocking_category: str | None = None,
        forbidden_tag: str | None = None,
        callable_tags: dict[str, set[str]] | None = None,
    ) -> tuple[RealtimeCallable, list[str], RealtimeEffect] | None:
        queue: list[tuple[str, list[str]]] = [(root_key, [self.callables[root_key].label])]
        visited: set[str] = {root_key}
        while queue:
            cur_key, path = queue.pop(0)
            cur = self.callables[cur_key]
            matched_effect = self._match_forbidden_effect(
                cur_key,
                cur,
                blocking_category=blocking_category,
                forbidden_tag=forbidden_tag,
                callable_tags=callable_tags,
            )
            if matched_effect is not None:
                return cur, path, matched_effect
            for event in cur.events:
                if not isinstance(event, RealtimeEdge):
                    continue
                nxt = event.target
                if nxt not in visited and nxt in self.callables:
                    visited.add(nxt)
                    queue.append((nxt, [*path, self.callables[nxt].label]))
        return None

    def _check_custom_effects(
        self,
        program: ast.Program,
        unsafe: set[str],
    ) -> None:
        class_decorators: dict[str, set[str]] = {}
        for decl in program.declarations:
            if isinstance(decl, ast.ClassDecl) and not decl.is_aspect:
                class_decorators[decl.name] = {d.name for d in decl.decorators if d.name in self.index.annotation_table}
        callable_tags: dict[str, set[str]] = {
            key: self._callable_custom_tags(c, class_decorators) for key, c in self.callables.items()
        }

        # 1. Transitive `forbids` rules.
        for key, callable_ in self.callables.items():
            tags = callable_tags[key]
            for tag in sorted(tags):
                ann = self.index.annotation_table.get(tag)
                if ann is None or not ann.forbids:
                    continue
                for forbidden in ann.forbids:
                    if forbidden == "blocking":
                        witness = self._first_witness(key, unsafe, frozenset()) if key in unsafe else None
                        if witness is not None:
                            labels = [self.callables[k].label for k in witness.path if k in self.callables]
                            with self.session.source(callable_.source_file):
                                self.session.error(
                                    f"@{ann.name} callable '{callable_.label}' reaches forbidden @blocking "
                                    f"operation '{witness.effect.operation}' via {' -> '.join(labels)}",
                                    witness.effect.line,
                                    witness.effect.col,
                                )
                    elif forbidden.startswith("blocking:"):
                        want_cat = forbidden.split(":", 1)[1]
                        hit = self._find_effect_path(key, blocking_category=want_cat)
                        if hit is not None:
                            _target, path, eff = hit
                            with self.session.source(callable_.source_file):
                                self.session.error(
                                    f"@{ann.name} callable '{callable_.label}' reaches forbidden @blocking({want_cat}) "
                                    f"operation '{eff.operation}' via {' -> '.join(path)}",
                                    eff.line,
                                    eff.col,
                                )
                    else:
                        hit = self._find_effect_path(
                            key,
                            forbidden_tag=forbidden,
                            callable_tags=callable_tags,
                        )
                        if hit is not None:
                            target, path, _eff = hit
                            with self.session.source(callable_.source_file):
                                self.session.error(
                                    f"@{ann.name} callable '{callable_.label}' reaches forbidden @{forbidden} "
                                    f"callable '{target.label}' via {' -> '.join(path)}",
                                    callable_.declaration.line,
                                    callable_.declaration.col,
                                )

        # 2. Direct-caller `requiresCaller` rules.
        for caller_key, caller in self.callables.items():
            caller_tags = callable_tags[caller_key]
            for event in caller.events:
                if not isinstance(event, RealtimeEdge):
                    continue
                callee_key = event.target
                if callee_key not in self.callables:
                    continue
                callee = self.callables[callee_key]
                callee_tags = callable_tags[callee_key]
                for tag in sorted(callee_tags):
                    ann = self.index.annotation_table.get(tag)
                    if ann is None or not ann.requires_caller:
                        continue
                    if ann.name in caller_tags:
                        continue
                    for req in ann.requires_caller:
                        if req not in caller_tags:
                            with self.session.source(caller.source_file):
                                self.session.error(
                                    f"Callable '{caller.label}' cannot call @{ann.name} callable '{callee.label}' "
                                    f"without @{req}",
                                    event.line,
                                    event.col,
                                )

    def _report_ui_escapes(self, program: ast.Program) -> None:
        for declaration in program.declarations:
            source_file = getattr(declaration, "source_file", None)
            if CompilerStdlibSource.authenticated(source_file) or isinstance(source_file, NativeHeaderSource):
                continue
            if isinstance(declaration, ast.FunctionDecl):
                if id(declaration.body) in self.session.unreached_stdlib_bodies:
                    continue
                if getattr(declaration, "ui_blocking", False):
                    with self.session.source(source_file):
                        self.session.warning(
                            f"@ui(blocking) escape hatch on '{declaration.name}'",
                            declaration.line,
                            declaration.col,
                        )
            elif isinstance(declaration, ast.ClassDecl):
                if declaration.is_aspect:
                    continue
                for member in declaration.members:
                    if not isinstance(member, ast.MethodDecl):
                        continue
                    if id(member.body) in self.session.unreached_stdlib_bodies:
                        continue
                    if getattr(member, "ui_blocking", False):
                        with self.session.source(source_file):
                            self.session.warning(
                                f"@ui(blocking) escape hatch on '{declaration.name}.{member.name}'",
                                member.line,
                                member.col,
                            )

    def _collect_interface_ui_methods(self) -> None:
        for iface_name in self.index.interface_table:
            visited: set[str] = set()
            current: str | None = iface_name
            while current and current not in visited:
                visited.add(current)
                cur_info = self.index.interface_table.get(current)
                if cur_info is None:
                    break
                for method_name, sig in cur_info.methods.items():
                    if getattr(sig, "is_ui", False):
                        self._interface_ui_methods.add((iface_name, method_name))
                current = cur_info.parent

    def _class_interfaces(self, class_name: str) -> list[str]:
        result: list[str] = []
        seen_classes: set[str] = set()
        seen_ifaces: set[str] = set()
        cur: str | None = class_name
        while cur and cur not in seen_classes:
            seen_classes.add(cur)
            info = self.index.class_table.get(cur)
            if info is None:
                break
            for iface in info.interfaces:
                stack = [iface]
                while stack:
                    name = stack.pop()
                    if not name or name in seen_ifaces:
                        continue
                    seen_ifaces.add(name)
                    result.append(name)
                    iinfo = self.index.interface_table.get(name)
                    if iinfo is not None and iinfo.parent:
                        stack.append(iinfo.parent)
            cur = info.parent
        return result

    def _class_method_is_ui_root(self, class_name: str, member: ast.MethodDecl) -> bool:
        if getattr(member, "ui_blocking", False):
            return False
        if getattr(member, "is_ui", False):
            return True
        if member.is_constructor or member.access == "class":
            return False
        for iface in self._class_interfaces(class_name):
            if (iface, member.name) in self._interface_ui_methods:
                return True
        info = self.index.class_table.get(class_name)
        seen: set[str] = {class_name}
        cur = info.parent if info is not None else None
        while cur and cur not in seen:
            seen.add(cur)
            pinfo = self.index.class_table.get(cur)
            if pinfo is None:
                break
            pmethod = pinfo.methods.get(member.name)
            if pmethod is not None and getattr(pmethod, "is_ui", False) and not getattr(pmethod, "ui_blocking", False):
                return True
            cur = pinfo.parent
        return False

    def _has_ui_root(self, program: ast.Program) -> bool:
        for declaration in program.declarations:
            if isinstance(declaration, ast.FunctionDecl):
                if id(declaration.body) in self.session.unreached_stdlib_bodies:
                    continue
                if getattr(declaration, "is_ui", False) and not getattr(declaration, "ui_blocking", False):
                    return True
            elif isinstance(declaration, ast.ClassDecl):
                if declaration.is_aspect:
                    continue
                for member in declaration.members:
                    if isinstance(member, ast.MethodDecl):
                        if id(member.body) in self.session.unreached_stdlib_bodies:
                            continue
                        if self._class_method_is_ui_root(declaration.name, member):
                            return True
        return False

    def _index_callables(self, program: ast.Program) -> None:
        for declaration in program.declarations:
            source_file = getattr(declaration, "source_file", None)
            if isinstance(declaration, ast.FunctionDecl):
                if id(declaration.body) in self.session.unreached_stdlib_bodies:
                    continue
                key = f"function:{declaration.name}"
                self._add_callable(key, declaration.name, declaration, declaration.body, source_file)
                if getattr(declaration, "is_ui", False) and not getattr(declaration, "ui_blocking", False):
                    self._ui_roots.add(key)
            elif isinstance(declaration, ast.ClassDecl):
                if declaration.is_aspect:
                    continue
                for member in declaration.members:
                    if isinstance(member, ast.MethodDecl):
                        if id(member.body) in self.session.unreached_stdlib_bodies:
                            continue
                        label = f"{declaration.name}.{member.name}"
                        key = f"method:{label}"
                        self._add_callable(key, label, member, member.body, source_file)
                        if self._class_method_is_ui_root(declaration.name, member):
                            self._ui_roots.add(key)
                    elif isinstance(member, ast.PropertyDecl):
                        if member.has_getter and id(member.getter_body) not in self.session.unreached_stdlib_bodies:
                            gkey = f"property:{declaration.name}.{member.name}:get"
                            self._property_keys[(declaration.name, member.name, "get")] = gkey
                            self._add_callable(
                                gkey, f"{declaration.name}.{member.name}.get", member, member.getter_body, source_file
                            )
                        if member.has_setter and id(member.setter_body) not in self.session.unreached_stdlib_bodies:
                            skey = f"property:{declaration.name}.{member.name}:set"
                            self._property_keys[(declaration.name, member.name, "set")] = skey
                            self._add_callable(
                                skey,
                                f"{declaration.name}.{member.name}.set",
                                member,
                                member.setter_body,
                                source_file,
                                is_setter=True,
                            )

    def _index_dispatch_tables(self, program: ast.Program) -> None:
        for declaration in program.declarations:
            if not isinstance(declaration, ast.ClassDecl) or declaration.is_abstract or declaration.is_aspect:
                continue
            class_name = declaration.name
            info = self.index.class_table.get(class_name)
            if info is None:
                continue
            for iface in self._class_interfaces(class_name):
                seen_ifaces: set[str] = set()
                cur_iface: str | None = iface
                while cur_iface and cur_iface not in seen_ifaces:
                    seen_ifaces.add(cur_iface)
                    iinfo = self.index.interface_table.get(cur_iface)
                    if iinfo is None:
                        break
                    for method_name in iinfo.methods:
                        impl = info.methods.get(method_name)
                        if impl is None:
                            continue
                        target = self._declaration_keys.get(id(impl))
                        if target is not None:
                            bucket = self._interface_implementors.setdefault((iface, method_name), [])
                            if target not in bucket:
                                bucket.append(target)
                    cur_iface = iinfo.parent
            for member in declaration.members:
                if not isinstance(member, ast.MethodDecl) or member.is_constructor or member.access == "class":
                    continue
                target = self._declaration_keys.get(id(member))
                if target is None:
                    continue
                seen: set[str] = {class_name}
                cur = info.parent
                while cur and cur not in seen:
                    seen.add(cur)
                    pinfo = self.index.class_table.get(cur)
                    if pinfo is None:
                        break
                    if member.name in pinfo.methods:
                        bucket = self._override_implementors.setdefault((cur, member.name), [])
                        if target not in bucket:
                            bucket.append(target)
                    cur = pinfo.parent

    def _add_callable(self, key, label, declaration, body, source_file, *, is_setter: bool = False) -> None:
        local_names = {parameter.name for parameter in getattr(declaration, "params", ())}
        if is_setter:
            local_names.add("value")
        if body is not None:
            for node in RealtimeAnalyzer._walk(body):
                if isinstance(node, ast.VarDeclStmt):
                    local_names.add(node.name)
        callable_ = RealtimeCallable(
            key=key,
            label=label,
            declaration=declaration,
            body=body,
            source_file=source_file,
            local_names=frozenset(local_names),
        )
        self.callables[key] = callable_
        self._declaration_keys[id(declaration)] = key

    def _scan_callable(self, callable_: RealtimeCallable) -> None:
        declaration = callable_.declaration
        explicit_effect = getattr(declaration, "ui_effect", "")
        if explicit_effect:
            self._effect(callable_, explicit_effect, f"{callable_.label}()", declaration)
            return
        if getattr(declaration, "ui_blocking", False):
            return
        declared_effect = self._external_blocking_effects.get(callable_.label, "")
        if declared_effect:
            self._effect(callable_, declared_effect, f"{callable_.label}()", declaration)
            return
        if callable_.body is None:
            return
        if callable_.key.startswith("method:") or callable_.key.startswith("property:"):
            self._current_owner = callable_.label.split(".", 1)[0]
        else:
            self._current_owner = ""
        self._visit(callable_, callable_.body)
        self._current_owner = ""

    def _visit(
        self, callable_: RealtimeCallable, node, *, callee: bool = False, assignment_target: bool = False
    ) -> None:
        if node is None or isinstance(node, (str, int, float, bool, ast.TypeExpr)):
            return
        if isinstance(node, (list, tuple)):
            for item in node:
                self._visit(callable_, item)
            return
        if isinstance(node, ast.ParallelForStmt):
            self._effect(callable_, "thread_wait", "parallel for", node)
            self._visit(callable_, node.iterable)
            self._visit(callable_, node.body)
            return
        if isinstance(node, ast.CallExpr):
            self._call_event(callable_, node)
            self._visit_callee(callable_, node.callee)
            for arg in node.args:
                self._visit(callable_, arg)
            return
        if isinstance(node, ast.NewExpr):
            target = f"method:{node.type.base}.{node.type.base}"
            if target in self.callables:
                self._edge(callable_, target, node)
            for arg in node.args:
                self._visit(callable_, arg)
            return
        if isinstance(node, ast.AssignExpr):
            if isinstance(node.target, ast.FieldAccessExpr):
                self._property_event(callable_, node.target, "set")
            self._visit(callable_, node.target, assignment_target=True)
            self._visit(callable_, node.value)
            return
        if isinstance(node, ast.FieldAccessExpr):
            if not callee and not assignment_target:
                self._property_event(callable_, node, "get")
            self._visit(callable_, node.obj)
            return
        if isinstance(node, ast.LambdaExpr):
            # Lambdas passed to async executors are not executed synchronously here.
            return
        if dataclasses.is_dataclass(node):
            for node_field in dataclasses.fields(node):
                if node_field.name in {"line", "col", "source_file", "name_line", "name_col"}:
                    continue
                self._visit(callable_, getattr(node, node_field.name))

    def _visit_callee(self, callable_: RealtimeCallable, callee) -> None:
        if isinstance(callee, ast.FieldAccessExpr):
            self._visit(callable_, callee.obj)
        elif not isinstance(callee, ast.Identifier):
            self._visit(callable_, callee)

    def _call_event(self, callable_: RealtimeCallable, call: ast.CallExpr) -> None:
        callee = call.callee
        if isinstance(callee, ast.Identifier):
            name = callee.name
            if name in callable_.local_names or name in self.index.global_declarations:
                return
            if id(call) in self.session.gpu_value_call_ids:
                return
            declaration = self.index.function_table.get(name)
            if declaration is not None and id(call) not in self.session.hosted_call_ids:
                if id(declaration) in self._declaration_keys:
                    self._edge(callable_, self._declaration_keys[id(declaration)], call)
                    return
                seeded_effect = getattr(declaration, "ui_effect", "") or self._external_blocking_effects.get(name, "")
                if seeded_effect:
                    self._effect(callable_, seeded_effect, f"{name}()", call)
                    return
                self._external_call(callable_, name, call)
                return
            if name in self.index.class_table:
                ctor_key = f"method:{name}.{name}"
                if ctor_key in self.callables:
                    self._edge(callable_, ctor_key, call)
                return
            self._external_call(callable_, name, call)
            return
        if isinstance(callee, ast.FieldAccessExpr):
            if isinstance(callee.obj, ast.SuperExpr):
                if self._current_owner:
                    info = self.index.class_table.get(self._current_owner)
                    if info is not None and info.parent:
                        pinfo = self.index.class_table.get(info.parent)
                        if pinfo is not None:
                            decl = pinfo.methods.get(callee.field)
                            if decl is not None:
                                self._source_call(callable_, decl, call)
                return
            if isinstance(callee.obj, ast.GenericTypeRef) and callee.obj.type.base in self.index.class_table:
                owner = callee.obj.type.base
                info = self.index.class_table[owner]
                decl = info.methods.get(callee.field)
                if decl is not None:
                    self._source_call(callable_, decl, call, owner=owner)
                return
            if isinstance(callee.obj, ast.Identifier) and callee.obj.name in self.index.class_table:
                owner = callee.obj.name
                info = self.index.class_table[owner]
                decl = info.methods.get(callee.field)
                if decl is not None:
                    self._source_call(callable_, decl, call, owner=owner)
                return
            receiver = self.session.node_types.get(id(callee.obj))
            if receiver is None:
                return
            if receiver.base == "Mutex":
                if callee.field == "lock":
                    self._effect(callable_, "thread_wait", "Mutex.lock()", call)
                return
            if receiver.base in self.index.interface_table:
                if (receiver.base, callee.field) in self._interface_ui_methods:
                    return
                for target in self._interface_implementors.get((receiver.base, callee.field), ()):
                    self._edge(callable_, target, call)
                return
            if receiver.base in self.index.class_table:
                info = self.index.class_table[receiver.base]
                decl = info.methods.get(callee.field)
                if decl is not None:
                    self._source_call(callable_, decl, call, owner=receiver.base)
                for target in self._override_implementors.get((receiver.base, callee.field), ()):
                    self._edge(callable_, target, call)

    def _source_call(self, callable_: RealtimeCallable, declaration, call, *, owner: str = "") -> None:
        target = self._declaration_keys.get(id(declaration))
        if target is not None:
            self._edge(callable_, target, call)
            return
        explicit_effect = getattr(declaration, "ui_effect", "")
        if explicit_effect:
            label = f"{owner}.{declaration.name}" if owner else declaration.name
            self._effect(callable_, explicit_effect, f"{label}()", call)
            return
        if getattr(declaration, "ui_blocking", False):
            return
        label = f"{owner}.{declaration.name}" if owner else declaration.name
        seeded_effect = self._external_blocking_effects.get(label, "")
        if seeded_effect:
            self._effect(callable_, seeded_effect, f"{label}()", call)

    def _property_event(self, callable_: RealtimeCallable, access: ast.FieldAccessExpr, kind: str) -> None:
        owner = None
        if isinstance(access.obj, ast.GenericTypeRef) and access.obj.type.base in self.index.class_table:
            owner = access.obj.type.base
        elif isinstance(access.obj, ast.Identifier) and access.obj.name in self.index.class_table:
            owner = access.obj.name
        else:
            receiver = self.session.node_types.get(id(access.obj))
            if receiver is not None and receiver.base in self.index.class_table:
                owner = receiver.base
        if owner is None:
            return
        info = self.index.class_table[owner]
        if access.field not in info.properties and access.field not in info.static_properties:
            return
        declared_owner = info.property_owners.get(access.field, owner)
        target = self._property_keys.get((declared_owner, access.field, kind))
        if target is not None:
            self._edge(callable_, target, access)

    def _external_call(self, callable_: RealtimeCallable, name: str, node) -> None:
        category = self._external_ui_category(name)
        if category:
            self._effect(callable_, category, f"external call '{name}()'", node)

    @classmethod
    def _external_ui_category(cls, name: str) -> str:
        if name in cls._BLOCKING_IO_CALLS:
            return "blocking_io"
        if name in cls._GPU_WAIT_CALLS:
            return "gpu_wait"
        if name in cls._THREAD_WAIT_CALLS:
            return "thread_wait"
        if name in cls._PROCESS_SPAWN_CALLS:
            return "process_spawn"
        return ""

    def _edge(self, callable_: RealtimeCallable, target: str, node) -> None:
        if not callable_.settled:
            callable_.events.append(RealtimeEdge(target, node.line, node.col))

    def _effect(self, callable_: RealtimeCallable, category: str, operation: str, node) -> None:
        if callable_.settled:
            return
        callable_.settled = True
        callable_.events.append(
            RealtimeEffect(
                category,
                operation,
                getattr(node, "line", 0),
                getattr(node, "col", 0),
                callable_.source_file,
            )
        )

    def _fixed_point(self) -> tuple[set[str], dict[str, RealtimeWitness]]:
        unsafe = {
            key
            for key, callable_ in self.callables.items()
            if any(isinstance(event, RealtimeEffect) for event in callable_.events)
        }
        changed = True
        while changed:
            changed = False
            for key, callable_ in self.callables.items():
                if key in unsafe:
                    continue
                if any(isinstance(event, RealtimeEdge) and event.target in unsafe for event in callable_.events):
                    unsafe.add(key)
                    changed = True
        summaries = {}
        for key in self.callables:
            if key in unsafe and key in self._ui_roots:
                witness = self._first_witness(key, unsafe, frozenset())
                if witness is not None:
                    summaries[key] = witness
        return unsafe, summaries

    def _report_unmarked_blocking(
        self,
        unsafe: set[str],
        *,
        exported_package_files: frozenset[str],
        as_error: bool,
    ) -> None:
        for key, callable_ in self.callables.items():
            if key not in unsafe:
                continue
            source_file = callable_.source_file
            if CompilerStdlibSource.authenticated(source_file) or isinstance(source_file, NativeHeaderSource):
                continue
            declaration = callable_.declaration
            if isinstance(declaration, ast.PropertyDecl):
                continue
            if getattr(declaration, "ui_effect", "") or getattr(declaration, "ui_blocking", False):
                continue
            if getattr(declaration, "is_ui", False) or key in self._ui_roots:
                continue
            if isinstance(declaration, ast.FunctionDecl):
                if declaration.name in {"main", "btrc_main"}:
                    continue
                if getattr(declaration.return_type, "is_static", False):
                    continue
            elif isinstance(declaration, ast.MethodDecl):
                if declaration.is_constructor or declaration.name == "__del__":
                    continue
                if declaration.access == "private" or getattr(declaration, "is_private_static", False):
                    continue
            witness = self._first_witness(key, unsafe, frozenset())
            if witness is None:
                continue
            is_direct_syscall = len(witness.path) == 0
            is_exported_pkg = False
            if isinstance(source_file, str) and source_file and exported_package_files:
                is_exported_pkg = os.path.normcase(os.path.realpath(source_file)) in exported_package_files
            if not is_direct_syscall and not is_exported_pkg:
                continue
            labels = [callable_.label]
            for edge in witness.path:
                target = self.callables.get(edge.target)
                labels.append(target.label if target is not None else edge.target)
            effect = witness.effect
            message = (
                f"unmarked blocking callable '{callable_.label}' reaches {effect.category} "
                f"operation '{effect.operation}' via {' -> '.join(labels)}; "
                f"add @blocking({effect.category}) or @ui(blocking)"
            )
            with self.session.source(source_file):
                if as_error:
                    self.session.error(message, declaration.line, declaration.col)
                else:
                    self.session.warning(message, declaration.line, declaration.col)

    def _first_witness(self, key: str, unsafe: set[str], visiting: frozenset[str]) -> RealtimeWitness | None:
        if key in visiting:
            return None
        visiting = visiting | {key}
        callable_ = self.callables[key]
        for event in callable_.events:
            if isinstance(event, RealtimeEffect):
                return RealtimeWitness(event)
            if event.target not in unsafe or event.target in visiting:
                continue
            downstream = self._first_witness(event.target, unsafe, visiting)
            if downstream is not None:
                return RealtimeWitness(downstream.effect, (event, *downstream.path))
        return None

    def _report(self, root: RealtimeCallable, witness: RealtimeWitness) -> None:
        labels = [root.label]
        for edge in witness.path:
            target = self.callables.get(edge.target)
            labels.append(target.label if target is not None else edge.target)
        effect = witness.effect
        message = (
            f"@ui callable '{root.label}' reaches forbidden {effect.category} "
            f"operation '{effect.operation}' via {' -> '.join(labels)}"
        )
        with self.session.source(effect.source_file):
            self.session.error(message, effect.line, effect.col)


class VerifiabilityAnalyzer:
    """Enforce ``@nothrow``, ``@noalloc``, ``@alloc(arena)``, and ``@must_close``."""

    _HEAP_CALLS = frozenset({"malloc", "calloc", "realloc", "aligned_alloc", "strdup", "strndup"})
    _STRING_ALLOC_METHODS = frozenset(
        {
            "substring",
            "concat",
            "split",
            "join",
            "replace",
            "trim",
            "toUpper",
            "toLower",
            "repeat",
            "padStart",
            "padEnd",
        }
    )
    _COLLECTION_ALLOC_TYPES = frozenset({"Vector", "Array", "List", "Map", "Set", "Bytes", "StringBuilder"})
    _COLLECTION_ALLOC_METHODS = frozenset(
        {
            "push",
            "append",
            "appendBytes",
            "insert",
            "put",
            "add",
            "reserve",
            "resize",
            "clone",
            "copy",
            "concat",
            "toString",
            "fromString",
            "slice",
        }
    )
    _ARENA_EXEMPT_TYPES = frozenset({"Arena", "BufferPool", "SlabPool", "ObjectPool"})
    _DEFAULT_CLOSE_METHODS = frozenset({"close", "submit", "release", "cancel", "destroy", "restore", "finish"})
    _STORAGE_METHODS = frozenset({"push", "put", "add", "set", "insert", "append"})

    def __init__(self, session: AnalysisSession, index: DeclarationIndex) -> None:
        self.session = session
        self.index = index
        self.callables: dict[str, RealtimeCallable] = {}
        self._declaration_keys: dict[int, str] = {}
        self._property_keys: dict[tuple[str, str, str], str] = {}
        self._interface_implementors: dict[tuple[str, str], list[str]] = {}
        self._override_implementors: dict[tuple[str, str], list[str]] = {}
        self._nothrow_roots: set[str] = set()
        self._noalloc_roots: set[str] = set()
        self._alloc_arena_roots: set[str] = set()
        self._must_close_classes: dict[str, frozenset[str]] = {}
        self._consuming_params: set[tuple[str, int]] = set()
        self._borrowing_returns: set[str] = set()
        self._current_owner: str = ""

    def analyze(self, program: ast.Program) -> None:
        self._collect_must_close_classes(program)
        has_nothrow, has_noalloc, has_alloc_arena = self._has_effect_roots(program)
        if not (has_nothrow or has_noalloc or has_alloc_arena or self._must_close_classes):
            return
        self._index_callables(program)
        self._index_dispatch_tables()
        if has_nothrow:
            self._check_nothrow()
        if has_noalloc:
            self._check_alloc(arena_allowed=False)
        if has_alloc_arena:
            self._check_alloc(arena_allowed=True)
        if self._must_close_classes:
            self._check_must_close()

    def _collect_must_close_classes(self, program: ast.Program) -> None:
        for decl in program.declarations:
            if isinstance(decl, ast.ClassDecl) and getattr(decl, "must_close", False):
                raw = getattr(decl, "must_close_methods", "") or ""
                methods = (
                    frozenset(m.strip() for m in raw.split(",") if m.strip()) if raw else self._DEFAULT_CLOSE_METHODS
                )
                self._must_close_classes[decl.name] = methods

    def _has_effect_roots(self, program: ast.Program) -> tuple[bool, bool, bool]:
        has_nt = False
        has_na = False
        has_aa = False
        for decl in program.declarations:
            if isinstance(decl, ast.FunctionDecl):
                if decl.body is None or id(decl.body) in self.session.unreached_stdlib_bodies:
                    continue
                if getattr(decl, "is_nothrow", False):
                    has_nt = True
                if getattr(decl, "is_noalloc", False):
                    has_na = True
                if getattr(decl, "is_alloc_arena", False):
                    has_aa = True
            elif isinstance(decl, ast.ClassDecl):
                if decl.is_aspect:
                    continue
                for member in decl.members:
                    if not isinstance(member, ast.MethodDecl) or member.body is None:
                        continue
                    if id(member.body) in self.session.unreached_stdlib_bodies:
                        continue
                    if getattr(member, "is_nothrow", False):
                        has_nt = True
                    if getattr(member, "is_noalloc", False):
                        has_na = True
                    if getattr(member, "is_alloc_arena", False):
                        has_aa = True
        return has_nt, has_na, has_aa

    def _index_callables(self, program: ast.Program) -> None:
        for decl in program.declarations:
            source_file = getattr(decl, "source_file", None)
            if isinstance(decl, ast.FunctionDecl):
                if decl.body is None or id(decl.body) in self.session.unreached_stdlib_bodies:
                    continue
                key = f"function:{decl.name}"
                self._add_callable(key, decl.name, decl, decl.body, source_file)
                if getattr(decl, "is_nothrow", False):
                    self._nothrow_roots.add(key)
                if getattr(decl, "is_noalloc", False):
                    self._noalloc_roots.add(key)
                if getattr(decl, "is_alloc_arena", False):
                    self._alloc_arena_roots.add(key)
            elif isinstance(decl, ast.ClassDecl):
                if decl.is_aspect:
                    continue
                for member in decl.members:
                    if isinstance(member, ast.MethodDecl):
                        if member.body is None or id(member.body) in self.session.unreached_stdlib_bodies:
                            continue
                        label = f"{decl.name}.{member.name}"
                        key = f"method:{label}"
                        self._add_callable(key, label, member, member.body, source_file)
                        if getattr(member, "is_nothrow", False):
                            self._nothrow_roots.add(key)
                        if getattr(member, "is_noalloc", False):
                            self._noalloc_roots.add(key)
                        if getattr(member, "is_alloc_arena", False):
                            self._alloc_arena_roots.add(key)
                    elif isinstance(member, ast.PropertyDecl):
                        if (
                            member.getter_body is not None
                            and id(member.getter_body) not in self.session.unreached_stdlib_bodies
                        ):
                            gkey = f"property:{decl.name}.{member.name}:get"
                            self._property_keys[(decl.name, member.name, "get")] = gkey
                            self._add_callable(
                                gkey, f"{decl.name}.{member.name}.get", member, member.getter_body, source_file
                            )
                        if (
                            member.setter_body is not None
                            and id(member.setter_body) not in self.session.unreached_stdlib_bodies
                        ):
                            skey = f"property:{decl.name}.{member.name}:set"
                            self._property_keys[(decl.name, member.name, "set")] = skey
                            self._add_callable(
                                skey, f"{decl.name}.{member.name}.set", member, member.setter_body, source_file
                            )

    def _add_callable(self, key: str, label: str, decl, body: ast.Block, source_file) -> None:
        callable_ = RealtimeCallable(key, label, decl, body, source_file, frozenset())
        self.callables[key] = callable_
        self._declaration_keys[id(decl)] = key

    def _class_interfaces(self, class_name: str) -> set[str]:
        result: set[str] = set()
        seen: set[str] = set()
        cur: str | None = class_name
        while cur and cur not in seen and cur in self.index.class_table:
            seen.add(cur)
            info = self.index.class_table[cur]
            for iface in info.interfaces:
                stack = [iface]
                while stack:
                    iname = stack.pop()
                    if not iname or iname in result:
                        continue
                    result.add(iname)
                    iinfo = self.index.interface_table.get(iname)
                    if iinfo is not None and iinfo.parent:
                        stack.append(iinfo.parent)
            cur = info.parent
        return result

    def _index_dispatch_tables(self) -> None:
        for class_name, info in self.index.class_table.items():
            if info.is_abstract:
                continue
            for iface in self._class_interfaces(class_name):
                iinfo = self.index.interface_table.get(iface)
                if iinfo is None:
                    continue
                for mname in iinfo.methods:
                    impl = info.methods.get(mname)
                    if impl is not None and id(impl) in self._declaration_keys:
                        self._interface_implementors.setdefault((iface, mname), []).append(
                            self._declaration_keys[id(impl)]
                        )
            seen: set[str] = {class_name}
            cur = info.parent
            while cur and cur not in seen and cur in self.index.class_table:
                seen.add(cur)
                pinfo = self.index.class_table[cur]
                for mname, impl in info.methods.items():
                    if mname in pinfo.methods and id(impl) in self._declaration_keys:
                        target = self._declaration_keys[id(impl)]
                        if target != self._declaration_keys.get(id(pinfo.methods[mname])):
                            self._override_implementors.setdefault((cur, mname), []).append(target)
                cur = pinfo.parent

    def _reset_events(self) -> None:
        for callable_ in self.callables.values():
            callable_.events.clear()
            callable_.settled = False

    def _owner_of(self, callable_: RealtimeCallable) -> str:
        return callable_.label.split(".", 1)[0] if "." in callable_.label else ""

    def _add_edge(self, callable_: RealtimeCallable, target: str, node) -> None:
        if not callable_.settled:
            callable_.events.append(RealtimeEdge(target, getattr(node, "line", 0), getattr(node, "col", 0)))

    def _add_effect(self, callable_: RealtimeCallable, category: str, operation: str, node) -> None:
        if callable_.settled:
            return
        callable_.settled = True
        callable_.events.append(
            RealtimeEffect(
                category,
                operation,
                getattr(node, "line", 0),
                getattr(node, "col", 0),
                callable_.source_file,
            )
        )

    def _resolve_call_edges(self, callable_: RealtimeCallable, call: ast.CallExpr, *, arena_allowed: bool) -> None:
        callee = call.callee
        if isinstance(callee, ast.Identifier):
            name = callee.name
            if name in self.index.function_table:
                target = self._declaration_keys.get(id(self.index.function_table[name]))
                if target is not None:
                    self._add_edge(callable_, target, call)
                return
            if name in self.index.class_table:
                ctor = self.index.class_table[name].methods.get(name)
                if ctor is not None:
                    target = self._declaration_keys.get(id(ctor))
                    if target is not None:
                        self._add_edge(callable_, target, call)
                return
            return
        if isinstance(callee, ast.FieldAccessExpr):
            if isinstance(callee.obj, ast.SuperExpr):
                if self._current_owner:
                    info = self.index.class_table.get(self._current_owner)
                    if info is not None and info.parent:
                        pinfo = self.index.class_table.get(info.parent)
                        if pinfo is not None:
                            decl = pinfo.methods.get(callee.field)
                            if decl is not None and id(decl) in self._declaration_keys:
                                self._add_edge(callable_, self._declaration_keys[id(decl)], call)
                return
            if isinstance(callee.obj, ast.GenericTypeRef) and callee.obj.type.base in self.index.class_table:
                owner = callee.obj.type.base
                if arena_allowed and owner in self._ARENA_EXEMPT_TYPES:
                    return
                decl = self.index.class_table[owner].methods.get(callee.field)
                if decl is not None and id(decl) in self._declaration_keys:
                    self._add_edge(callable_, self._declaration_keys[id(decl)], call)
                return
            if isinstance(callee.obj, ast.Identifier) and callee.obj.name in self.index.class_table:
                owner = callee.obj.name
                if arena_allowed and owner in self._ARENA_EXEMPT_TYPES:
                    return
                decl = self.index.class_table[owner].methods.get(callee.field)
                if decl is not None and id(decl) in self._declaration_keys:
                    self._add_edge(callable_, self._declaration_keys[id(decl)], call)
                return
            receiver = self.session.node_types.get(id(callee.obj))
            if receiver is None:
                return
            if arena_allowed and receiver.base in self._ARENA_EXEMPT_TYPES:
                return
            if receiver.base in self.index.interface_table:
                for target in self._interface_implementors.get((receiver.base, callee.field), ()):
                    self._add_edge(callable_, target, call)
                return
            if receiver.base in self.index.class_table:
                decl = self.index.class_table[receiver.base].methods.get(callee.field)
                if decl is not None and id(decl) in self._declaration_keys:
                    self._add_edge(callable_, self._declaration_keys[id(decl)], call)
                for target in self._override_implementors.get((receiver.base, callee.field), ()):
                    self._add_edge(callable_, target, call)

    def _resolve_property_edge(self, callable_: RealtimeCallable, access: ast.FieldAccessExpr, kind: str) -> None:
        owner = None
        if isinstance(access.obj, ast.GenericTypeRef) and access.obj.type.base in self.index.class_table:
            owner = access.obj.type.base
        elif isinstance(access.obj, ast.Identifier) and access.obj.name in self.index.class_table:
            owner = access.obj.name
        else:
            receiver = self.session.node_types.get(id(access.obj))
            if receiver is not None and receiver.base in self.index.class_table:
                owner = receiver.base
        if owner is None:
            return
        info = self.index.class_table[owner]
        if access.field not in info.properties and access.field not in info.static_properties:
            return
        declared_owner = info.property_owners.get(access.field, owner)
        target = self._property_keys.get((declared_owner, access.field, kind))
        if target is not None:
            self._add_edge(callable_, target, access)

    def _fixed_point(self, roots: set[str]) -> dict[str, RealtimeWitness]:
        unsafe = {
            key
            for key, callable_ in self.callables.items()
            if any(isinstance(ev, RealtimeEffect) for ev in callable_.events)
        }
        changed = True
        while changed:
            changed = False
            for key, callable_ in self.callables.items():
                if key in unsafe:
                    continue
                if any(isinstance(ev, RealtimeEdge) and ev.target in unsafe for ev in callable_.events):
                    unsafe.add(key)
                    changed = True
        summaries: dict[str, RealtimeWitness] = {}
        for key in self.callables:
            if key in unsafe and key in roots:
                witness = self._first_witness(key, unsafe, frozenset())
                if witness is not None:
                    summaries[key] = witness
        return summaries

    def _first_witness(self, key: str, unsafe: set[str], visiting: frozenset[str]) -> RealtimeWitness | None:
        if key in visiting:
            return None
        visiting = visiting | {key}
        callable_ = self.callables[key]
        for ev in callable_.events:
            if isinstance(ev, RealtimeEffect):
                return RealtimeWitness(ev)
            if ev.target not in unsafe or ev.target in visiting:
                continue
            downstream = self._first_witness(ev.target, unsafe, visiting)
            if downstream is not None:
                return RealtimeWitness(downstream.effect, (ev, *downstream.path))
        return None

    def _witness_path(self, root: RealtimeCallable, witness: RealtimeWitness) -> str:
        labels = [root.label]
        for edge in witness.path:
            target = self.callables.get(edge.target)
            labels.append(target.label if target is not None else edge.target)
        return " -> ".join(labels)

    # ---- @nothrow ----

    def _check_nothrow(self) -> None:
        self._reset_events()
        for callable_ in self.callables.values():
            if callable_.body is None:
                continue
            self._current_owner = self._owner_of(callable_)
            self._scan_nothrow_stmt(callable_, callable_.body, 0)
        for key, witness in self._fixed_point(self._nothrow_roots).items():
            root = self.callables[key]
            effect = witness.effect
            msg = (
                f"@nothrow callable '{root.label}' reaches forbidden throw operation "
                f"'{effect.operation}' via {self._witness_path(root, witness)}"
            )
            with self.session.source(effect.source_file):
                self.session.error(msg, effect.line, effect.col)

    def _scan_nothrow_stmt(self, callable_: RealtimeCallable, stmt, catch_depth: int) -> None:
        if stmt is None or callable_.settled:
            return
        if isinstance(stmt, ast.Block):
            for child in stmt.statements:
                self._scan_nothrow_stmt(callable_, child, catch_depth)
        elif isinstance(stmt, ast.ThrowStmt):
            self._scan_nothrow_expr(callable_, stmt.expr, catch_depth)
            if catch_depth == 0:
                self._add_effect(callable_, "throw", "throw statement", stmt)
        elif isinstance(stmt, ast.TryCatchStmt):
            has_catch = stmt.catch_block is not None
            self._scan_nothrow_stmt(callable_, stmt.try_block, catch_depth + (1 if has_catch else 0))
            if stmt.catch_block is not None:
                self._scan_nothrow_stmt(callable_, stmt.catch_block, catch_depth)
            if stmt.finally_block is not None:
                self._scan_nothrow_stmt(callable_, stmt.finally_block, catch_depth)
        elif isinstance(stmt, ast.VarDeclStmt):
            self._scan_nothrow_expr(callable_, stmt.initializer, catch_depth)
        elif isinstance(stmt, ast.ReturnStmt):
            self._scan_nothrow_expr(callable_, stmt.value, catch_depth)
        elif isinstance(stmt, ast.ExprStmt):
            self._scan_nothrow_expr(callable_, stmt.expr, catch_depth)
        elif isinstance(stmt, ast.IfStmt):
            self._scan_nothrow_expr(callable_, stmt.condition, catch_depth)
            self._scan_nothrow_stmt(callable_, stmt.then_block, catch_depth)
            if isinstance(stmt.else_block, ast.ElseBlock):
                self._scan_nothrow_stmt(callable_, stmt.else_block.body, catch_depth)
            elif isinstance(stmt.else_block, ast.ElseIf):
                self._scan_nothrow_stmt(callable_, stmt.else_block.if_stmt, catch_depth)
        elif isinstance(stmt, (ast.WhileStmt, ast.DoWhileStmt)):
            self._scan_nothrow_expr(callable_, stmt.condition, catch_depth)
            self._scan_nothrow_stmt(callable_, stmt.body, catch_depth)
        elif isinstance(stmt, (ast.ForInStmt, ast.ParallelForStmt)):
            self._scan_nothrow_expr(callable_, stmt.iterable, catch_depth)
            self._scan_nothrow_stmt(callable_, stmt.body, catch_depth)
        elif isinstance(stmt, ast.CForStmt):
            if isinstance(stmt.init, ast.ForInitVar):
                for d in stmt.init.declarations:
                    self._scan_nothrow_stmt(callable_, d, catch_depth)
            elif isinstance(stmt.init, ast.ForInitExpr):
                self._scan_nothrow_expr(callable_, stmt.init.expression, catch_depth)
            self._scan_nothrow_expr(callable_, stmt.condition, catch_depth)
            self._scan_nothrow_expr(callable_, stmt.update, catch_depth)
            self._scan_nothrow_stmt(callable_, stmt.body, catch_depth)
        elif isinstance(stmt, ast.SwitchStmt):
            self._scan_nothrow_expr(callable_, stmt.value, catch_depth)
            for case in stmt.cases:
                self._scan_nothrow_expr(callable_, case.value, catch_depth)
                for s in case.body:
                    self._scan_nothrow_stmt(callable_, s, catch_depth)
        elif isinstance(stmt, ast.DeleteStmt):
            self._scan_nothrow_expr(callable_, stmt.expr, catch_depth)

    def _scan_nothrow_expr(self, callable_: RealtimeCallable, expr, catch_depth: int) -> None:
        if expr is None or callable_.settled or isinstance(expr, ast.LambdaExpr):
            return
        if isinstance(expr, ast.CallExpr):
            if isinstance(expr.callee, ast.FieldAccessExpr):
                self._scan_nothrow_expr(callable_, expr.callee.obj, catch_depth)
            elif not isinstance(expr.callee, ast.Identifier):
                self._scan_nothrow_expr(callable_, expr.callee, catch_depth)
            for arg in expr.args:
                self._scan_nothrow_expr(callable_, arg, catch_depth)
            if catch_depth == 0:
                self._resolve_call_edges(callable_, expr, arena_allowed=False)
            return
        if isinstance(expr, ast.NewExpr):
            for arg in expr.args:
                self._scan_nothrow_expr(callable_, arg, catch_depth)
            if catch_depth == 0 and expr.type is not None and expr.type.base in self.index.class_table:
                ctor = self.index.class_table[expr.type.base].methods.get(expr.type.base)
                if ctor is not None and id(ctor) in self._declaration_keys:
                    self._add_edge(callable_, self._declaration_keys[id(ctor)], expr)
            return
        if isinstance(expr, ast.AssignExpr):
            if isinstance(expr.target, ast.FieldAccessExpr):
                self._scan_nothrow_expr(callable_, expr.target.obj, catch_depth)
                if catch_depth == 0:
                    self._resolve_property_edge(callable_, expr.target, "set")
            else:
                self._scan_nothrow_expr(callable_, expr.target, catch_depth)
            self._scan_nothrow_expr(callable_, expr.value, catch_depth)
            return
        if isinstance(expr, ast.FieldAccessExpr):
            self._scan_nothrow_expr(callable_, expr.obj, catch_depth)
            if catch_depth == 0:
                self._resolve_property_edge(callable_, expr, "get")
            return
        for child in self._expr_children(expr):
            self._scan_nothrow_expr(callable_, child, catch_depth)

    @staticmethod
    def _expr_children(expr) -> tuple:
        t = type(expr)
        if t in (
            ast.IntLiteral,
            ast.FloatLiteral,
            ast.StringLiteral,
            ast.CharLiteral,
            ast.BoolLiteral,
            ast.NullLiteral,
            ast.Identifier,
            ast.SelfExpr,
            ast.SuperExpr,
            ast.TypeExpr,
            ast.LambdaExpr,
        ):
            return ()
        if t is ast.BinaryExpr:
            return (expr.left, expr.right)
        if t is ast.UnaryExpr:
            return (expr.operand,)
        if t is ast.IndexExpr:
            return (expr.obj, expr.index)
        if t is ast.FieldAccessExpr:
            return (expr.obj,)
        if t is ast.CastExpr:
            return (expr.expr,)
        if t is ast.TernaryExpr:
            return (expr.condition, expr.true_expr, expr.false_expr)
        if t is ast.AssignExpr:
            return (expr.target, expr.value)
        if t is ast.CallExpr:
            return (expr.callee, *expr.args)
        if t is ast.NewExpr:
            return tuple(expr.args)
        if t in (ast.ListLiteral, ast.TupleLiteral, ast.BraceInitializer, ast.CommaExpr):
            return tuple(expr.elements)
        if t is ast.MapLiteral:
            out = []
            for entry in expr.entries:
                out.append(entry.key)
                out.append(entry.value)
            return tuple(out)
        if t is ast.FStringLiteral:
            return tuple(part.expression for part in expr.parts if isinstance(part, ast.FStringExpr))
        if t is ast.SpawnExpr:
            return (expr.fn,)
        if t is ast.CompoundLiteral:
            return (expr.initializer,)
        if t is ast.SizeofExpr:
            return (expr.operand.expr,) if isinstance(expr.operand, ast.SizeofExprOp) else ()
        return ()

    # ---- @noalloc and @alloc(arena) ----

    def _check_alloc(self, *, arena_allowed: bool) -> None:
        self._reset_events()
        roots = self._alloc_arena_roots if arena_allowed else self._noalloc_roots
        for callable_ in self.callables.values():
            if callable_.body is None:
                continue
            self._current_owner = self._owner_of(callable_)
            if arena_allowed and self._current_owner in self._ARENA_EXEMPT_TYPES:
                continue
            self._scan_alloc_stmt(callable_, callable_.body, arena_allowed=arena_allowed)
        prefix = "@alloc(arena)" if arena_allowed else "@noalloc"
        kind_word = "heap allocation" if arena_allowed else "allocation"
        for key, witness in self._fixed_point(roots).items():
            root = self.callables[key]
            effect = witness.effect
            msg = (
                f"{prefix} callable '{root.label}' reaches forbidden {kind_word} "
                f"'{effect.operation}' via {self._witness_path(root, witness)}"
            )
            with self.session.source(effect.source_file):
                self.session.error(msg, effect.line, effect.col)

    def _scan_alloc_stmt(self, callable_: RealtimeCallable, stmt, *, arena_allowed: bool) -> None:
        if stmt is None or callable_.settled:
            return
        if isinstance(stmt, ast.Block):
            for child in stmt.statements:
                self._scan_alloc_stmt(callable_, child, arena_allowed=arena_allowed)
        elif isinstance(stmt, ast.VarDeclStmt):
            self._scan_alloc_expr(callable_, stmt.initializer, arena_allowed=arena_allowed)
        elif isinstance(stmt, ast.ReturnStmt):
            self._scan_alloc_expr(callable_, stmt.value, arena_allowed=arena_allowed)
        elif isinstance(stmt, ast.ExprStmt):
            self._scan_alloc_expr(callable_, stmt.expr, arena_allowed=arena_allowed)
        elif isinstance(stmt, ast.IfStmt):
            self._scan_alloc_expr(callable_, stmt.condition, arena_allowed=arena_allowed)
            self._scan_alloc_stmt(callable_, stmt.then_block, arena_allowed=arena_allowed)
            if isinstance(stmt.else_block, ast.ElseBlock):
                self._scan_alloc_stmt(callable_, stmt.else_block.body, arena_allowed=arena_allowed)
            elif isinstance(stmt.else_block, ast.ElseIf):
                self._scan_alloc_stmt(callable_, stmt.else_block.if_stmt, arena_allowed=arena_allowed)
        elif isinstance(stmt, (ast.WhileStmt, ast.DoWhileStmt)):
            self._scan_alloc_expr(callable_, stmt.condition, arena_allowed=arena_allowed)
            self._scan_alloc_stmt(callable_, stmt.body, arena_allowed=arena_allowed)
        elif isinstance(stmt, (ast.ForInStmt, ast.ParallelForStmt)):
            self._scan_alloc_expr(callable_, stmt.iterable, arena_allowed=arena_allowed)
            self._scan_alloc_stmt(callable_, stmt.body, arena_allowed=arena_allowed)
        elif isinstance(stmt, ast.CForStmt):
            if isinstance(stmt.init, ast.ForInitVar):
                for d in stmt.init.declarations:
                    self._scan_alloc_stmt(callable_, d, arena_allowed=arena_allowed)
            elif isinstance(stmt.init, ast.ForInitExpr):
                self._scan_alloc_expr(callable_, stmt.init.expression, arena_allowed=arena_allowed)
            self._scan_alloc_expr(callable_, stmt.condition, arena_allowed=arena_allowed)
            self._scan_alloc_expr(callable_, stmt.update, arena_allowed=arena_allowed)
            self._scan_alloc_stmt(callable_, stmt.body, arena_allowed=arena_allowed)
        elif isinstance(stmt, ast.SwitchStmt):
            self._scan_alloc_expr(callable_, stmt.value, arena_allowed=arena_allowed)
            for case in stmt.cases:
                self._scan_alloc_expr(callable_, case.value, arena_allowed=arena_allowed)
                for s in case.body:
                    self._scan_alloc_stmt(callable_, s, arena_allowed=arena_allowed)
        elif isinstance(stmt, ast.TryCatchStmt):
            self._scan_alloc_stmt(callable_, stmt.try_block, arena_allowed=arena_allowed)
            self._scan_alloc_stmt(callable_, stmt.catch_block, arena_allowed=arena_allowed)
            self._scan_alloc_stmt(callable_, stmt.finally_block, arena_allowed=arena_allowed)
        elif isinstance(stmt, (ast.ThrowStmt, ast.DeleteStmt)):
            self._scan_alloc_expr(callable_, stmt.expr, arena_allowed=arena_allowed)

    def _scan_alloc_expr(self, callable_: RealtimeCallable, expr, *, arena_allowed: bool) -> None:
        if expr is None or callable_.settled or isinstance(expr, ast.LambdaExpr):
            return
        if isinstance(expr, ast.NewExpr):
            base = expr.type.base if expr.type is not None else "object"
            self._add_effect(callable_, "allocation", f"new {base}", expr)
            return
        if isinstance(expr, (ast.ListLiteral, ast.MapLiteral)):
            self._add_effect(callable_, "allocation", "collection literal", expr)
            return
        if isinstance(expr, ast.FStringLiteral):
            self._add_effect(callable_, "allocation", "string interpolation", expr)
            return
        if isinstance(expr, ast.BinaryExpr) and expr.op == "+":
            lt = self.session.node_types.get(id(expr.left))
            rt = self.session.node_types.get(id(expr.right))
            if (lt is not None and lt.base == "string") or (rt is not None and rt.base == "string"):
                self._add_effect(callable_, "allocation", "string concatenation", expr)
                return
        if isinstance(expr, ast.CallExpr):
            if isinstance(expr.callee, ast.Identifier):
                name = expr.callee.name
                if name in self._HEAP_CALLS:
                    self._add_effect(callable_, "allocation", f"heap call '{name}()'", expr)
                    return
                if name in self.index.class_table:
                    self._add_effect(callable_, "allocation", f"object allocation '{name}()'", expr)
                    return
                for arg in expr.args:
                    self._scan_alloc_expr(callable_, arg, arena_allowed=arena_allowed)
                self._resolve_call_edges(callable_, expr, arena_allowed=arena_allowed)
                return
            if isinstance(expr.callee, ast.FieldAccessExpr):
                self._scan_alloc_expr(callable_, expr.callee.obj, arena_allowed=arena_allowed)
                for arg in expr.args:
                    self._scan_alloc_expr(callable_, arg, arena_allowed=arena_allowed)
                receiver = self.session.node_types.get(id(expr.callee.obj))
                if receiver is not None:
                    if arena_allowed and receiver.base in self._ARENA_EXEMPT_TYPES:
                        return
                    if receiver.base == "string" and expr.callee.field in self._STRING_ALLOC_METHODS:
                        self._add_effect(callable_, "allocation", f"string.{expr.callee.field}()", expr)
                        return
                    if (
                        receiver.base in self._COLLECTION_ALLOC_TYPES
                        and expr.callee.field in self._COLLECTION_ALLOC_METHODS
                    ):
                        self._add_effect(callable_, "allocation", f"{receiver.base}.{expr.callee.field}()", expr)
                        return
                self._resolve_call_edges(callable_, expr, arena_allowed=arena_allowed)
                return
            self._scan_alloc_expr(callable_, expr.callee, arena_allowed=arena_allowed)
            for arg in expr.args:
                self._scan_alloc_expr(callable_, arg, arena_allowed=arena_allowed)
            return
        if isinstance(expr, ast.AssignExpr):
            if isinstance(expr.target, ast.FieldAccessExpr):
                self._scan_alloc_expr(callable_, expr.target.obj, arena_allowed=arena_allowed)
                self._resolve_property_edge(callable_, expr.target, "set")
            else:
                self._scan_alloc_expr(callable_, expr.target, arena_allowed=arena_allowed)
            self._scan_alloc_expr(callable_, expr.value, arena_allowed=arena_allowed)
            return
        if isinstance(expr, ast.FieldAccessExpr):
            self._scan_alloc_expr(callable_, expr.obj, arena_allowed=arena_allowed)
            self._resolve_property_edge(callable_, expr, "get")
            return
        for child in self._expr_children(expr):
            self._scan_alloc_expr(callable_, child, arena_allowed=arena_allowed)

    # ---- @must_close ----

    def _check_must_close(self) -> None:
        self._compute_consuming_params()
        self._compute_borrowing_returns()
        for callable_ in self.callables.values():
            if callable_.body is None:
                continue
            self._current_owner = self._owner_of(callable_)
            open_vars: dict[str, tuple[str, int, int]] = {}
            reported: set[tuple[str, int]] = set()
            terminated = self._mc_block(callable_, callable_.body, open_vars, [], reported, frozenset())
            if not terminated:
                self._mc_report_leaks(
                    callable_,
                    open_vars,
                    [],
                    getattr(callable_.body, "line", 0),
                    getattr(callable_.body, "col", 0),
                    reported,
                )
        self._current_owner = ""

    def _compute_consuming_params(self) -> None:
        self._consuming_params.clear()
        for key, callable_ in self.callables.items():
            decl = callable_.declaration
            if callable_.body is None or not isinstance(decl, (ast.FunctionDecl, ast.MethodDecl)):
                continue
            param_idx: dict[str, int] = {}
            param_cls: dict[str, str] = {}
            for idx, param in enumerate(decl.params):
                if param.type is not None and param.type.base in self._must_close_classes:
                    param_idx[param.name] = idx
                    param_cls[param.name] = param.type.base
            if not param_idx:
                continue
            consumed: set[int] = set()
            self._mc_find_consumed_params(callable_.body, param_idx, param_cls, consumed)
            for idx in consumed:
                self._consuming_params.add((key, idx))

    def _mc_find_consumed_params(
        self,
        node,
        param_idx: dict[str, int],
        param_cls: dict[str, str],
        consumed: set[int],
    ) -> None:
        if node is None or isinstance(node, ast.LambdaExpr):
            return
        if isinstance(node, ast.Block):
            for s in node.statements:
                self._mc_find_consumed_params(s, param_idx, param_cls, consumed)
            return
        if isinstance(node, ast.VarDeclStmt):
            self._mc_find_consumed_params(node.initializer, param_idx, param_cls, consumed)
            return
        if isinstance(node, ast.ExprStmt):
            self._mc_find_consumed_params(node.expr, param_idx, param_cls, consumed)
            return
        if isinstance(node, ast.ReturnStmt):
            self._mc_collect_returned_param_names(node.value, param_idx, consumed)
            self._mc_find_consumed_params(node.value, param_idx, param_cls, consumed)
            return
        if isinstance(node, ast.ThrowStmt):
            self._mc_find_consumed_params(node.expr, param_idx, param_cls, consumed)
            return
        if isinstance(node, ast.IfStmt):
            self._mc_find_consumed_params(node.condition, param_idx, param_cls, consumed)
            self._mc_find_consumed_params(node.then_block, param_idx, param_cls, consumed)
            if isinstance(node.else_block, ast.ElseBlock):
                self._mc_find_consumed_params(node.else_block.body, param_idx, param_cls, consumed)
            elif isinstance(node.else_block, ast.ElseIf):
                self._mc_find_consumed_params(node.else_block.if_stmt, param_idx, param_cls, consumed)
            return
        if isinstance(node, (ast.WhileStmt, ast.DoWhileStmt)):
            self._mc_find_consumed_params(node.condition, param_idx, param_cls, consumed)
            self._mc_find_consumed_params(node.body, param_idx, param_cls, consumed)
            return
        if isinstance(node, (ast.ForInStmt, ast.ParallelForStmt)):
            self._mc_find_consumed_params(node.iterable, param_idx, param_cls, consumed)
            self._mc_find_consumed_params(node.body, param_idx, param_cls, consumed)
            return
        if isinstance(node, ast.CForStmt):
            if isinstance(node.init, ast.ForInitVar):
                for d in node.init.declarations:
                    self._mc_find_consumed_params(d, param_idx, param_cls, consumed)
            elif isinstance(node.init, ast.ForInitExpr):
                self._mc_find_consumed_params(node.init.expression, param_idx, param_cls, consumed)
            self._mc_find_consumed_params(node.condition, param_idx, param_cls, consumed)
            self._mc_find_consumed_params(node.update, param_idx, param_cls, consumed)
            self._mc_find_consumed_params(node.body, param_idx, param_cls, consumed)
            return
        if isinstance(node, ast.TryCatchStmt):
            self._mc_find_consumed_params(node.try_block, param_idx, param_cls, consumed)
            self._mc_find_consumed_params(node.catch_block, param_idx, param_cls, consumed)
            self._mc_find_consumed_params(node.finally_block, param_idx, param_cls, consumed)
            return
        if isinstance(node, ast.SwitchStmt):
            self._mc_find_consumed_params(node.value, param_idx, param_cls, consumed)
            for cs in node.cases:
                self._mc_find_consumed_params(cs.value, param_idx, param_cls, consumed)
                for s in cs.body:
                    self._mc_find_consumed_params(s, param_idx, param_cls, consumed)
            return
        if isinstance(node, ast.CallExpr) and isinstance(node.callee, ast.FieldAccessExpr):
            if isinstance(node.callee.obj, ast.Identifier) and node.callee.obj.name in param_idx:
                pname = node.callee.obj.name
                if node.callee.field in self._must_close_classes[param_cls[pname]]:
                    consumed.add(param_idx[pname])
            if node.callee.field in self._STORAGE_METHODS:
                for arg in node.args:
                    if isinstance(arg, ast.Identifier) and arg.name in param_idx:
                        consumed.add(param_idx[arg.name])
        elif isinstance(node, ast.AssignExpr) and node.op == "=":
            if isinstance(node.target, (ast.FieldAccessExpr, ast.IndexExpr)):
                if isinstance(node.value, ast.Identifier) and node.value.name in param_idx:
                    consumed.add(param_idx[node.value.name])
        for child in self._expr_children(node):
            self._mc_find_consumed_params(child, param_idx, param_cls, consumed)

    def _mc_collect_returned_param_names(self, expr, param_idx: dict[str, int], consumed: set[int]) -> None:
        if expr is None:
            return
        if isinstance(expr, ast.Identifier):
            if expr.name in param_idx:
                consumed.add(param_idx[expr.name])
        elif isinstance(expr, (ast.CallExpr, ast.NewExpr)):
            for arg in expr.args:
                self._mc_collect_returned_param_names(arg, param_idx, consumed)
        elif isinstance(expr, ast.TernaryExpr):
            self._mc_collect_returned_param_names(expr.true_expr, param_idx, consumed)
            self._mc_collect_returned_param_names(expr.false_expr, param_idx, consumed)
        elif isinstance(expr, ast.BinaryExpr) and expr.op == "??":
            self._mc_collect_returned_param_names(expr.left, param_idx, consumed)
            self._mc_collect_returned_param_names(expr.right, param_idx, consumed)
        elif isinstance(expr, ast.CastExpr):
            self._mc_collect_returned_param_names(expr.expr, param_idx, consumed)
        elif isinstance(expr, (ast.ListLiteral, ast.TupleLiteral)):
            for el in expr.elements:
                self._mc_collect_returned_param_names(el, param_idx, consumed)
        elif isinstance(expr, ast.MapLiteral):
            for entry in expr.entries:
                self._mc_collect_returned_param_names(entry.value, param_idx, consumed)

    def _mc_resolve_callee_key(self, call: ast.CallExpr) -> str | None:
        callee = call.callee
        if isinstance(callee, ast.Identifier):
            name = callee.name
            if name in self.index.function_table:
                return self._declaration_keys.get(id(self.index.function_table[name]))
            if name in self.index.class_table:
                ctor = self.index.class_table[name].methods.get(name)
                if ctor is not None:
                    return self._declaration_keys.get(id(ctor))
            return None
        if isinstance(callee, ast.FieldAccessExpr):
            if isinstance(callee.obj, ast.SuperExpr):
                if self._current_owner:
                    info = self.index.class_table.get(self._current_owner)
                    if info is not None and info.parent:
                        pinfo = self.index.class_table.get(info.parent)
                        if pinfo is not None:
                            decl = pinfo.methods.get(callee.field)
                            if decl is not None:
                                return self._declaration_keys.get(id(decl))
                return None
            if isinstance(callee.obj, ast.Identifier) and callee.obj.name in self.index.class_table:
                decl = self.index.class_table[callee.obj.name].methods.get(callee.field)
                if decl is not None:
                    return self._declaration_keys.get(id(decl))
                return None
            receiver = self.session.node_types.get(id(callee.obj))
            if receiver is not None and receiver.base in self.index.class_table:
                decl = self.index.class_table[receiver.base].methods.get(callee.field)
                if decl is not None:
                    return self._declaration_keys.get(id(decl))
        return None

    def _mc_unwrap_cast(self, expr):
        while isinstance(expr, ast.CastExpr):
            expr = expr.expr
        return expr

    def _compute_borrowing_returns(self) -> None:
        self._borrowing_returns.clear()
        for class_name, info in self.index.class_table.items():
            field_types: dict[str, str] = {}
            for fname, fdecl in info.fields.items():
                if (
                    fdecl.type is not None
                    and fdecl.type.base in self._must_close_classes
                    and fdecl.type.base != class_name
                ):
                    field_types[fname] = fdecl.type.base
            if not field_types:
                continue
            owned_types: set[str] = set()
            for mdecl in info.methods.values():
                if mdecl.body is None:
                    continue
                aliases: dict[str, str] = {}
                self._mc_find_closed_fields(mdecl.body, field_types, aliases, owned_types)
            if not owned_types:
                continue
            for mdecl in info.methods.values():
                if mdecl.is_constructor or mdecl.access == "class":
                    continue
                if mdecl.return_type is not None and mdecl.return_type.base in owned_types:
                    mkey = self._declaration_keys.get(id(mdecl))
                    if mkey is not None:
                        self._borrowing_returns.add(mkey)

    def _mc_find_closed_fields(
        self,
        node,
        field_types: dict[str, str],
        aliases: dict[str, str],
        owned_types: set[str],
    ) -> None:
        if node is None or isinstance(node, ast.LambdaExpr):
            return
        if isinstance(node, ast.Block):
            for s in node.statements:
                self._mc_find_closed_fields(s, field_types, aliases, owned_types)
            return
        if isinstance(node, ast.VarDeclStmt):
            if (
                isinstance(node.initializer, ast.FieldAccessExpr)
                and isinstance(node.initializer.obj, ast.SelfExpr)
                and node.initializer.field in field_types
            ):
                aliases[node.name] = field_types[node.initializer.field]
            self._mc_find_closed_fields(node.initializer, field_types, aliases, owned_types)
            return
        if isinstance(node, ast.ExprStmt):
            self._mc_find_closed_fields(node.expr, field_types, aliases, owned_types)
            return
        if isinstance(node, ast.ReturnStmt):
            self._mc_find_closed_fields(node.value, field_types, aliases, owned_types)
            return
        if isinstance(node, ast.IfStmt):
            self._mc_find_closed_fields(node.condition, field_types, aliases, owned_types)
            self._mc_find_closed_fields(node.then_block, field_types, aliases, owned_types)
            if isinstance(node.else_block, ast.ElseBlock):
                self._mc_find_closed_fields(node.else_block.body, field_types, aliases, owned_types)
            elif isinstance(node.else_block, ast.ElseIf):
                self._mc_find_closed_fields(node.else_block.if_stmt, field_types, aliases, owned_types)
            return
        if isinstance(node, (ast.WhileStmt, ast.DoWhileStmt)):
            self._mc_find_closed_fields(node.condition, field_types, aliases, owned_types)
            self._mc_find_closed_fields(node.body, field_types, aliases, owned_types)
            return
        if isinstance(node, (ast.ForInStmt, ast.ParallelForStmt)):
            self._mc_find_closed_fields(node.iterable, field_types, aliases, owned_types)
            self._mc_find_closed_fields(node.body, field_types, aliases, owned_types)
            return
        if isinstance(node, ast.CForStmt):
            self._mc_find_closed_fields(node.body, field_types, aliases, owned_types)
            return
        if isinstance(node, ast.TryCatchStmt):
            self._mc_find_closed_fields(node.try_block, field_types, aliases, owned_types)
            self._mc_find_closed_fields(node.catch_block, field_types, aliases, owned_types)
            self._mc_find_closed_fields(node.finally_block, field_types, aliases, owned_types)
            return
        if isinstance(node, ast.CallExpr) and isinstance(node.callee, ast.FieldAccessExpr):
            recv = node.callee.obj
            if (
                isinstance(recv, ast.FieldAccessExpr)
                and isinstance(recv.obj, ast.SelfExpr)
                and recv.field in field_types
            ):
                cls_name = field_types[recv.field]
                if node.callee.field in self._must_close_classes[cls_name]:
                    owned_types.add(cls_name)
            elif isinstance(recv, ast.Identifier) and recv.name in aliases:
                cls_name = aliases[recv.name]
                if node.callee.field in self._must_close_classes[cls_name]:
                    owned_types.add(cls_name)
        for child in self._expr_children(node):
            self._mc_find_closed_fields(child, field_types, aliases, owned_types)

    def _mc_is_borrowed_expr(self, expr) -> bool:
        inner = self._mc_unwrap_cast(expr)
        if isinstance(inner, (ast.NullLiteral, ast.FieldAccessExpr, ast.IndexExpr, ast.Identifier)):
            return True
        if isinstance(inner, ast.CallExpr):
            callee_key = self._mc_resolve_callee_key(inner)
            if callee_key is not None and callee_key in self._borrowing_returns:
                return True
        return False

    def _mc_transfer_return_expr(self, expr, open_vars: dict[str, tuple[str, int, int]]) -> None:
        if expr is None:
            return
        if isinstance(expr, ast.Identifier):
            open_vars.pop(expr.name, None)
        elif isinstance(expr, (ast.CallExpr, ast.NewExpr)):
            for arg in expr.args:
                self._mc_transfer_return_expr(arg, open_vars)
        elif isinstance(expr, ast.TernaryExpr):
            self._mc_transfer_return_expr(expr.true_expr, open_vars)
            self._mc_transfer_return_expr(expr.false_expr, open_vars)
        elif isinstance(expr, ast.BinaryExpr) and expr.op == "??":
            self._mc_transfer_return_expr(expr.left, open_vars)
            self._mc_transfer_return_expr(expr.right, open_vars)
        elif isinstance(expr, ast.CastExpr):
            self._mc_transfer_return_expr(expr.expr, open_vars)
        elif isinstance(expr, (ast.ListLiteral, ast.TupleLiteral)):
            for el in expr.elements:
                self._mc_transfer_return_expr(el, open_vars)
        elif isinstance(expr, ast.MapLiteral):
            for entry in expr.entries:
                self._mc_transfer_return_expr(entry.value, open_vars)

    def _mc_null_narrow(
        self,
        condition,
        then_open: dict[str, tuple[str, int, int]],
        else_open: dict[str, tuple[str, int, int]],
    ) -> None:
        if not isinstance(condition, ast.BinaryExpr) or condition.op not in ("==", "!="):
            return
        var_name: str | None = None
        if isinstance(condition.left, ast.Identifier) and isinstance(condition.right, ast.NullLiteral):
            var_name = condition.left.name
        elif isinstance(condition.right, ast.Identifier) and isinstance(condition.left, ast.NullLiteral):
            var_name = condition.right.name
        if var_name is None:
            return
        if condition.op == "==":
            then_open.pop(var_name, None)
        else:
            else_open.pop(var_name, None)

    def _mc_class_for_decl(self, stmt: ast.VarDeclStmt) -> str | None:
        if stmt.type is not None and stmt.type.base in self._must_close_classes:
            return stmt.type.base
        if stmt.initializer is not None:
            t = self.session.node_types.get(id(stmt.initializer))
            if t is not None and t.base in self._must_close_classes:
                return t.base
        return None

    def _mc_covered_by_finally(self, name: str, finally_stack: list[set[str]]) -> bool:
        return any(name in closed for closed in finally_stack)

    def _mc_report_leaks(
        self,
        callable_: RealtimeCallable,
        open_vars: dict[str, tuple[str, int, int]],
        finally_stack: list[set[str]],
        exit_line: int,
        exit_col: int,
        reported: set[tuple[str, int]],
        skip_names: frozenset[str] = frozenset(),
    ) -> None:
        for name, (cls_name, decl_line, decl_col) in list(open_vars.items()):
            if name in skip_names or self._mc_covered_by_finally(name, finally_stack):
                continue
            line = exit_line if exit_line > 0 else decl_line
            col = exit_col if exit_line > 0 else decl_col
            if (name, line) in reported:
                continue
            reported.add((name, line))
            with self.session.source(callable_.source_file):
                self.session.error(
                    f"@must_close resource '{name}' of type '{cls_name}' may leak on exit",
                    line,
                    col,
                )

    def _mc_collect_closes(self, node, out: set[str]) -> None:
        if node is None:
            return
        if isinstance(node, ast.Block):
            for s in node.statements:
                self._mc_collect_closes(s, out)
        elif isinstance(node, ast.ExprStmt):
            self._mc_collect_closes(node.expr, out)
        elif isinstance(node, ast.IfStmt):
            self._mc_collect_closes(node.then_block, out)
            if isinstance(node.else_block, ast.ElseBlock):
                self._mc_collect_closes(node.else_block.body, out)
            elif isinstance(node.else_block, ast.ElseIf):
                self._mc_collect_closes(node.else_block.if_stmt, out)
        elif isinstance(node, ast.CallExpr):
            if isinstance(node.callee, ast.FieldAccessExpr) and isinstance(node.callee.obj, ast.Identifier):
                recv_type = self.session.node_types.get(id(node.callee.obj))
                if recv_type is not None and recv_type.base in self._must_close_classes:
                    if node.callee.field in self._must_close_classes[recv_type.base]:
                        out.add(node.callee.obj.name)
            callee_key = self._mc_resolve_callee_key(node)
            if callee_key is not None:
                for idx, arg in enumerate(node.args):
                    if isinstance(arg, ast.Identifier) and (callee_key, idx) in self._consuming_params:
                        out.add(arg.name)

    def _mc_scan_expr(
        self,
        callable_: RealtimeCallable,
        expr,
        open_vars: dict[str, tuple[str, int, int]],
        finally_stack: list[set[str]],
        reported: set[tuple[str, int]],
    ) -> None:
        if expr is None or isinstance(expr, ast.LambdaExpr):
            return
        if isinstance(expr, ast.CallExpr):
            if isinstance(expr.callee, ast.FieldAccessExpr):
                self._mc_scan_expr(callable_, expr.callee.obj, open_vars, finally_stack, reported)
                for arg in expr.args:
                    self._mc_scan_expr(callable_, arg, open_vars, finally_stack, reported)
                if isinstance(expr.callee.obj, ast.Identifier) and expr.callee.obj.name in open_vars:
                    cls_name = open_vars[expr.callee.obj.name][0]
                    if expr.callee.field in self._must_close_classes[cls_name]:
                        open_vars.pop(expr.callee.obj.name, None)
                if expr.callee.field in self._STORAGE_METHODS:
                    for arg in expr.args:
                        if isinstance(arg, ast.Identifier) and arg.name in open_vars:
                            open_vars.pop(arg.name, None)
            else:
                self._mc_scan_expr(callable_, expr.callee, open_vars, finally_stack, reported)
                for arg in expr.args:
                    self._mc_scan_expr(callable_, arg, open_vars, finally_stack, reported)
            callee_key = self._mc_resolve_callee_key(expr)
            if callee_key is not None:
                for idx, arg in enumerate(expr.args):
                    if (
                        isinstance(arg, ast.Identifier)
                        and arg.name in open_vars
                        and (callee_key, idx) in self._consuming_params
                    ):
                        open_vars.pop(arg.name, None)
            return
        if isinstance(expr, ast.NewExpr):
            for arg in expr.args:
                self._mc_scan_expr(callable_, arg, open_vars, finally_stack, reported)
            if expr.type is not None and expr.type.base in self.index.class_table:
                ctor = self.index.class_table[expr.type.base].methods.get(expr.type.base)
                ctor_key = self._declaration_keys.get(id(ctor)) if ctor is not None else None
                if ctor_key is not None:
                    for idx, arg in enumerate(expr.args):
                        if (
                            isinstance(arg, ast.Identifier)
                            and arg.name in open_vars
                            and (ctor_key, idx) in self._consuming_params
                        ):
                            open_vars.pop(arg.name, None)
            return
        if isinstance(expr, ast.AssignExpr) and expr.op == "=":
            self._mc_scan_expr(callable_, expr.value, open_vars, finally_stack, reported)
            if isinstance(expr.target, (ast.FieldAccessExpr, ast.IndexExpr)):
                self._mc_scan_expr(callable_, expr.target, open_vars, finally_stack, reported)
                if isinstance(expr.value, ast.Identifier) and expr.value.name in open_vars:
                    open_vars.pop(expr.value.name, None)
                return
            if isinstance(expr.target, ast.Identifier):
                tname = expr.target.name
                val_type = self.session.node_types.get(id(expr.value))
                inner_val = self._mc_unwrap_cast(expr.value)
                if tname in open_vars:
                    if not (isinstance(inner_val, ast.Identifier) and inner_val.name == tname):
                        self._mc_report_leaks(
                            callable_,
                            {tname: open_vars[tname]},
                            finally_stack,
                            expr.line,
                            expr.col,
                            reported,
                        )
                        open_vars.pop(tname, None)
                if isinstance(inner_val, ast.Identifier) and inner_val.name in open_vars:
                    open_vars[tname] = open_vars.pop(inner_val.name)
                elif (
                    not self._mc_is_borrowed_expr(expr.value)
                    and val_type is not None
                    and val_type.base in self._must_close_classes
                ):
                    open_vars[tname] = (val_type.base, expr.line, expr.col)
                return
        for child in self._expr_children(expr):
            self._mc_scan_expr(callable_, child, open_vars, finally_stack, reported)

    def _mc_block(
        self,
        callable_: RealtimeCallable,
        block: ast.Block | None,
        open_vars: dict[str, tuple[str, int, int]],
        finally_stack: list[set[str]],
        reported: set[tuple[str, int]],
        catch_visible: frozenset[str],
    ) -> bool:
        if block is None:
            return False
        local_declared: list[str] = []
        terminated = False
        for stmt in block.statements:
            if terminated:
                break
            if isinstance(stmt, ast.VarDeclStmt):
                self._mc_scan_expr(callable_, stmt.initializer, open_vars, finally_stack, reported)
                cls_name = self._mc_class_for_decl(stmt)
                if cls_name is not None:
                    local_declared.append(stmt.name)
                    inner_init = self._mc_unwrap_cast(stmt.initializer) if stmt.initializer is not None else None
                    if isinstance(inner_init, ast.Identifier) and inner_init.name in open_vars:
                        open_vars[stmt.name] = open_vars.pop(inner_init.name)
                    elif stmt.initializer is not None and not self._mc_is_borrowed_expr(stmt.initializer):
                        open_vars[stmt.name] = (cls_name, stmt.line, stmt.col)
            elif isinstance(stmt, ast.ExprStmt):
                self._mc_scan_expr(callable_, stmt.expr, open_vars, finally_stack, reported)
            elif isinstance(stmt, ast.ReturnStmt):
                self._mc_scan_expr(callable_, stmt.value, open_vars, finally_stack, reported)
                self._mc_transfer_return_expr(stmt.value, open_vars)
                self._mc_report_leaks(callable_, open_vars, finally_stack, stmt.line, stmt.col, reported)
                terminated = True
            elif isinstance(stmt, ast.ThrowStmt):
                self._mc_scan_expr(callable_, stmt.expr, open_vars, finally_stack, reported)
                self._mc_report_leaks(
                    callable_, open_vars, finally_stack, stmt.line, stmt.col, reported, skip_names=catch_visible
                )
                terminated = True
            elif isinstance(stmt, (ast.BreakStmt, ast.ContinueStmt)):
                terminated = True
            elif isinstance(stmt, ast.Block):
                terminated = self._mc_block(callable_, stmt, open_vars, finally_stack, reported, catch_visible)
            elif isinstance(stmt, ast.IfStmt):
                self._mc_scan_expr(callable_, stmt.condition, open_vars, finally_stack, reported)
                then_open = dict(open_vars)
                else_open = dict(open_vars)
                self._mc_null_narrow(stmt.condition, then_open, else_open)
                then_term = self._mc_stmt(callable_, stmt.then_block, then_open, finally_stack, reported, catch_visible)
                else_node = (
                    stmt.else_block.body
                    if isinstance(stmt.else_block, ast.ElseBlock)
                    else (stmt.else_block.if_stmt if isinstance(stmt.else_block, ast.ElseIf) else None)
                )
                else_term = (
                    self._mc_stmt(callable_, else_node, else_open, finally_stack, reported, catch_visible)
                    if else_node is not None
                    else False
                )
                if then_term and else_term:
                    terminated = True
                elif then_term:
                    open_vars.clear()
                    open_vars.update(else_open)
                elif else_term:
                    open_vars.clear()
                    open_vars.update(then_open)
                else:
                    merged = dict(then_open)
                    merged.update(else_open)
                    open_vars.clear()
                    open_vars.update(merged)
            elif isinstance(stmt, ast.TryCatchStmt):
                fin_closed: set[str] = set()
                self._mc_collect_closes(stmt.finally_block, fin_closed)
                finally_stack.append(fin_closed)
                try_open = dict(open_vars)
                try_catch_visible = (
                    catch_visible | frozenset(open_vars.keys()) if stmt.catch_block is not None else catch_visible
                )
                try_term = self._mc_block(
                    callable_, stmt.try_block, try_open, finally_stack, reported, try_catch_visible
                )
                finally_stack.pop()
                if stmt.catch_block is not None:
                    catch_open = dict(open_vars)
                    finally_stack.append(fin_closed)
                    catch_term = self._mc_block(
                        callable_, stmt.catch_block, catch_open, finally_stack, reported, catch_visible
                    )
                    finally_stack.pop()
                    if not try_term and not catch_term:
                        open_vars.clear()
                        open_vars.update(try_open)
                        open_vars.update(catch_open)
                    elif not try_term:
                        open_vars.clear()
                        open_vars.update(try_open)
                    elif not catch_term:
                        open_vars.clear()
                        open_vars.update(catch_open)
                    else:
                        terminated = True
                elif not try_term:
                    open_vars.clear()
                    open_vars.update(try_open)
                else:
                    terminated = True
                if stmt.finally_block is not None:
                    self._mc_block(callable_, stmt.finally_block, open_vars, finally_stack, reported, catch_visible)
                    for closed_name in fin_closed:
                        open_vars.pop(closed_name, None)
            elif isinstance(stmt, (ast.WhileStmt, ast.DoWhileStmt, ast.ForInStmt, ast.CForStmt)):
                loop_open = dict(open_vars)
                if stmt.body is not None:
                    self._mc_stmt(callable_, stmt.body, loop_open, finally_stack, reported, catch_visible)
        if not terminated and local_declared:
            for name in local_declared:
                if name in open_vars:
                    self._mc_report_leaks(
                        callable_,
                        {name: open_vars.pop(name)},
                        finally_stack,
                        getattr(block, "line", 0),
                        getattr(block, "col", 0),
                        reported,
                    )
        return terminated

    def _mc_stmt(
        self,
        callable_: RealtimeCallable,
        stmt,
        open_vars: dict[str, tuple[str, int, int]],
        finally_stack: list[set[str]],
        reported: set[tuple[str, int]],
        catch_visible: frozenset[str],
    ) -> bool:
        if stmt is None:
            return False
        if isinstance(stmt, ast.Block):
            return self._mc_block(callable_, stmt, open_vars, finally_stack, reported, catch_visible)
        return self._mc_block(
            callable_,
            ast.Block(statements=[stmt], line=getattr(stmt, "line", 0), col=getattr(stmt, "col", 0)),
            open_vars,
            finally_stack,
            reported,
            catch_visible,
        )


__all__ = ["RealtimeAnalyzer", "RealtimeEffect", "RealtimeWitness", "UiEffectAnalyzer", "VerifiabilityAnalyzer"]
