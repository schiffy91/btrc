"""Transitive, fail-closed realtime-effect analysis."""

from __future__ import annotations

import dataclasses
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

    def analyze(self, program: ast.Program) -> frozenset[str]:
        """Return the callable keys proven free of every forbidden effect."""

        if not self._has_realtime_root(program):
            return frozenset()
        self._index_callables(program)
        for callable_ in self.callables.values():
            self._scan_callable(callable_)
        summaries = self._fixed_point()
        for callable_ in self.callables.values():
            if not getattr(callable_.declaration, "is_realtime", False):
                continue
            witness = summaries.get(callable_.key)
            if witness is not None:
                self._report(callable_, witness)
        return frozenset(key for key in self.callables if key not in summaries)

    @staticmethod
    def _has_realtime_root(program: ast.Program) -> bool:
        for declaration in program.declarations:
            if isinstance(declaration, ast.FunctionDecl) and declaration.is_realtime:
                return True
            if isinstance(declaration, ast.ClassDecl) and any(
                isinstance(member, ast.MethodDecl) and member.is_realtime for member in declaration.members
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
        if property_accessor and key.endswith(":set"):
            local_names.add("value")
        if body is not None:
            for node in self._walk(body):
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
        if isinstance(declaration, ast.PropertyDecl) and self._managed_type(declaration.type):
            kind = "setter" if callable_.key.endswith(":set") else "getter"
            self._effect(callable_, "ARC", f"managed property {kind}", declaration)
        if isinstance(declaration, ast.MethodDecl) and declaration.is_constructor:
            self._effect(callable_, "allocation", "constructor entry", declaration)
        if getattr(declaration, "gpu", None) is not None:
            self._effect(callable_, "runtime", "GPU dispatch", declaration)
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
                self._operator_event(callable_, node.target, node.op[:-1], node)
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
            overloaded = self._operator_event(callable_, node.left, node.op, node)
            left_type = self.session.node_types.get(id(node.left))
            right_type = self.session.node_types.get(id(node.right))
            if not overloaded and node.op in {"/", "%"}:
                self._effect(callable_, "runtime", f"checked '{node.op}' operator", node)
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

    def _operator_event(self, callable_, operand, operator, site, *, unary=False) -> bool:
        receiver = self.session.node_types.get(id(operand))
        if receiver is None:
            return False
        names = (
            {"-": "__neg__"}
            if unary
            else {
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
            }
        )
        method_name = names.get(operator)
        info = self.index.class_table.get(receiver.base)
        declaration = info.methods.get(method_name) if info is not None and method_name else None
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

        protected = {declaration.name}
        if isinstance(bound, ast.Identifier):
            if (
                bound.name == declaration.name
                or bound.name not in callable_.local_names
                or not self._integral_scalar(self.session.node_types.get(id(bound)))
            ):
                return None
            protected.add(bound.name)
        elif not isinstance(bound, ast.IntLiteral):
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
        if isinstance(callee.obj, ast.Identifier) and callee.obj.name in self.index.class_table:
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
        if isinstance(access.obj, ast.Identifier) and access.obj.name in self.index.class_table:
            owner = access.obj.name
        else:
            receiver = self.session.node_types.get(id(access.obj))
            if receiver is not None and receiver.base in self.index.class_table:
                owner = receiver.base
        if owner is None:
            return
        info = self.index.class_table[owner]
        if access.field not in info.properties:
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

    def analyze(self, program: ast.Program, *, report_escapes: bool = False) -> None:
        if report_escapes:
            self._report_ui_escapes(program)
        self._collect_interface_ui_methods()
        if not self._has_ui_root(program):
            return
        self._index_callables(program)
        self._index_dispatch_tables(program)
        for callable_ in self.callables.values():
            self._scan_callable(callable_)
        summaries = self._fixed_point()
        for key, callable_ in self.callables.items():
            if key not in self._ui_roots:
                continue
            witness = summaries.get(key)
            if witness is not None:
                self._report(callable_, witness)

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
            if not isinstance(declaration, ast.ClassDecl) or declaration.is_abstract:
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
        if getattr(declaration, "ui_blocking", False):
            return
        declared_effect = getattr(declaration, "ui_effect", "")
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
            if isinstance(callee.obj, ast.Identifier) and callee.obj.name in self.index.class_table:
                owner = callee.obj.name
                info = self.index.class_table[owner]
                decl = info.methods.get(callee.field)
                if decl is not None:
                    self._source_call(callable_, decl, call)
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
                    self._source_call(callable_, decl, call)
                for target in self._override_implementors.get((receiver.base, callee.field), ()):
                    self._edge(callable_, target, call)

    def _source_call(self, callable_: RealtimeCallable, declaration, call) -> None:
        target = self._declaration_keys.get(id(declaration))
        if target is not None:
            self._edge(callable_, target, call)

    def _property_event(self, callable_: RealtimeCallable, access: ast.FieldAccessExpr, kind: str) -> None:
        owner = None
        if isinstance(access.obj, ast.Identifier) and access.obj.name in self.index.class_table:
            owner = access.obj.name
        else:
            receiver = self.session.node_types.get(id(access.obj))
            if receiver is not None and receiver.base in self.index.class_table:
                owner = receiver.base
        if owner is None:
            return
        info = self.index.class_table[owner]
        if access.field not in info.properties:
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

    def _fixed_point(self) -> dict[str, RealtimeWitness]:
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
        return summaries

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


__all__ = ["RealtimeAnalyzer", "RealtimeEffect", "RealtimeWitness", "UiEffectAnalyzer"]
