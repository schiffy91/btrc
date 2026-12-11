"""Expression traversal and expression-level validation."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from src.compiler.python.analyzer.aggregates import InitializerPlan
from src.compiler.python.analyzer.ownership import MutexDestroyReceiverPlan
from src.compiler.python.analyzer.program import STRING_CONSTANT_NODES, DeclarationIndex, Occurrence
from src.compiler.python.analyzer.types import (
    _RUNTIME_AGGREGATE_BASES,
    NONESCAPING_RICH_ENUM_REASON,
    NONESCAPING_STRUCT_REASON,
    THREAD_AGGREGATE_RESULT_MESSAGE,
    OperatorTypeError,
    TypeIdentity,
)
from src.compiler.python.frontend.native.models import NativeHeaderSource
from src.compiler.python.lexer.lexer import LiteralDecoder
from src.compiler.python.syntax.ast.generated import (
    AssignExpr,
    BinaryExpr,
    BoolLiteral,
    BraceInitializer,
    CallExpr,
    CastExpr,
    CharLiteral,
    CommaExpr,
    FieldAccessExpr,
    FloatLiteral,
    FStringExpr,
    FStringLiteral,
    GenericTypeRef,
    Identifier,
    IndexDesignator,
    IndexExpr,
    IntLiteral,
    LambdaExpr,
    LambdaExprBody,
    ListLiteral,
    MapLiteral,
    NewExpr,
    NullLiteral,
    ReturnStmt,
    SelfExpr,
    SizeofExpr,
    SizeofExprOp,
    SizeofType,
    SpawnExpr,
    StringConcat,
    StringLiteral,
    SuperExpr,
    TernaryExpr,
    TupleLiteral,
    TypeExpr,
    UnaryExpr,
    VarDeclStmt,
)

from .value_generics import ValueGenericEvaluator

_MANAGED_COLLECTION_BASES = frozenset({"Array", "List", "Map", "Set", "Vector"})

if TYPE_CHECKING:
    from src.compiler.python.analyzer.aggregates import AggregateAnalyzer
    from src.compiler.python.analyzer.calls import CallAnalyzer
    from src.compiler.python.analyzer.declarations import DeclarationRegistry
    from src.compiler.python.analyzer.generics import GenericAnalyzer
    from src.compiler.python.analyzer.gpu import GpuAnalyzer
    from src.compiler.python.analyzer.ownership import OwnershipAnalyzer
    from src.compiler.python.analyzer.program import AnalysisSession
    from src.compiler.python.analyzer.storage import StorageModel
    from src.compiler.python.analyzer.types import TypeSystem


@dataclass(frozen=True)
class ExpressionValuePlan:
    """One already-analyzed value boundary materialized by ExpressionAnalyzer."""

    expected: TypeExpr | None
    value: object
    subject: str
    line: int = 0
    col: int = 0
    explicit_type: bool = True
    callable_storage: bool = False
    callable_escape: bool = False
    managed_string: bool = False


class ExpressionAnalyzer:
    """Expression traversal and expression-level validation."""

    def __init__(
        self,
        session: AnalysisSession,
        declarations: DeclarationRegistry,
        index: DeclarationIndex,
        types: TypeSystem,
        aggregates: AggregateAnalyzer,
        storage: StorageModel,
        ownership: OwnershipAnalyzer,
        calls: CallAnalyzer,
        gpu: GpuAnalyzer,
        generics: GenericAnalyzer,
    ) -> None:
        self.session = session
        self.declarations = declarations
        self.index = index
        self.aggregates = aggregates
        self.calls = calls
        self.generics = generics
        self.gpu = gpu
        self.ownership = ownership
        self.storage = storage
        self.types = types
        self._refused_string_concats: set[int] = set()
        self._refused_macro_uses: set[int] = set()

    def _validate_fixed_array_assignment(self, target, expression) -> bool:
        """Reject array-object rebinding while preserving pointer-valued slots."""
        target = self.aggregates.array_target_value_type(expression.target, target)
        canonical = self.types.canonical_type(target)
        if canonical is None or not canonical.is_array:
            return False
        if self.aggregates.is_pointer_backed_array_target(expression.target, canonical):
            return False
        subject = "Fixed array" if canonical.array_size is not None else "Array object"
        self.session.error(
            f"{subject} '{self.types.format_type(canonical)}' is not assignable", expression.line, expression.col
        )
        return True

    @staticmethod
    def is_known_numeric_zero(expression) -> bool:
        return isinstance(expression, (IntLiteral, FloatLiteral, BoolLiteral)) and (not expression.value)

    def _validate_spawn_expr(self, expression):
        callable_type = self.types.canonical_type(self.aggregates.type_of(expression.fn))
        deferred_callable = not isinstance(expression.fn, LambdaExpr) and self.types.is_active_type_parameter(
            callable_type
        )
        if (
            not isinstance(expression.fn, LambdaExpr)
            and not deferred_callable
            and (not (callable_type and callable_type.base in {"__fn_ptr", "__realtime_fn_ptr"}))
        ):
            self.session.error("spawn expects a lambda or function pointer", expression.line, expression.col)
        elif (
            not isinstance(expression.fn, LambdaExpr)
            and not deferred_callable
            and self.ownership.callable_value_requires_environment(expression.fn)
        ):
            self.session.error(
                "A capturing lambda alias cannot be spawned; pass the lambda literal directly",
                expression.line,
                expression.col,
            )
        elif (
            not isinstance(expression.fn, LambdaExpr)
            and not deferred_callable
            and (not self._is_pthread_entry_type(callable_type))
        ):
            self.session.error(
                "Non-lambda spawn requires __fn_ptr<void*, void*>; use a lambda adapter for other signatures",
                expression.line,
                expression.col,
            )
        if isinstance(expression.fn, LambdaExpr):
            self._validate_spawn_captures(expression)
            result = self._infer_spawn_return_type(expression.fn)
            if (
                self.types.contains_nonescaping_rich_enum(result) is not None
                or self.types.contains_nonescaping_struct(result) is not None
            ):
                self.session.error(THREAD_AGGREGATE_RESULT_MESSAGE, expression.line, expression.col)

    def _validate_spawn_captures(self, expression) -> None:
        for capture in expression.fn.captures:
            capture_type = self.types.canonical_type(capture.type)
            if (capture_type and capture_type.is_array) or self.types.thread_result_contains_unsized_array(
                capture.type
            ):
                self.session.error(
                    f"spawn cannot capture array storage through '{capture.name}'; copy it into a scalar-only struct or managed collection",
                    expression.line,
                    expression.col,
                )
                continue
            if not self.types.is_direct_managed_thread_result(
                capture.type
            ) and self.types.thread_result_aggregate_contains_managed_reference(capture.type):
                self.session.error(
                    f"spawn cannot capture shallow aggregate '{capture.name}' containing string or class references; capture managed values directly",
                    expression.line,
                    expression.col,
                )

    @classmethod
    def _is_pthread_entry_type(cls, callable_type):
        arguments = callable_type.generic_args if callable_type else []
        return bool(
            callable_type
            and callable_type.base in {"__fn_ptr", "__realtime_fn_ptr"}
            and (len(arguments) == 2)
            and cls._is_void_pointer(arguments[0])
            and cls._is_void_pointer(arguments[1])
        )

    @staticmethod
    def _is_void_pointer(type_expr):
        return bool(
            type_expr
            and type_expr.base == "void"
            and (type_expr.pointer_depth == 1)
            and (not type_expr.is_array)
            and (not type_expr.generic_args)
        )

    def analyze(self, expression) -> None:
        """Recursively analyze one expression whose body/flow facts are prepared."""
        self._analyze_expr(expression)

    def apply_initializer_plan(self, plan: InitializerPlan) -> bool:
        """Materialize an analyzed initializer plan at the expression boundary."""
        return self.calls.apply_initializer_plan(plan)

    def contextualize_value(self, plan: ExpressionValuePlan) -> bool:
        return self.calls.contextualize_generic_constructor(plan.expected, plan.value)

    def validate_value(self, plan: ExpressionValuePlan) -> bool:
        if plan.managed_string:
            self.calls.validate_managed_string_source(plan.expected, plan.value, plan.subject, plan.line, plan.col)
        if plan.callable_storage:
            self.ownership.validate_callable_storage(plan.expected, plan.value, plan.explicit_type, plan.line, plan.col)
        if plan.callable_escape:
            return self.ownership.validate_callable_value(plan.expected, plan.value, plan.line, plan.col)
        return False

    def value_requires_environment(self, value) -> bool:
        return self.ownership.callable_value_requires_environment(value)

    def _validate_indexed_update(self, target, *, require_getter, value, line, col) -> None:
        if not isinstance(target, IndexExpr):
            return
        receiver_type = self.infer_type(target.obj)
        protocol = self.types.resolve_index_protocol(
            receiver_type, active_type_params=self.storage.active_type_parameters()
        )
        if protocol is None:
            return
        setter = protocol.setter
        getter = protocol.getter
        if setter is None:
            self.session.error(
                f"Type '{self.types.format_type(receiver_type)}' has no indexed setter; it has no void instance set(index, value) method",
                line,
                col,
            )
        if require_getter and getter is None:
            self.session.error(
                f"Type '{self.types.format_type(receiver_type)}' has no indexed getter; indexing requires an instance get(index) method",
                line,
                col,
            )
        if setter is None or (require_getter and getter is None):
            return
        self.generics.record_class_method_use(receiver_type, setter.name)
        if require_getter:
            self.generics.record_class_method_use(receiver_type, getter.name)
        self._validate_indexed_method_access(protocol, setter, line, col)
        if require_getter:
            self._validate_indexed_method_access(protocol, getter, line, col)
        substitutions = protocol.substitutions(receiver_type)
        actual_index = self.infer_type(target.index)
        methods = (getter, setter) if require_getter else (setter,)
        for method in methods:
            expected_index = self.types.substitute_type(method.params[0].type, substitutions)
            if actual_index is not None and (not self.types.types_compatible(expected_index, actual_index)):
                self.session.error(
                    f"Indexed {method.name} expects index type '{self.types.format_type(expected_index)}' but got '{self.types.format_type(actual_index)}'",
                    target.index.line,
                    target.index.col,
                )
        expected_value = self.types.substitute_type(setter.params[1].type, substitutions)
        if require_getter:
            actual_value = self.types.substitute_type(getter.return_type, substitutions)
        else:
            actual_value = self.infer_type(value)
            self.session.record_node_type(target, expected_value)
        if actual_value is not None and (not self.types.types_compatible(expected_value, actual_value)):
            self.session.error(
                f"Indexed setter expects value type '{self.types.format_type(expected_value)}' but got '{self.types.format_type(actual_value)}'",
                line,
                col,
            )

    def _validate_indexed_method_access(self, protocol, method, line, col) -> None:
        if method is None or method.access != "private":
            return
        owner = protocol.class_info.method_owners.get(method.name, protocol.class_info.name)
        if not self._can_access_private(owner):
            self.session.error(f"Cannot access private indexed method '{method.name}' of class '{owner}'", line, col)

    def is_lvalue(self, expression) -> bool:
        """Whether mutation can write back through this source expression."""
        if isinstance(expression, Identifier):
            return self._identifier_is_storage(expression)
        if isinstance(expression, IndexExpr):
            return self.storage.is_protocol_index_projection(expression) or self._is_addressable_storage(expression)
        if isinstance(expression, UnaryExpr):
            return expression.op == "*"
        if not isinstance(expression, FieldAccessExpr) or expression.optional:
            return False
        if self.storage.is_property_projection(expression):
            return True
        return self._is_addressable_storage(expression)

    def _is_addressable_storage(self, expression) -> bool:
        """Whether an expression denotes physical storage, not a getter copy."""
        if isinstance(expression, Identifier):
            return self._identifier_is_storage(expression)
        if isinstance(expression, UnaryExpr):
            return expression.op == "*"
        if isinstance(expression, IndexExpr):
            if self.storage.is_protocol_index_projection(expression):
                return False
            receiver_type = self.types.canonical_type(self.infer_type(expression.obj))
            if receiver_type is None:
                return True
            if receiver_type.is_array:
                return self._is_addressable_storage(expression.obj)
            if receiver_type.base == "string" or self.storage.is_raw_pointer_value(receiver_type):
                return True
            return self._is_addressable_storage(expression.obj)
        if not isinstance(expression, FieldAccessExpr) or expression.optional:
            return False
        if self.storage.is_property_projection(expression) or self._is_computed_field_projection(expression):
            return False
        if self.gpu.values.is_swizzle(self.infer_type(expression.obj), expression.field):
            return False
        static_class, _ = self._static_access_owner(expression.obj)
        if static_class is not None and expression.field in static_class.static_fields:
            return True
        receiver_type = self.types.canonical_type(self.infer_type(expression.obj))
        if self._is_reference_receiver(receiver_type):
            return True
        return self._is_addressable_storage(expression.obj)

    def is_lifetime_stable_storage(self, expression) -> bool:
        return self._is_addressable_storage(expression) and (not self.has_temporary_managed_owner(expression))

    def _validate_address_operand(self, expression) -> None:
        operand = expression.operand
        symbol = self.session.scope.lookup(operand.name) if isinstance(operand, Identifier) else None
        if symbol is not None and symbol.type is not None and symbol.type.is_register:
            self.session.error(
                f"Cannot take the address of register object '{operand.name}'", expression.line, expression.col
            )
            return
        if self.ownership.is_weak_expression(operand):
            self.session.error("cannot take address of weak reference", expression.line, expression.col)
            return
        flexible_member = self.aggregates.flexible_array_target(operand)
        if flexible_member is not None:
            self.session.error(
                f"Cannot take the address of flexible array member '{flexible_member}'; "
                "use the member itself or an element's address",
                expression.line,
                expression.col,
            )
            return
        if self._is_native_constant(operand):
            self.session.error(
                f"Native constant '{operand.name}' is a value and has no address", expression.line, expression.col
            )
            return
        operand_type = self.types.canonical_type(self.infer_type(operand))
        if (
            self._is_read_only_native_global(operand)
            and operand_type is not None
            and (
                self.types.is_pointer_value(operand_type)
                or operand_type.base == "__fn_ptr"
                or (
                    operand_type.base in self.index.class_table
                    and self.index.class_table[operand_type.base].native_language in ("objective-c", "c")
                )
            )
        ):
            self.session.error(
                "Addressing a read-only native pointer slot requires qualified-pointer lowering",
                expression.line,
                expression.col,
            )
            return
        if self.ownership.addresses_callable_storage(operand):
            self.session.error(
                "Managed-return callable storage cannot be addressed; an alias cannot preserve flow-sensitive return ownership ABI",
                expression.line,
                expression.col,
            )
            return
        name = getattr(operand, "name", None)
        valid = (
            self.is_lifetime_stable_storage(operand)
            or name in self.index.function_table
            or name in self.session.source_visible_runtime_names
        )
        if valid:
            return
        operand_type = self.infer_type(operand)
        spelling = self.types.format_type(operand_type) if operand_type is not None else "unknown"
        self.session.error(f"Unary operator '&' is not defined for '{spelling}'", expression.line, expression.col)

    def _validate_mutex_destroy_receiver(self, expression: CallExpr) -> None:
        callee = expression.callee
        if not isinstance(callee, FieldAccessExpr) or callee.field != "destroy":
            return
        receiver_type = self.types.canonical_type(self.infer_type(callee.obj))
        if receiver_type is None or receiver_type.base != "Mutex":
            return
        indirect = self.storage.is_virtual_projection(callee.obj)
        stable = self.is_lifetime_stable_storage(callee.obj)
        mutable = True
        if not indirect and stable:
            mutable = self.validate_mutable_target(callee.obj, expression.line, expression.col)
        self.ownership.validate_mutex_destroy_receiver(
            expression,
            MutexDestroyReceiverPlan(
                standalone=expression is self.session.standalone_expression_root,
                optional=callee.optional,
                indirect=indirect,
                stable_storage=stable,
                mutable=mutable,
            ),
        )

    def undeclared_collection_literal(self, expression) -> str | None:
        """The diagnostic for a literal that must become a collection the program never declares.

        A literal names no symbol, so it needs no import of its own; but an
        inferred binding or a for-in iterable materializes it as a Vector or a
        Map, whose class some module of the program must declare.
        """
        if isinstance(expression, ListLiteral):
            collection, kind = "Vector", "List"
        elif isinstance(expression, MapLiteral):
            collection, kind = "Map", "Map"
        else:
            return None
        if collection in self.index.class_table:
            return None
        return f"{kind} literal needs the {collection} class; add 'import Library.Core.Collections.{collection};'"

    def _record_inferred_literal(self, expression) -> None:
        """Record the first part that does not fit an inferred literal's type.

        A collection literal whose type is inferred takes it from its first
        non-empty element or entry, widening numeric parts across entries to
        prevent silent narrowing; an empty literal takes its type from the
        context and neither sets nor breaks it. A literal in a typed position
        takes that position's type instead and is checked against it. A call
        argument's position is known only after the argument is analyzed, so
        the mismatch waits for the end of its statement, as the self-hosted
        validator's does (StatementAnalyzer.report_inferred_literals)."""
        if isinstance(expression, ListLiteral):
            parts = [(f"List element {index}", element) for index, element in enumerate(expression.elements)]
            groups = (parts,)
        else:
            groups = (
                [(f"Map key {index}", entry.key) for index, entry in enumerate(expression.entries)],
                [(f"Map value {index}", entry.value) for index, entry in enumerate(expression.entries)],
            )
        expected = [self._infer_literal_part_type([value for _, value in group]) for group in groups]
        for index in range(len(groups[0])):
            for group, group_expected in zip(groups, expected, strict=True):
                if group_expected is None:
                    continue
                label, value = group[index]
                if self.types.is_empty_contextual_literal(value):
                    continue
                actual = self._infer_type(value)
                if actual is not None and not self.types.types_compatible(group_expected, actual):
                    message = (
                        f"{label} has type '{self.types.format_type(actual)}' "
                        f"but expected '{self.types.format_type(group_expected)}'"
                    )
                    self.session.inferred_literal_mismatches.append(
                        (expression, message, getattr(value, "line", 0), getattr(value, "col", 0))
                    )
                    return
                raw_error = self.calls.managed_string_source_error(group_expected, value, label)
                if raw_error is not None:
                    self.session.inferred_literal_mismatches.append(
                        (expression, raw_error, getattr(value, "line", 0), getattr(value, "col", 0))
                    )
                    return
        undeclared = self.undeclared_collection_literal(expression)
        if undeclared is not None:
            self.session.inferred_literal_mismatches.append(
                (expression, undeclared, getattr(expression, "line", 0), getattr(expression, "col", 0))
            )

    def _is_non_bool_numeric_scalar(self, type_expr: TypeExpr | None) -> bool:
        canonical = self.types.canonical_type(type_expr)
        return bool(
            canonical is not None
            and canonical.base != "bool"
            and self.types.is_numeric_type(canonical, frozenset(self.index.enum_table))
        )

    def _infer_literal_part_type(self, values) -> TypeExpr | None:
        inferred = None
        start = 0
        for index, value in enumerate(values):
            if not self.types.is_empty_contextual_literal(value):
                inferred = self._infer_type(value)
                start = index + 1
                break
        if inferred is None or not self._is_non_bool_numeric_scalar(inferred):
            return inferred
        enum_names = frozenset(self.index.enum_table)
        for value in values[start:]:
            if self.types.is_empty_contextual_literal(value):
                continue
            actual = self._infer_type(value)
            if actual is None:
                continue
            if not self._is_non_bool_numeric_scalar(actual):
                break
            can_inferred = self.types.canonical_type(inferred)
            can_actual = self.types.canonical_type(actual)
            assert can_inferred is not None and can_actual is not None
            if can_inferred.base == can_actual.base:
                continue
            widened = self.types.numeric_result_type(can_inferred, can_actual, enum_names)
            if widened is None:
                break
            inferred = widened
        return inferred

    def has_temporary_managed_owner(self, expression) -> bool:
        result_type = self.types.canonical_type(self.infer_type(expression))
        managed_result = bool(
            result_type
            and (
                result_type.base in self.index.class_table
                or result_type.base in _MANAGED_COLLECTION_BASES
                or result_type.base == "Mutex"
                or self.types.is_scalar_string_value(result_type)
            )
        )
        if isinstance(expression, (CallExpr, NewExpr)):
            return managed_result
        if isinstance(expression, (ListLiteral, MapLiteral)):
            return True
        if isinstance(expression, BraceInitializer):
            return managed_result
        if isinstance(expression, CastExpr):
            return self.has_temporary_managed_owner(expression.expr)
        if isinstance(expression, FStringLiteral):
            return any(isinstance(part, FStringExpr) for part in expression.parts)
        if isinstance(expression, AssignExpr):
            target = expression.target
            return bool(
                managed_result
                and (
                    (isinstance(target, (FieldAccessExpr, IndexExpr)) and self.has_temporary_managed_owner(target.obj))
                    or (
                        expression.op == "="
                        and self.storage.is_virtual_projection(target)
                        and self.has_temporary_managed_owner(expression.value)
                    )
                )
            )
        if isinstance(expression, BinaryExpr) and expression.op != "??" and managed_result:
            if expression.op == "+" and all(
                self.types.is_scalar_string_value(self.types.canonical_type(self.infer_type(operand)))
                for operand in (expression.left, expression.right)
            ):
                return True
            operand_type = self.infer_type(expression.left)
            right_type = self.infer_type(expression.right)
            return (
                self.types.operator_method(operand_type, expression.op, right_type=right_type) is not None
                or self.types.reverse_operator_method(operand_type, right_type, expression.op) is not None
            )
        if isinstance(expression, UnaryExpr) and managed_result:
            operand_type = self.infer_type(expression.operand)
            return self.types.operator_method(operand_type, expression.op, unary=True) is not None
        if isinstance(expression, IndexExpr):
            if managed_result and self.storage.is_protocol_index_projection(expression):
                return True
            return self.has_temporary_managed_owner(expression.obj)
        if isinstance(expression, FieldAccessExpr):
            return self.has_temporary_managed_owner(expression.obj)
        if isinstance(expression, TernaryExpr):
            return self.has_temporary_managed_owner(expression.true_expr) or self.has_temporary_managed_owner(
                expression.false_expr
            )
        if isinstance(expression, BinaryExpr) and expression.op == "??":
            return self.has_temporary_managed_owner(expression.left) or self.has_temporary_managed_owner(
                expression.right
            )
        return False

    def _target_has_const_receiver(self, expression) -> bool:
        if not isinstance(expression, (FieldAccessExpr, IndexExpr)):
            return False
        receiver_type = self.types.canonical_type(self.infer_type(expression.obj))
        if receiver_type is not None and receiver_type.is_const:
            return True
        if isinstance(expression, IndexExpr) and self.storage.is_raw_pointer_value(receiver_type):
            return False
        return self._target_has_const_receiver(expression.obj)

    def _is_computed_field_projection(self, expression: FieldAccessExpr) -> bool:
        receiver_type = self.types.canonical_type(self.infer_type(expression.obj))
        if receiver_type is None:
            return False
        if receiver_type.base == "string" and receiver_type.pointer_depth == 0 and not receiver_type.is_array:
            return True
        if expression.field == "length" and not receiver_type.is_array:
            if (
                receiver_type.base == "Span"
                and receiver_type.pointer_depth == 0
                and len(receiver_type.generic_args) == 1
            ):
                return True
            cls = self.index.class_table.get(receiver_type.base)
            if (
                cls is not None
                and cls.fields.get("len") is not None
                and receiver_type.pointer_depth <= 1
                and (
                    (
                        receiver_type.base in {"Array", "List", "Map", "Set", "Vector"}
                        and bool(receiver_type.generic_args)
                    )
                    or (receiver_type.base in {"Bytes", "StringBuilder"} and not receiver_type.generic_args)
                )
            ):
                return True
        return False

    def _is_reference_receiver(self, type_expr) -> bool:
        return bool(
            type_expr
            and (
                type_expr.pointer_depth > 0
                or type_expr.is_array
                or type_expr.base == "string"
                or (type_expr.base == "Mutex")
                or (type_expr.base in self.index.class_table)
            )
        )

    def _identifier_is_storage(self, expression: Identifier) -> bool:
        symbol = self.session.scope.lookup(expression.name)
        if symbol is not None:
            return symbol.kind != "function"
        if expression.name in self.index.function_table:
            return False
        if expression.name in self.index.class_table or expression.name in self.index.enum_table:
            return False
        if expression.name in self.index.rich_enum_table:
            return False
        return not bool(self.index.enum_member_owners.get(expression.name))

    def _reject_borrowed_managed_rebind(self, expression, target_type) -> bool:
        if (
            not isinstance(expression.target, Identifier)
            or target_type is None
            or (target_type.base not in {"string", "Mutex"} and target_type.base not in self.index.class_table)
        ):
            return False
        symbol = self.session.scope.lookup(expression.target.name)
        if (
            symbol is None
            or symbol.kind not in {"param", "loop", "parallel", "catch", "capture", "lambda_param"}
            or symbol.owned_storage
        ):
            return False
        borrowed_self_projection = self._is_borrowed_self_projection(expression.value, expression.target.name)
        needs_owner = expression.op != "=" or (
            not borrowed_self_projection and self._managed_rebind_may_need_owner(expression.value, target_type)
        )
        if not needs_owner:
            return False
        self.session.error(
            "Borrowed managed bindings cannot be rebound; declare an owned local before assigning or applying a compound update",
            expression.line,
            expression.col,
        )
        return True

    def _managed_rebind_may_need_owner(self, expression, target_type=None) -> bool:
        if self.types.requires_string_conversion(target_type, self.infer_type(expression)):
            return True
        if isinstance(expression, (NullLiteral, CharLiteral, *STRING_CONSTANT_NODES)):
            return False
        if isinstance(expression, Identifier):
            symbol = self.session.scope.lookup(expression.name)
            return bool(
                symbol is None
                or symbol.owned_storage
                or symbol.kind not in {"param", "loop", "parallel", "catch", "capture", "lambda_param"}
            )
        if isinstance(expression, CastExpr):
            return self._managed_rebind_may_need_owner(expression.expr, target_type)
        if isinstance(expression, TernaryExpr):
            return self._managed_rebind_may_need_owner(
                expression.true_expr, target_type
            ) or self._managed_rebind_may_need_owner(expression.false_expr, target_type)
        return True

    def _is_borrowed_self_projection(self, expression, target_name: str) -> bool:
        """Whether a physical projection remains rooted in the caller's owner."""
        if isinstance(expression, CastExpr):
            return self._is_borrowed_self_projection(expression.expr, target_name)
        if not isinstance(expression, FieldAccessExpr):
            return False
        receiver_type = self.types.canonical_type(self.infer_type(expression.obj))
        if self.storage.custom_property_getter(self.index.class_table, receiver_type, expression.field):
            return False
        root = expression.obj
        while isinstance(root, CastExpr):
            root = root.expr
        if isinstance(root, Identifier):
            return root.name == target_name
        return self._is_borrowed_self_projection(root, target_name)

    def _validate_literal_divisor(self, operator, operand):
        if operator not in {"/", "%", "/=", "%="}:
            return
        zero = (isinstance(operand, IntLiteral) and operand.value == 0) or (
            isinstance(operand, FloatLiteral) and operand.value == 0.0
        )
        if zero:
            self.session.error("Division by zero", operand.line, operand.col)

    def _reject_nonescaping_rich_enum_store(self, expression, canonical_target) -> bool:
        """Refuse a store that could make a borrowing rich enum outlive its payload owners."""
        rich_enum = self.types.nonescaping_rich_enum(canonical_target)
        if rich_enum is not None:
            self.session.error(
                f"Nonescaping rich enum '{rich_enum}' cannot be reassigned; "
                f"{NONESCAPING_RICH_ENUM_REASON}, so declare a new local",
                expression.line,
                expression.col,
            )
            return True
        # Inline struct, tuple and array projections stay in the enum's
        # storage. Crossing a pointer or managed object reaches other storage.
        node = expression.target
        while isinstance(node, (FieldAccessExpr, IndexExpr)):
            if isinstance(node, FieldAccessExpr) and node.field == "data":
                rich_enum = self.types.nonescaping_rich_enum(self.infer_type(node.obj))
                if rich_enum is not None:
                    self.session.error(
                        f"Payload of nonescaping rich enum '{rich_enum}' cannot be reassigned; "
                        f"{NONESCAPING_RICH_ENUM_REASON}, so declare a new local",
                        expression.line,
                        expression.col,
                    )
                    return True
            receiver = self.types.canonical_type(self.infer_type(node.obj))
            if (
                receiver is not None
                and not receiver.is_array
                and (receiver.pointer_depth > 0 or self.ownership.is_managed_result_type(receiver))
            ):
                break
            node = node.obj
        return False

    @classmethod
    def _access_path(cls, expression) -> str:
        if isinstance(expression, Identifier):
            return expression.name
        if isinstance(expression, SelfExpr):
            return "self"
        if isinstance(expression, FieldAccessExpr) and not expression.optional:
            base = cls._access_path(expression.obj)
            return f"{base}.{expression.field}" if base else ""
        return ""

    @staticmethod
    def _append_borrowed_path(path: str, collected: list[str]) -> None:
        if not path or path == "self":
            return
        parts = path.split(".")
        prefix = ""
        for part in parts:
            prefix = part if not prefix else f"{prefix}.{part}"
            if prefix != "self" and prefix not in collected:
                collected.append(prefix)

    def _collect_borrowed_owners(self, expression, *, is_span: bool, collected: list[str]) -> None:
        if expression is None:
            return
        if isinstance(expression, Identifier):
            for inherited in self.session.borrower_targets.get(expression.name, ()):
                if inherited not in collected:
                    collected.append(inherited)
            if is_span:
                if self.session.scope.lookup(expression.name) is not None:
                    self._append_borrowed_path(expression.name, collected)
                return
            expr_type = self.infer_type(expression)
            if self.types.type_borrows_managed_reference(expr_type):
                self._append_borrowed_path(expression.name, collected)
            return
        if isinstance(expression, FieldAccessExpr) and not expression.optional:
            path = self._access_path(expression)
            if path:
                root = path.partition(".")[0]
                for inherited in self.session.borrower_targets.get(root, ()):
                    if inherited not in collected:
                        collected.append(inherited)
                if is_span or self.types.type_borrows_managed_reference(self.infer_type(expression)):
                    self._append_borrowed_path(path, collected)
            return
        if isinstance(expression, CastExpr):
            self._collect_borrowed_owners(expression.expr, is_span=is_span, collected=collected)
            return
        if isinstance(expression, UnaryExpr) and expression.op in {"&", "*"}:
            self._collect_borrowed_owners(expression.operand, is_span=is_span, collected=collected)
            return
        if isinstance(expression, BinaryExpr):
            if expression.op == "??":
                self._collect_borrowed_owners(expression.left, is_span=is_span, collected=collected)
                self._collect_borrowed_owners(expression.right, is_span=is_span, collected=collected)
            elif is_span and expression.op in {"+", "-"}:
                self._collect_borrowed_owners(expression.left, is_span=True, collected=collected)
                self._collect_borrowed_owners(expression.right, is_span=True, collected=collected)
            return
        if isinstance(expression, TernaryExpr):
            self._collect_borrowed_owners(expression.true_expr, is_span=is_span, collected=collected)
            self._collect_borrowed_owners(expression.false_expr, is_span=is_span, collected=collected)
            return
        if isinstance(expression, CallExpr):
            if is_span and isinstance(expression.callee, Identifier) and expression.callee.name == "Span":
                if expression.args:
                    self._collect_borrowed_owners(expression.args[0], is_span=True, collected=collected)
            elif (
                isinstance(expression.callee, FieldAccessExpr)
                and isinstance(expression.callee.obj, Identifier)
                and expression.callee.obj.name in self.index.rich_enum_table
            ):
                for argument in expression.args:
                    self._collect_borrowed_owners(argument, is_span=False, collected=collected)
            return
        if isinstance(expression, (BraceInitializer, TupleLiteral, ListLiteral)):
            for element in expression.elements:
                self._collect_borrowed_owners(element, is_span=False, collected=collected)
            return
        if isinstance(expression, IndexExpr):
            if is_span or self.types.type_borrows_managed_reference(self.infer_type(expression)):
                self._collect_borrowed_owners(expression.obj, is_span=is_span, collected=collected)

    def clear_shadowed_borrow(self, name: str, *, is_param: bool = False) -> None:
        """Stop an outer scope's borrow record from matching a shadowing inner local."""
        prefix = f"{name}."
        for key in list(self.session.active_borrows):
            if key == name or key.startswith(prefix):
                del self.session.active_borrows[key]
        self.session.borrower_targets.pop(name, None)
        if is_param:
            self.session.binding_orders[name] = 1
        else:
            self.session.binding_orders[name] = self.session.next_binding_order
            self.session.next_binding_order += 1

    def record_local_borrow(self, name: str, type_expr, initializer) -> None:
        """Track active owners borrowed by a local Span, rich enum, or shallow struct."""
        canonical = self.types.canonical_type(type_expr)
        if canonical is None or initializer is None:
            return
        is_span = canonical.base == "Span" and canonical.pointer_depth == 0
        is_rich_enum = self.types.nonescaping_rich_enum(canonical) is not None
        is_struct = self.types.nonescaping_struct(canonical) is not None
        if not (is_span or is_rich_enum or is_struct):
            return
        collected: list[str] = []
        self._collect_borrowed_owners(initializer, is_span=is_span, collected=collected)
        recorded: list[str] = []
        for path in collected:
            if path == name:
                continue
            recorded.append(path)
            if path not in self.session.active_borrows:
                self.session.active_borrows[path] = name
        if recorded:
            self.session.borrower_targets[name] = recorded

    def reject_borrowed_owner_mutation(self, expression, operation: str, line: int, col: int) -> bool:
        """Refuse mutating or freeing an owner while a lexical borrow still references it."""
        path = self._access_path(expression)
        borrower = self.session.active_borrows.get(path) if path else None
        if borrower is None:
            return False
        self.session.error(
            f"Cannot {operation} borrowed owner '{path}' while '{borrower}' still borrows it",
            line,
            col,
        )
        return True

    def _reject_nonescaping_span_store(self, expression, canonical_target) -> bool:
        if (
            canonical_target is not None
            and canonical_target.base == "Span"
            and canonical_target.pointer_depth == 0
            and not canonical_target.is_array
        ):
            self.session.error(
                "Nonescaping Span<T> cannot be reassigned; declare a new local",
                expression.line,
                expression.col,
            )
            return True
        return False

    def _reject_nonescaping_struct_store(self, expression, canonical_target) -> bool:
        """Refuse a store that could make a shallow borrowing struct outlive its field owners."""
        in_shallow_struct = self.types.nonescaping_struct(canonical_target) is not None
        node = expression.target
        while isinstance(node, (FieldAccessExpr, IndexExpr)):
            receiver = self.types.canonical_type(self.infer_type(node.obj))
            if (
                receiver is not None
                and not receiver.is_array
                and (receiver.pointer_depth > 0 or self.ownership.is_managed_result_type(receiver))
            ):
                return False
            if self.types.nonescaping_struct(receiver) is not None:
                in_shallow_struct = True
            node = node.obj
        if not in_shallow_struct:
            return False
        root_name = node.name if isinstance(node, Identifier) else ""
        slot_order = self.session.binding_orders.get(root_name, 0)
        collected: list[str] = []
        self._collect_borrowed_owners(expression.value, is_span=False, collected=collected)
        for path in collected:
            owner_root = path.partition(".")[0]
            owner_order = self.session.binding_orders.get(owner_root, 0)
            if owner_order > slot_order:
                self.session.error(
                    f"Cannot store shorter-lived owner '{owner_root}' into nonescaping struct '{root_name}'; "
                    f"{NONESCAPING_STRUCT_REASON}",
                    expression.line,
                    expression.col,
                )
                return True
        if root_name and collected:
            recorded = list(self.session.borrower_targets.get(root_name, ()))
            for path in collected:
                if path == root_name:
                    continue
                if path not in recorded:
                    recorded.append(path)
                if path not in self.session.active_borrows:
                    self.session.active_borrows[path] = root_name
            if recorded:
                self.session.borrower_targets[root_name] = recorded
        return False

    def _validate_assignment(self, expression):
        if isinstance(expression.target, FieldAccessExpr) and expression.target.optional:
            self.session.error("Optional-chain expression is not assignable", expression.line, expression.col)
            return
        if not self.is_lvalue(expression.target):
            self.session.error("Assignment target is not assignable", expression.line, expression.col)
            return
        if not self.validate_mutable_target(expression.target, expression.line, expression.col):
            return
        if self.ownership.validate_environment_callable_reassignment(expression):
            return
        self._validate_property_update(
            expression.target,
            require_getter=expression.op != "=",
            allow_getter_storage=False,
            line=expression.line,
            col=expression.col,
        )
        self._validate_indexed_update(
            expression.target,
            require_getter=expression.op != "=",
            value=expression.value,
            line=expression.line,
            col=expression.col,
        )
        target = self.infer_type(expression.target)
        canonical_target = self.types.canonical_type(target)
        if canonical_target is not None and canonical_target.base == "Atomic" and canonical_target.pointer_depth == 0:
            self.session.error(
                "Atomic<T> owner cannot be assigned or copied; use Atomic.init/store on stable storage",
                expression.line,
                expression.col,
            )
            return
        flexible_struct = self.aggregates.flexible_array_struct(canonical_target)
        if flexible_struct is not None:
            # C11 6.7.2.1p25 copies only the members before the flexible array.
            self.session.error(
                f"Struct '{flexible_struct}' with a flexible array member cannot be assigned or copied",
                expression.line,
                expression.col,
            )
            return
        if self._reject_nonescaping_rich_enum_store(expression, canonical_target):
            return
        if self.reject_borrowed_owner_mutation(expression.target, "reassign", expression.line, expression.col):
            return
        if self._reject_nonescaping_span_store(expression, canonical_target):
            return
        if self._reject_borrowed_managed_rebind(expression, canonical_target):
            return
        virtual_target = self.storage.is_virtual_projection(expression.target)
        if (
            expression.op != "="
            and canonical_target is not None
            and (canonical_target.base in self.index.class_table or canonical_target.base in {"string", "Mutex"})
        ):
            supported_physical = isinstance(expression.target, Identifier) or (
                isinstance(expression.target, FieldAccessExpr)
                and not virtual_target
                and self.types.nonescaping_struct(self.infer_type(expression.target.obj)) is None
            )
            if not supported_physical:
                self.session.error(
                    "Managed compound updates require a direct local/global or physical field; use an explicit local value and simple store for virtual or indirect targets",
                    expression.line,
                    expression.col,
                )
                return
        if self._reject_nonescaping_struct_store(expression, canonical_target):
            return
        if self._validate_fixed_array_assignment(target, expression):
            return
        target = self.aggregates.array_target_value_type(expression.target, target)
        self.calls.contextualize_generic_constructor(target, expression.value)
        source = self.infer_type(expression.value)
        if target is None:
            return
        if self.ownership.validate_callable_value(target, expression.value, expression.line, expression.col):
            return
        if source is None:
            return
        if isinstance(expression.value, NullLiteral) and self.types.is_active_type_parameter(target):
            return
        if expression.op == "=":
            declared_target = (
                self.storage.declared_projection_type(expression.target)
                if isinstance(expression.target, FieldAccessExpr)
                else self.session.scope.lookup(expression.target.name).type
                if isinstance(expression.target, Identifier)
                and self.session.scope.lookup(expression.target.name) is not None
                else target
            )
            self.storage.validate_volatile_reference_conversion(
                declared_target, expression.value, "Assignment", expression.line, expression.col
            )
            self.calls.validate_managed_string_source(
                target, expression.value, "Assignment", expression.line, expression.col
            )
            if self.aggregates.validate_thread_handle_copy(target, expression.value, expression.line, expression.col):
                return
            canonical_target = self.types.canonical_type(target)
            if canonical_target and canonical_target.base == "Thread":
                self.session.error(
                    "Thread owner variables are single-assignment; declare a new owner for a fresh Thread result",
                    expression.line,
                    expression.col,
                )
                return
            if not self.types.types_compatible(target, source):
                self.session.error(
                    f"Cannot assign '{self.types.format_source_type(source)}' to '{self.types.format_source_type(target)}'"
                    f"{self.types.comma_tuple_hint(expression.value, target)}"
                    f"{self.types.function_object_pointer_hint(target, source)}",
                    expression.line,
                    expression.col,
                )
            return
        operator = expression.op[:-1]
        if self.gpu.values.involves_value(target, source):
            operation = self.gpu.values.binary(operator, target, source, expression.target, expression.value)
            if (
                operation is None
                or self.gpu.values.type_expr(operation.returns).base != self.types.canonical_type(target).base
            ):
                self.session.error(
                    f"Operator '{expression.op}' is not defined for '{self.types.format_type(target)}' and '{self.types.format_type(source)}'",
                    expression.line,
                    expression.col,
                )
            return
        target = self.gpu.values.read_type(target)
        source = self.gpu.values.read_type(source)
        if target.base == source.base and self.types.is_active_type_parameter(target):
            return
        overload = self.types.operator_method(target, operator, right_type=source)
        if overload is not None:
            self.validate_operator_argument(expression, operator, expression.value, source, overload)
            self.validate_compound_operator_result(expression, operator, target, overload)
            self.validate_operator_access(target, operator, expression, right_type=source)
            return
        canonical_source = self.types.canonical_type(source) or source
        if (
            operator == "+"
            and self.types.is_scalar_string_value(target)
            and (
                self.types.is_scalar_string_value(source)
                or (
                    canonical_source.base == "char"
                    and (canonical_source.pointer_depth > 0 or canonical_source.is_array)
                )
            )
        ):
            return
        if not self._validate_portable_numeric_mix(
            expression, target, source, f"Compound assignment '{expression.op}'"
        ):
            return
        if operator in ("&", "|", "^", "<<", ">>"):
            valid = self.types.is_integral_value(target) and self.types.is_integral_value(source)
        else:
            valid = self.types.is_numeric_value(target) and self.types.is_numeric_value(source)
        if not valid:
            self.session.error(
                f"Operator '{expression.op}' is not defined for '{self.types.format_type(target)}' and '{self.types.format_type(source)}'",
                expression.line,
                expression.col,
            )

    def _validate_unary_expr(self, expression):
        if expression.op == "&":
            self._validate_address_operand(expression)
            return
        operand_type = self.infer_type(expression.operand)
        if operand_type is None:
            return
        if self.types.operator_method(operand_type, expression.op, unary=True) is not None:
            self.validate_operator_access(operand_type, expression.op, expression, unary=True)
            return
        if self.gpu.values.value_type(operand_type) is not None and expression.op in ("-", "~", "+", "!"):
            if self.gpu.values.unary(expression.op, operand_type) is None:
                self.session.error(
                    f"Unary operator '{expression.op}' is not defined for '{self.types.format_type(operand_type)}'",
                    expression.line,
                    expression.col,
                )
            return
        value_type = self.types.canonical_type(self.gpu.values.read_type(operand_type)) or operand_type
        if expression.op == "*":
            valid = value_type.pointer_depth > 0 or value_type.is_array
        elif expression.op in ("++", "--"):
            valid = self.is_lvalue(expression.operand) and (
                self.types.is_numeric_value(value_type) or value_type.pointer_depth > 0
            )
            if valid:
                if not self.validate_mutable_target(expression.operand, expression.line, expression.col):
                    return
                if self.reject_borrowed_owner_mutation(expression.operand, "reassign", expression.line, expression.col):
                    return
                self._validate_property_update(
                    expression.operand, require_getter=True, line=expression.line, col=expression.col
                )
                self._validate_indexed_update(
                    expression.operand, require_getter=True, value=None, line=expression.line, col=expression.col
                )
        elif expression.op in ("+", "-"):
            valid = self.types.is_numeric_value(value_type)
        elif expression.op == "~":
            valid = self.types.is_integral_value(value_type)
        elif expression.op == "!":
            valid = value_type.base == "bool" or self.types.is_numeric_value(value_type) or value_type.pointer_depth > 0
        else:
            return
        if not valid:
            self.session.error(
                f"Unary operator '{expression.op}' is not defined for '{self.types.format_type(operand_type)}'",
                expression.line,
                expression.col,
            )

    def _static_access_owner(self, obj):
        if isinstance(obj, GenericTypeRef):
            cls = self.index.class_table.get(obj.type.base)
            return (cls, obj.type) if cls is not None else (None, None)
        if isinstance(obj, Identifier) and self.session.scope.lookup(obj.name) is None:
            cls = self.index.class_table.get(obj.name)
            return (cls, None) if cls is not None else (None, None)
        return (None, None)

    def _validate_property_update(self, target, *, require_getter, line, col, allow_getter_storage=False):
        if not isinstance(target, FieldAccessExpr):
            return
        static_class, static_owner_type = self._static_access_owner(target.obj)
        if static_class is not None and target.field in static_class.static_properties:
            prop = static_class.static_properties[target.field]
            demand_type = static_owner_type or TypeExpr(base=static_class.name)
            if prop.has_setter:
                self.generics.record_class_callable_use(demand_type, "set", target.field)
            if require_getter and prop.has_getter:
                self.generics.record_class_callable_use(demand_type, "get", target.field)
            if not prop.has_setter and (not (allow_getter_storage and prop.has_getter)):
                self.session.error(f"Property '{target.field}' has no setter", line, col)
            if require_getter and (not prop.has_getter):
                self.session.error(f"Property '{target.field}' has no getter", line, col)
            return
        receiver_type = self.infer_type(target.obj)
        class_info = self.index.class_table.get(receiver_type.base) if receiver_type else None
        prop = class_info.properties.get(target.field) if class_info else None
        if prop is None:
            return
        if prop.has_setter:
            self.generics.record_class_callable_use(receiver_type, "set", target.field)
        if require_getter and prop.has_getter:
            self.generics.record_class_callable_use(receiver_type, "get", target.field)
        if not prop.has_setter and (not (allow_getter_storage and prop.has_getter)):
            self.session.error(f"Property '{target.field}' has no setter", line, col)
        if require_getter and (not prop.has_getter):
            self.session.error(f"Property '{target.field}' has no getter", line, col)

    def _is_read_only_native_global(self, target) -> bool:
        if not isinstance(target, Identifier):
            return False
        symbol = self.session.scope.lookup(target.name)
        if symbol is None or symbol is not self.session.global_scope.lookup(target.name):
            return False
        declaration = self.index.global_declarations.get(target.name)
        origin = getattr(declaration, "source_file", None)
        return isinstance(origin, NativeHeaderSource) and origin.read_only

    def _is_native_constant(self, target) -> bool:
        """An imported constant is a value, not addressable storage."""
        if not isinstance(target, Identifier):
            return False
        symbol = self.session.scope.lookup(target.name)
        if symbol is None or symbol is not self.session.global_scope.lookup(target.name):
            return False
        declaration = self.index.global_declarations.get(target.name)
        return (
            isinstance(declaration, VarDeclStmt)
            and isinstance(getattr(declaration, "source_file", None), NativeHeaderSource)
            and (declaration.initializer is not None or declaration.source_file.value_only)
        )

    def validate_mutable_target(self, target, line, col) -> bool:
        if self._is_read_only_native_global(target):
            self.session.error("Cannot modify read-only native global", line, col)
            return False
        declared_target_type = self.infer_type(target)
        target_type = self.types.canonical_type(declared_target_type)
        if self.storage.effective_outer_const(declared_target_type, self.index.typedef_table):
            self.session.error("Cannot modify const-qualified storage", line, col)
            return False
        if self._target_has_const_receiver(target):
            self.session.error("Cannot modify through a const-qualified receiver", line, col)
            return False
        if self._aggregate_has_const_member(target_type):
            self.session.error("Cannot assign an aggregate containing const-qualified storage", line, col)
            return False
        return True

    def _aggregate_has_const_member(self, type_expr, seen=None) -> bool:
        if (
            type_expr is None
            or self.types.is_pointer_value(type_expr)
            or self.types.is_active_type_parameter(type_expr)
        ):
            return False
        name = self.types.record_tag_name(type_expr.base)
        declaration = self.index.struct_table.get(name)
        if declaration is None:
            return False
        seen = set() if seen is None else seen
        if name in seen:
            return False
        seen.add(name)
        for field in self.types.record_fields(declaration):
            field_type = self.types.canonical_type(field.type)
            if field_type is None:
                continue
            if field_type.is_const and (not self.types.is_pointer_value(field_type)):
                return True
            if self._aggregate_has_const_member(field_type, seen):
                return True
        return False

    def _analyze_identifier_value(self, expression, *, direct_callee=False, qualification_receiver=False) -> None:
        self._record_lambda_identifier(expression)
        if self.session.record_occurrences:
            self._record_identifier_occurrence(expression)
        name = expression.name
        if (direct_callee and name in {"Atomic", "Span"}) or (qualification_receiver and name == "MemoryOrder"):
            return
        if self.session.scope.lookup(name) is not None:
            return
        if self.ownership.validate_raw_lifetime_value(expression, direct_callee):
            return
        if not direct_callee and self.ownership.hosted_function_value_uses_owned_symbol(name):
            self.session.error(
                f"Hosted function '{name}' cannot be stored or forwarded as a value because bare __fn_ptr does not preserve its exact C ABI and effects; call it directly",
                expression.line,
                expression.col,
            )
            return
        if name in self.index.function_table:
            return
        if name in self.index.class_table:
            if direct_callee or qualification_receiver:
                return
            self.session.error(f"Type name '{name}' cannot be used as a runtime value", expression.line, expression.col)
            return
        if name in self.index.enum_table or name in self.index.rich_enum_table:
            if direct_callee or qualification_receiver:
                return
            self.session.error(f"Type name '{name}' cannot be used as a runtime value", expression.line, expression.col)
            return
        owners = self.index.enum_member_owners.get(name, set())
        if len(owners) == 1:
            return
        if len(owners) > 1:
            enums = ", ".join(sorted(owner or "<anonymous>" for owner in owners))
            self.session.error(
                f"Ambiguous enum member '{name}' belongs to {enums}; qualify it", expression.line, expression.col
            )
            return
        if self.index.source_macros.declared(name):
            self._refuse_undefined_macro_use(expression)
            return
        if self.declarations.known_c_global(name):
            return
        if self.calls.validate_constructor_default_member(expression, direct_callee=direct_callee):
            return
        self.session.record_unresolved_symbol(expression, direct_callee=direct_callee)

    def _record_identifier_occurrence(self, expression: Identifier) -> None:
        symbol = self.session.scope.lookup(expression.name)
        if symbol is not None and (symbol.decl_file is not None or symbol.decl_line or symbol.decl_col):
            self.session.occurrences[id(expression)] = Occurrence(
                kind=symbol.kind,
                name=expression.name,
                def_file=symbol.decl_file,
                def_line=symbol.decl_line,
                def_col=symbol.decl_col,
            )
            return
        declaration, kind = self.declarations.definition(expression.name)
        if declaration is None:
            return
        self.session.occurrences[id(expression)] = Occurrence(
            kind=kind,
            name=expression.name,
            def_file=getattr(declaration, "source_file", None),
            def_line=getattr(declaration, "name_line", 0) or getattr(declaration, "line", 0),
            def_col=getattr(declaration, "name_col", 0) or getattr(declaration, "col", 0),
        )

    def infer_type(self, expression) -> TypeExpr | None:
        """Return the type inferred at the recursive expression boundary."""
        return self._infer_type(expression)

    def _claim_local_binding(self, name, kind, line=0, col=0, *, c_name_generated=False) -> bool:
        self.declarations.validate_name(name, kind.capitalize(), line, col, c_name_generated=c_name_generated)
        existing = self.session.scope.symbols.get(name)
        if existing is None or existing.kind == "function":
            outer = self.session.scope.parent.lookup(name) if self.session.scope.parent else None
            if outer is not None and self.types.contains_thread_storage(outer.type):
                self.session.error(f"Binding '{name}' cannot shadow an active Thread owner", line, col)
                return False
            return True
        self.session.error(f"Duplicate {kind} name '{name}' in the same scope", line, col)
        return False

    def _reject_flexible_array_operand(self, expression, subject) -> None:
        """An rvalue copy of a struct with a flexible array member drops its
        elements, and reading them through the copy overruns it."""
        self.aggregates.reject_flexible_array_value(
            self._infer_type(expression), subject, expression.line, expression.col
        )

    def _reject_flexible_array_arguments(self, arguments) -> None:
        """An argument is passed by value, so it is never a struct with a
        flexible array member, whatever the callee: a generic instance, a
        variadic C function or a constructor."""
        for argument in arguments:
            if self.aggregates.reject_flexible_array_value(
                self._infer_type(argument), "Call argument", argument.line, argument.col
            ):
                return

    def _reject_flexible_array_lambda(self, expression) -> None:
        """A lambda's parameters and its declared or inferred result are by
        value, so none may be a struct with a flexible array member."""
        for parameter in expression.params:
            if self.aggregates.reject_flexible_array_value(
                parameter.type, f"Lambda parameter '{parameter.name}'", parameter.line, parameter.col
            ):
                return
        lambda_type = self._infer_type(expression)
        if lambda_type is not None and lambda_type.generic_args:
            self.aggregates.reject_flexible_array_value(
                lambda_type.generic_args[0], "Lambda return type", expression.line, expression.col
            )

    def _validate_cast_expr(self, expression) -> None:
        if not self.types.validate_cast_target_name(expression):
            return
        if self.aggregates.reject_flexible_array_value(
            expression.target_type, "Cast target", expression.line, expression.col
        ):
            return
        target = self.types.canonical_type(expression.target_type)
        source = self.types.canonical_type(self._infer_type(expression.expr))
        if target is None or source is None:
            return
        source_tuple_value = (
            (source.base == "Tuple" or source.base.startswith("("))
            and not source.is_array
            and source.pointer_depth == 0
        )
        target_tuple_value = (
            (target.base == "Tuple" or target.base.startswith("("))
            and not target.is_array
            and target.pointer_depth == 0
        )
        if (
            (source_tuple_value or target_tuple_value)
            and not self.types.is_void_value(target)
            and self.types.format_type(source) != self.types.format_type(target)
        ):
            self.session.error(
                f"Cannot cast '{self.types.format_type(source)}' to '{self.types.format_type(target)}'",
                expression.line,
                expression.col,
            )
            return
        interface_query = (
            source.base in self.index.interface_table
            and target.base in self.index.interface_table
            and target.is_nullable
            and source.pointer_depth <= 1
            and target.pointer_depth == 1
            and not source.is_array
            and not target.is_array
        )
        if (
            target.base in self.index.interface_table
            and not interface_query
            and (
                (
                    source.base not in self.index.class_table
                    and source.base not in self.index.interface_table
                    and source.base != "null"
                )
                or not self.types.types_compatible(target, source)
            )
        ):
            self.session.error(
                "Interface casts require a proven implementing reference or interface upcast",
                expression.line,
                expression.col,
            )
            return
        if source.base in self.index.interface_table and target.base in self.index.class_table:
            self.session.error(
                "Interface downcasts require runtime type proof and are not supported", expression.line, expression.col
            )
            return
        native_source = self.index.class_table.get(source.base)
        native_target = self.index.class_table.get(target.base)
        if (
            (native_source is not None and native_source.native_language == "c")
            or (native_target is not None and native_target.native_language == "c")
        ) and (
            (
                source.base != target.base
                and not self.types.is_subclass(source.base, target.base)
                and not self.types.native_resource_query_type(self.index.class_table, target, source)
            )
            or source.pointer_depth - int(source.is_nullable) != 0
            or target.pointer_depth - int(target.is_nullable) != 0
        ):
            self.session.error(
                "Managed native resources cannot be cast to or from other value types", expression.line, expression.col
            )
            return
        if (
            native_source is not None
            and native_target is not None
            and native_source.native_language == "objective-c"
            and native_target.native_language == "objective-c"
            and not self.types.is_subclass(source.base, target.base)
        ):
            # Any Objective-C object may conform to a protocol, and any class
            # may implement one: casts to or from a protocol handle are checked.
            if not (
                self.types.is_subclass(target.base, source.base)
                or native_source.native_protocol
                or native_target.native_protocol
            ):
                self.session.error(
                    "Objective-C casts require a proven object upcast or a nullable checked downcast",
                    expression.line,
                    expression.col,
                )
                return
            if not self.types.native_objective_c_downcast(self.index.class_table, target, source):
                self.session.error(
                    "Objective-C downcasts are checked and require a nullable target: (T?)value",
                    expression.line,
                    expression.col,
                )
                return
        if target.base == "__realtime_fn_ptr":
            self.session.error(
                "RealtimeFunction cannot be created by a cast; use a direct named @realtime function",
                expression.line,
                expression.col,
            )
            return
        if source.base == "Thread":
            self.aggregates.reject_thread_value_escape(expression.expr, "cast")
            return
        if self._nonportable_callable_cast(source, target, expression.expr):
            direction = "from" if self.types.is_function_pointer_word(target) else "to"
            self.session.error(
                f"Function pointers cannot be cast {direction} object pointers or integer values in strict C11",
                expression.line,
                expression.col,
            )
            return
        if self._nonportable_pointer_integer_cast(source, target, expression.expr):
            self.session.error("Pointer/integer casts require intptr_t or uintptr_t", expression.line, expression.col)
            return
        if self.types.is_void_value(source):
            if not self.types.is_void_value(target):
                self.session.error(
                    f"Cannot cast void expression to '{self.types.format_type(target)}'",
                    expression.line,
                    expression.col,
                )
            return
        if not self._is_scalar_cast_value(source):
            return
        struct_name = self.types.record_tag_name(target.base)
        if (
            not self.types.is_active_type_parameter(target)
            and struct_name in self.index.struct_table
            and target.pointer_depth == 0
            and (not target.is_array)
            and (not target.generic_args)
        ):
            self.session.error(
                f"Cannot cast scalar '{self.types.format_type(source)}' to aggregate struct '{struct_name}'",
                expression.line,
                expression.col,
            )
        elif (
            target.base in _RUNTIME_AGGREGATE_BASES
            and target.generic_args
            and (target.pointer_depth == 0)
            and (not target.is_array)
        ):
            self.session.error(
                f"Cannot cast scalar '{self.types.format_type(source)}' to runtime generic value '{self.types.format_type(target)}'",
                expression.line,
                expression.col,
            )

    def _nonportable_callable_cast(self, source, target, value) -> bool:
        # The nullable `CFunction<...>?` is the same one C word.
        source_callable = self.types.is_function_pointer_word(source)
        target_callable = self.types.is_function_pointer_word(target)
        if source_callable == target_callable:
            return False
        if (
            target_callable
            and (not source_callable)
            and (isinstance(value, NullLiteral) or self.is_known_numeric_zero(value))
        ):
            return False
        return not (source_callable and target.base == "bool" and (target.pointer_depth == 0))

    def _nonportable_pointer_integer_cast(self, source, target, value) -> bool:
        source_pointer = bool(
            source.is_array or source.pointer_depth > 0 or self.ownership.is_managed_result_type(source)
        )
        target_pointer = bool(
            target.is_array or target.pointer_depth > 0 or self.ownership.is_managed_result_type(target)
        )
        if source_pointer == target_pointer:
            return False
        if target_pointer and (not source_pointer) and self.is_known_numeric_zero(value):
            return False
        scalar = target if source_pointer else source
        if scalar.base in {"intptr_t", "uintptr_t"}:
            return False
        return bool(
            scalar.pointer_depth == 0
            and (not scalar.is_array)
            and (
                self.types.is_numeric_value(scalar)
                or self.types.is_opaque_c_scalar(scalar)
                or self.types.is_native_enum_scalar(scalar)
            )
        )

    def _is_scalar_cast_value(self, type_expr) -> bool:
        if type_expr is None:
            return False
        if type_expr.pointer_depth > 0 or type_expr.is_array or type_expr.base == "string":
            return True
        return bool(
            type_expr.base == "bool"
            or self.types.is_numeric_value(type_expr)
            or self.types.is_opaque_c_scalar(type_expr)
            or self.types.is_native_enum_scalar(type_expr)
        )

    def validate_operator_argument(self, expression, operator, right_expression, right_type, overload) -> None:
        """Validate an overloaded binary operator's declared RHS contract."""
        method, substitutions = overload
        if not method.params:
            return
        expected = method.params[0].type
        if substitutions:
            expected = self.types.substitute_type(expected, substitutions)
        if self.types.requires_string_conversion(expected, right_type):
            self.generics.record_class_method_use(right_type, "toString")
        self.storage.validate_volatile_reference_conversion(
            expected, right_expression, f"Operator '{operator}' argument", expression.line, expression.col
        )
        if not self.types.types_compatible(expected, right_type):
            self.session.error(
                f"Operator '{operator}' expects '{self.types.format_type(expected)}' but got '{self.types.format_type(right_type)}'",
                expression.line,
                expression.col,
            )

    def validate_compound_operator_result(self, expression, operator, target_type, overload) -> None:
        """Require a compound overload result that can be committed to its slot."""
        method, substitutions = overload
        result_type = method.return_type
        if substitutions:
            result_type = self.types.substitute_type(result_type, substitutions)
        if not self.types.types_compatible(target_type, result_type):
            self.session.error(
                f"Operator '{operator}' returns '{self.types.format_type(result_type)}', which cannot be stored in compound target '{self.types.format_type(target_type)}'",
                expression.line,
                expression.col,
            )

    def infer_index_type(self, expression):
        object_type = self._infer_type(expression.obj)
        value_index = self.gpu.values.index_type(object_type)
        if value_index is not None:
            return value_index
        canonical = self.types.canonical_type(object_type)
        collection = canonical is not None and (not canonical.is_array)
        if collection and canonical.base in {"Vector", "List", "Array", "Set"} and (len(canonical.generic_args) == 1):
            self.generics.record_class_method_use(
                canonical,
                "set" if self.session.analyzing_assignment_target else "get",
            )
            return canonical.generic_args[0]
        if collection and canonical.base == "Map" and (len(canonical.generic_args) == 2):
            self.generics.record_class_method_use(
                canonical,
                "set" if self.session.analyzing_assignment_target else "get",
            )
            return canonical.generic_args[1]
        if self.types.is_scalar_string_value(canonical):
            return TypeExpr(base="char", is_const=canonical.is_const)
        if (
            canonical
            and (canonical.is_array or canonical.pointer_depth > 0)
            and (
                canonical.is_array
                or canonical.base in self.storage.active_type_parameters()
                or canonical.base not in self.index.class_table
                or (canonical.pointer_depth > 1)
            )
        ):
            preserved = self.storage.strip_outer_storage_through_typedef(object_type, self.index.typedef_table)
            if preserved is not None:
                return preserved
            return self.types.strip_outer_storage(canonical, array=canonical.is_array)
        protocol = self.types.resolve_index_protocol(
            canonical, active_type_params=self.storage.active_type_parameters()
        )
        if protocol is None:
            return None
        getter = protocol.getter
        setter = protocol.setter
        selected = setter if self.session.analyzing_assignment_target else getter
        if selected is not None:
            self.generics.record_class_method_use(canonical, selected.name)
        value_type = getter.return_type if getter is not None else None
        if value_type is None and setter is not None:
            value_type = setter.params[1].type
        if value_type is not None and canonical.generic_args:
            value_type = self.types.substitute_type(value_type, protocol.substitutions(canonical))
        return value_type

    def validate_operator_access(
        self, receiver_type, operator, expression, *, unary=False, right_type=None, resolved_method=None
    ):
        receiver_type = self.types.canonical_type(receiver_type) or receiver_type
        if resolved_method is not None:
            method = resolved_method
        else:
            resolved = self.types.operator_method(receiver_type, operator, unary=unary, right_type=right_type)
            if resolved is None:
                return
            method, _ = resolved
        self.generics.record_class_method_use(receiver_type, method.name)
        cls = self.index.class_table.get(receiver_type.base)
        owner = cls.method_owners.get(method.name, cls.name) if cls else ""
        if method.access == "private" and not self._can_access_private(owner):
            self.session.error(
                f"Cannot use private operator '{owner}.{method.name}' outside its class",
                expression.line,
                expression.col,
            )

    def _infer_binary_type(self, expression):
        left = self._infer_type(expression.left)
        right = self._infer_type(expression.right)
        if self.gpu.values.involves_value(left, right):
            operation = self.gpu.values.binary(expression.op, left, right, expression.left, expression.right)
            return self.gpu.values.type_expr(operation.returns) if operation is not None else None
        left = self.gpu.values.read_type(left)
        right = self.gpu.values.read_type(right)
        overloaded = self.types.operator_return_type(left, expression.op, right_type=right)
        if overloaded is not None:
            return overloaded
        if expression.op in ("==", "!=", "<", ">", "<=", ">=", "&&", "||"):
            return TypeExpr(base="bool")
        if expression.op in ("&", "|", "^") and self._is_bool_scalar(left) and self._is_bool_scalar(right):
            # Bitwise operators over two bools are non-short-circuit logic and stay bool.
            return TypeExpr(base="bool")
        if left and right:
            pointer_result = self._infer_pointer_arithmetic(expression.op, left, right)
            if pointer_result:
                return pointer_result
            numeric = self.types.numeric_result_type(
                self.types.canonical_type(left), self.types.canonical_type(right), frozenset(self.index.enum_table)
            )
            if numeric is not None:
                return numeric
            if expression.op == "??" and left.is_nullable and not (right.is_nullable or right.base == "null"):
                # The fallback runs only when the left operand is null, so a non-null fallback makes the result non-null.
                return self.types.without_nullable(left)
        return left or right

    def _is_bool_scalar(self, type_expr: TypeExpr | None) -> bool:
        if type_expr is None:
            return False
        canonical = self.types.canonical_type(type_expr)
        return canonical.base == "bool" and canonical.pointer_depth == 0 and not canonical.is_array

    def _infer_pointer_arithmetic(self, operator, left, right):
        if operator == "-" and self.storage.is_raw_pointer_value(left):
            if self.storage.is_raw_pointer_value(right):
                return TypeExpr(base="long")
            return left
        if operator == "+":
            if self.storage.is_raw_pointer_value(left):
                return left
            if self.storage.is_raw_pointer_value(right):
                return right
        return None

    def contextualize_ternary_literals(self, expression, expected: TypeExpr | None = None) -> None:
        """Type collection-literal branches and nested literals from their context.

        In a typed position, every collection-literal branch of a ternary takes
        that position's collection type before the branches are analyzed, so
        ``Vector<Animal> zoo = c ? [Dog(), Bird()] : [Bird()]`` sees matching
        branch types. In an untyped ternary, an empty ``[]`` or ``{}`` branch
        takes the other branch's type.
        """
        if expected is not None:
            canonical = self.types.canonical_type(expected)
            if canonical is None:
                return
            if isinstance(expression, TernaryExpr):
                self.contextualize_ternary_literals(expression.true_expr, expected)
                self.contextualize_ternary_literals(expression.false_expr, expected)
                self.session.node_types.pop(id(expression), None)
                return
            if isinstance(expression, MapLiteral):
                if canonical.base != "Map" or len(canonical.generic_args) != 2 or canonical.is_array:
                    return
                self.session.contextual_literal_ids.add(id(expression))
                literal_type = self.types.collection_literal_type("Map", list(canonical.generic_args))
                self.session.record_node_type(expression, literal_type)
                self.generics.collect_type_instances(literal_type)
                for entry in expression.entries:
                    self.contextualize_ternary_literals(entry.key, canonical.generic_args[0])
                    self.contextualize_ternary_literals(entry.value, canonical.generic_args[1])
                return
            if isinstance(expression, ListLiteral):
                if canonical.is_array:
                    self.session.contextual_literal_ids.add(id(expression))
                    element_type = self.types.strip_outer_storage(canonical, array=True)
                    for element in expression.elements:
                        self.contextualize_ternary_literals(element, element_type)
                    return
                if canonical.base in {"Array", "List", "Vector"} and len(canonical.generic_args) == 1:
                    self.session.contextual_literal_ids.add(id(expression))
                    literal_type = self.types.collection_literal_type(canonical.base, list(canonical.generic_args))
                    self.session.record_node_type(expression, literal_type)
                    self.generics.collect_type_instances(literal_type)
                    for element in expression.elements:
                        self.contextualize_ternary_literals(element, canonical.generic_args[0])
                return
            if isinstance(expression, BraceInitializer) and not expression.elements:
                if (
                    not canonical.is_array
                    and canonical.generic_args
                    and canonical.base in {"Array", "List", "Map", "Set", "Vector"}
                ):
                    literal_type = self.types.collection_literal_type(canonical.base, list(canonical.generic_args))
                    self.session.record_node_type(expression, literal_type)
                    self.generics.collect_type_instances(literal_type)
                return
            return
        if not isinstance(expression, TernaryExpr):
            return
        branches = (expression.true_expr, expression.false_expr)
        empty = [branch for branch in branches if self.types.is_empty_contextual_literal(branch)]
        if len(empty) != 1:
            return
        other = branches[1] if empty[0] is branches[0] else branches[0]
        inferred_expected = self._infer_type(other)
        if inferred_expected is None:
            return
        for branch in empty:
            self.apply_initializer_plan(
                self.aggregates.plan_collection_initializer(
                    inferred_expected, branch, "Ternary branch", branch.line, branch.col
                )
            )
        self.session.node_types.pop(id(expression), None)

    @staticmethod
    def _ternary_is_null_literal(expr) -> bool:
        return isinstance(expr, NullLiteral) or (isinstance(expr, Identifier) and expr.name == "NULL")

    @staticmethod
    def _ternary_stable_path(expr) -> str | None:
        fields: list[str] = []
        current = expr
        while isinstance(current, FieldAccessExpr):
            if current.optional:
                return None
            fields.append(current.field)
            current = current.obj
        if isinstance(current, Identifier):
            root = current.name
        elif isinstance(current, SelfExpr):
            root = "self"
        else:
            return None
        if not fields:
            return root
        fields.reverse()
        return root + "." + ".".join(fields)

    @staticmethod
    def _ternary_path_covers(assigned: str, fact: str) -> bool:
        return fact == assigned or fact.startswith(assigned + ".")

    def _ternary_paths_surviving(self, paths: frozenset[str], expression) -> frozenset[str]:
        if not paths or expression is None:
            return paths
        has_call = False
        unknown_write = False
        field_store = False
        assigned_paths: list[str] = []
        address_escapes: list[str] = []
        pending = [expression]
        while pending:
            node = pending.pop()
            if node is None or isinstance(node, LambdaExpr) or not dataclasses.is_dataclass(node):
                continue
            if isinstance(node, AssignExpr):
                target_path = self._ternary_stable_path(node.target)
                if target_path is None:
                    unknown_write = True
                else:
                    assigned_paths.append(target_path)
                    if "." in target_path:
                        field_store = True
            elif isinstance(node, UnaryExpr):
                if node.op == "&":
                    esc = self._ternary_stable_path(node.operand)
                    if esc is not None:
                        address_escapes.append(esc)
                elif node.op in ("++", "--"):
                    target_path = self._ternary_stable_path(node.operand)
                    if target_path is None:
                        unknown_write = True
                    else:
                        assigned_paths.append(target_path)
                        if "." in target_path:
                            field_store = True
            elif isinstance(node, CallExpr):
                has_call = True
            for field in dataclasses.fields(node):
                child = getattr(node, field.name)
                if isinstance(child, (list, tuple)):
                    for item in child:
                        if dataclasses.is_dataclass(item):
                            pending.append(item)
                elif dataclasses.is_dataclass(child):
                    pending.append(child)
        if unknown_write:
            return frozenset()
        kept: set[str] = set()
        for fact in paths:
            is_field = "." in fact
            if field_store and is_field:
                continue
            if any(self._ternary_path_covers(assigned, fact) for assigned in assigned_paths):
                continue
            if any(self._ternary_path_covers(escaped, fact) for escaped in address_escapes):
                continue
            if has_call:
                root = fact.split(".", 1)[0]
                if is_field or root in self.index.global_declarations or root in self.index.class_table:
                    continue
            kept.add(fact)
        return frozenset(kept)

    def _ternary_path_has_weak(self, expression) -> bool:
        fields: list[str] = []
        current = expression
        while isinstance(current, FieldAccessExpr):
            fields.append(current.field)
            current = current.obj
        is_class_root = False
        current_type = None
        if isinstance(current, Identifier):
            symbol = self.session.scope.lookup(current.name)
            if symbol is not None:
                if symbol.is_weak:
                    return True
                current_type = symbol.type
            elif current.name in self.index.class_table:
                is_class_root = True
                current_type = TypeExpr(base=current.name)
            else:
                return False
        elif isinstance(current, SelfExpr):
            symbol = self.session.scope.lookup("self")
            if symbol is None:
                return False
            current_type = symbol.type
        else:
            return False
        for field_name in reversed(fields):
            if current_type is None:
                return False
            canonical = self.types.canonical_type(current_type) or current_type
            cls = self.index.class_table.get(canonical.base)
            if cls is None:
                return False
            field_decl = cls.static_fields.get(field_name) if is_class_root else cls.fields.get(field_name)
            is_class_root = False
            if field_decl is None:
                return False
            if getattr(field_decl, "is_weak", False):
                return True
            current_type = field_decl.type
        return False

    def _ternary_condition_nonnull_paths(self, expression, truth: bool) -> frozenset[str]:
        if expression is None:
            return frozenset()
        pending: list[tuple[object, bool, bool]] = [(expression, truth, False)]
        answers: list[frozenset[str]] = []
        while pending:
            node, outcome, join = pending.pop()
            if join:
                right = answers.pop()
                left = answers.pop()
                if (node.op == "&&") == outcome:
                    if left:
                        left = self._ternary_paths_surviving(left, node.right)
                    answers.append(left | right)
                else:
                    answers.append(left & right)
            elif isinstance(node, UnaryExpr) and node.op == "!":
                pending.append((node.operand, not outcome, False))
            elif isinstance(node, BinaryExpr) and node.op in ("&&", "||"):
                pending.extend(((node, outcome, True), (node.right, outcome, False), (node.left, outcome, False)))
            elif isinstance(node, BinaryExpr) and node.op in ("==", "!=") and (node.op == "!=") == outcome:
                target_expr = None
                if self._ternary_is_null_literal(node.left):
                    target_expr = node.right
                elif self._ternary_is_null_literal(node.right):
                    target_expr = node.left
                path: str | None = None
                if target_expr is not None and not self._ternary_path_has_weak(target_expr):
                    path = self._ternary_stable_path(target_expr)
                answers.append(frozenset((path,)) if path is not None else frozenset())
            else:
                answers.append(frozenset())
        return answers.pop()

    def _infer_ternary_branch_type(self, branch, narrowed_paths: frozenset[str]) -> TypeExpr | None:
        if isinstance(branch, TernaryExpr):
            return self._infer_ternary_type_with_narrowing(branch, narrowed_paths)
        branch_type = self._infer_type(branch)
        if branch_type is not None and narrowed_paths:
            canonical = self.types.canonical_type(branch_type) or branch_type
            if canonical.is_nullable:
                path = self._ternary_stable_path(branch)
                if path is not None and path in narrowed_paths:
                    return self.types.without_nullable(canonical)
        return branch_type

    def _infer_ternary_type(self, expression):
        return self._infer_ternary_type_with_narrowing(expression, frozenset())

    def _infer_ternary_type_with_narrowing(self, expression, narrowed_paths: frozenset[str]):
        self.contextualize_ternary_literals(expression)
        surviving = (
            self._ternary_paths_surviving(narrowed_paths, expression.condition) if narrowed_paths else frozenset()
        )
        true_narrowed = surviving | self._ternary_condition_nonnull_paths(expression.condition, True)
        false_narrowed = surviving | self._ternary_condition_nonnull_paths(expression.condition, False)
        true_type = self._infer_ternary_branch_type(expression.true_expr, true_narrowed)
        false_type = self._infer_ternary_branch_type(expression.false_expr, false_narrowed)
        if true_type is None or false_type is None:
            return true_type or false_type
        if self.gpu.values.is_storage(true_type) != self.gpu.values.is_storage(false_type):
            true_type = self.gpu.values.read_type(true_type)
            false_type = self.gpu.values.read_type(false_type)
        true_is_null = true_type.base == "null"
        false_is_null = false_type.base == "null"
        if true_is_null and self.types.is_pointer_value(false_type):
            canonical_false = self.types.canonical_type(false_type) or false_type
            return false_type if canonical_false.is_nullable else replace(false_type, is_nullable=True)
        if false_is_null and self.types.is_pointer_value(true_type):
            canonical_true = self.types.canonical_type(true_type) or true_type
            return true_type if canonical_true.is_nullable else replace(true_type, is_nullable=True)
        # C promotes two _Bool arms to int; a btrc conditional over two bools stays bool.
        if self._is_bool_scalar(true_type) and self._is_bool_scalar(false_type):
            return TypeExpr(base="bool")
        canonical_true = self.types.canonical_type(true_type) or true_type
        canonical_false = self.types.canonical_type(false_type) or false_type
        numeric = self.types.numeric_result_type(
            canonical_true,
            canonical_false,
            frozenset(self.index.enum_table),
        )
        if numeric is not None:
            return numeric
        true_nullable = canonical_true.is_nullable
        false_nullable = canonical_false.is_nullable
        either_nullable = true_nullable or false_nullable
        if self.types.types_compatible(true_type, false_type):
            if false_nullable and not true_nullable and self.types.types_compatible(false_type, true_type):
                chosen = false_type
            else:
                chosen = true_type
        elif self.types.types_compatible(false_type, true_type):
            chosen = false_type
        else:
            chosen = true_type
        canonical_chosen = self.types.canonical_type(chosen) or chosen
        if either_nullable and not canonical_chosen.is_nullable and self.types.is_pointer_value(chosen):
            return replace(chosen, is_nullable=True)
        return chosen

    def _infer_type(self, expr) -> TypeExpr | None:
        """Infer a type, memoizing results to avoid quadratic re-inference."""
        if expr is None:
            return None
        cached = self.session.node_types.get(id(expr))
        if cached is not None:
            return self.session.record_node_type(expr, cached)
        result = self._infer_type_uncached(expr)
        if result is None:
            return None
        return self.session.record_node_type(expr, result)

    def _infer_type_uncached(self, expr) -> TypeExpr | None:
        if isinstance(expr, IntLiteral):
            return self.types.infer_integer_literal_type(expr.raw, expr.value)
        elif isinstance(expr, FloatLiteral):
            return self.types.float_literal_type(expr.raw)
        elif isinstance(expr, STRING_CONSTANT_NODES):
            return TypeExpr(base="string")
        elif isinstance(expr, CharLiteral):
            return TypeExpr(base="char")
        elif isinstance(expr, BoolLiteral):
            return TypeExpr(base="bool")
        elif isinstance(expr, FStringLiteral):
            return TypeExpr(base="string")
        elif isinstance(expr, SizeofExpr):
            return TypeExpr(base="size_t")
        elif isinstance(expr, NullLiteral):
            return TypeExpr(base="null", pointer_depth=1, is_nullable=True)
        elif isinstance(expr, Identifier):
            if expr.name == "NULL":
                return TypeExpr(base="null", pointer_depth=1, is_nullable=True)
            sym = self.session.scope.lookup(expr.name)
            if sym:
                value_type = self.types.canonical_type(sym.type) or sym.type
                # Typedefs carry qualifier layers that a flattened type cannot
                # represent. Keep volatile scalar aliases too: taking their
                # address must move that qualifier below the new pointer.
                if value_type is not sym.type and (
                    self.storage.volatile_depths(sym.type)
                    or (
                        self.storage.is_raw_pointer_value(value_type)
                        and self.storage.const_qualifier_depths(sym.type, self.index.typedef_table)
                        != self.storage.const_qualifier_depths(value_type, self.index.typedef_table)
                    )
                ):
                    value_type = sym.type
                if value_type is not None and (
                    value_type.is_extern or value_type.is_static or value_type.is_auto or value_type.is_register
                ):
                    value_type = self.types.value_type(value_type)
                return value_type
            function = self.index.function_table.get(expr.name)
            if function and getattr(function, "gpu", None) is not None:
                # An entry point's name is a shader value (gpu-native.md 2.10).
                return self.gpu.typed_calls.entry_value_type(expr)
            if function:
                return self.types.function_value_type(function)
            owners = self.index.enum_member_owners.get(expr.name, set())
            if len(owners) == 1:
                owner = next(iter(owners))
                return TypeExpr(base=owner or "int")
            if expr.name in {"stdin", "stdout", "stderr"}:
                return TypeExpr(base="FILE", pointer_depth=1)
            if expr.name == "__func__":
                return TypeExpr(base="char", pointer_depth=1, is_const=True)
            predefined = self.types.c_predefined_identifier_type(expr.name)
            if predefined == "const char*":
                return TypeExpr(base="char", pointer_depth=1, is_const=True)
            if predefined is not None:
                return TypeExpr(base=predefined)
            if self.types.c_opaque_value_identifier(expr.name):
                return None
            if self.types.c_integer_identifier(expr.name):
                return TypeExpr(base="int")
            return None
        elif isinstance(expr, SelfExpr):
            if self.session.current_class:
                return self.types.current_self_type()
            return None
        elif isinstance(expr, SuperExpr):
            if self.session.current_class and self.session.current_class.parent:
                return TypeExpr(
                    base=self.session.current_class.parent,
                    generic_args=list(self.session.current_class.parent_generic_args),
                    pointer_depth=1,
                )
            return None
        elif isinstance(expr, FieldAccessExpr):
            return self._infer_field_access_type(expr)
        elif isinstance(expr, CallExpr):
            return self.calls.infer_call_type(expr)
        elif isinstance(expr, NewExpr):
            if expr.type.base in ("Thread", "Mutex"):
                return replace(expr.type, pointer_depth=0)
            return TypeExpr(base=expr.type.base, generic_args=expr.type.generic_args, pointer_depth=1)
        elif isinstance(expr, IndexExpr):
            return self.infer_index_type(expr)
        elif isinstance(expr, BinaryExpr):
            return self._infer_binary_type(expr)
        elif isinstance(expr, CastExpr):
            return expr.target_type
        elif isinstance(expr, UnaryExpr):
            operand_type = self._infer_type(expr.operand)
            if operand_type is None:
                return None
            canonical_operand = self.types.canonical_type(operand_type)
            if expr.op == "&":
                if isinstance(expr.operand, Identifier) and expr.operand.name in self.index.function_table:
                    return operand_type
                return self.types.add_outer_pointer(operand_type, clear_array=True)
            if expr.op == "*":
                if canonical_operand and (canonical_operand.is_array or canonical_operand.pointer_depth > 0):
                    preserved = self.storage.strip_outer_storage_through_typedef(operand_type, self.index.typedef_table)
                    if preserved is not None:
                        return preserved
                    return self.types.strip_outer_storage(canonical_operand, array=canonical_operand.is_array)
            if expr.op == "!":
                return TypeExpr(base="bool")
            if self.gpu.values.value_type(operand_type) is not None:
                operation = self.gpu.values.unary(expr.op, operand_type)
                return self.gpu.values.type_expr(operation.returns) if operation is not None else None
            if expr.op not in ("++", "--"):
                operand_type = self.gpu.values.read_type(operand_type)
            overloaded = self.types.operator_return_type(operand_type, expr.op, unary=True)
            if overloaded is not None:
                return overloaded
            return operand_type
        elif isinstance(expr, TernaryExpr):
            return self._infer_ternary_type(expr)
        elif isinstance(expr, CommaExpr):
            # C's comma operator (for headers only): the last operand's value.
            return self._infer_type(expr.elements[-1])
        elif isinstance(expr, AssignExpr):
            return self._infer_type(expr.target)
        elif isinstance(expr, LambdaExpr):
            if expr.return_type:
                ret = expr.return_type
            else:
                ret = self._infer_lambda_return(expr)
            param_types = [p.type for p in expr.params]
            return TypeExpr(base="__fn_ptr", generic_args=[ret] + param_types)
        elif isinstance(expr, TupleLiteral):
            elem_types = []
            for el in expr.elements:
                t = self._infer_type(el)
                elem_types.append(t if t else TypeExpr(base="int"))
            return TypeExpr(base="Tuple", generic_args=elem_types)
        elif isinstance(expr, ListLiteral):
            if expr.elements:
                elem_type = self._infer_literal_part_type(expr.elements)
                if elem_type:
                    return self.types.collection_literal_type("Vector", [elem_type])
            return self.types.collection_literal_type("Vector", [TypeExpr(base="int")])
        elif isinstance(expr, MapLiteral):
            if expr.entries:
                key_type = self._infer_literal_part_type([entry.key for entry in expr.entries])
                val_type = self._infer_literal_part_type([entry.value for entry in expr.entries])
                if key_type and val_type:
                    return self.types.collection_literal_type("Map", [key_type, val_type])
            return self.types.collection_literal_type("Map", [TypeExpr(base="string"), TypeExpr(base="int")])
        elif isinstance(expr, SpawnExpr):
            ret_type = self._infer_spawn_return_type(expr.fn)
            return TypeExpr(base="Thread", generic_args=[ret_type])
        elif isinstance(expr, BraceInitializer):
            if expr.elements:
                first_type = self._infer_type(expr.elements[0])
                return first_type
            return None
        return None

    def _infer_field_access_type(self, expr):
        if isinstance(expr.obj, GenericTypeRef):
            class_info = self.index.class_table.get(expr.obj.type.base)
            if (
                class_info is None
                or not class_info.generic_params
                or len(expr.obj.type.generic_args) != len(class_info.generic_params)
            ):
                return None
            subs = dict(zip(class_info.generic_params, expr.obj.type.generic_args))
            if expr.field in class_info.static_fields:
                return self.types.substitute_type(class_info.static_fields[expr.field].type, subs)
            if expr.field in class_info.static_properties:
                return self.types.substitute_type(class_info.static_properties[expr.field].type, subs)
            method = class_info.methods.get(expr.field)
            if (
                method is not None
                and method.access == "class"
                and not method.is_constructor
                and not method.generic_params
            ):
                return self.types.substitute_type(self.types.function_value_type(method), subs)
            return None
        if isinstance(expr.obj, Identifier):
            if expr.obj.name == "MemoryOrder" and expr.field in {
                "RELAXED",
                "ACQUIRE",
                "RELEASE",
                "ACQ_REL",
                "SEQ_CST",
            }:
                return TypeExpr(base="MemoryOrder")
            enum_values = self.index.enum_table.get(expr.obj.name)
            if enum_values is not None and expr.field in enum_values:
                return TypeExpr(base=expr.obj.name or "int")
            rich_enum = self.index.rich_enum_table.get(expr.obj.name)
            if rich_enum and any(variant.name == expr.field for variant in rich_enum.variants):
                return TypeExpr(base="int")
            class_info = (
                self.index.class_table.get(expr.obj.name) if self.session.scope.lookup(expr.obj.name) is None else None
            )
            if class_info is not None and class_info.generic_params:
                return None
            if class_info and expr.field in class_info.static_fields:
                return class_info.static_fields[expr.field].type
            if class_info and expr.field in class_info.static_properties:
                return class_info.static_properties[expr.field].type
            shader = self.gpu.typed_calls.entry_value_type(expr) if class_info else None
            if shader is not None:
                return shader
            if class_info:
                method = class_info.methods.get(expr.field)
                if (
                    method is not None
                    and method.access == "class"
                    and not method.is_constructor
                    and not method.generic_params
                ):
                    return self.types.function_value_type(method)
        obj_type = self._infer_type(expr.obj)
        member = self.gpu.values.member(obj_type, expr.field)
        if member is not None:
            return member[1]
        canonical_obj = self.types.canonical_type(obj_type)
        if canonical_obj and self.types.is_scalar_string_value(canonical_obj) and expr.field == "length":
            return TypeExpr(base="int")
        if (
            canonical_obj
            and canonical_obj.base == "Span"
            and canonical_obj.pointer_depth == 0
            and (not canonical_obj.is_array)
            and len(canonical_obj.generic_args) == 1
            and expr.field == "length"
        ):
            return TypeExpr(base="size_t")
        if (
            obj_type
            and (obj_type.base == "Tuple" or obj_type.base.startswith("("))
            and (
                (not obj_type.is_array and obj_type.pointer_depth == 0)
                or (expr.arrow and (obj_type.is_array or obj_type.pointer_depth == 1))
            )
        ):
            if expr.field.startswith("_") and expr.field[1:].isdigit():
                index = int(expr.field[1:])
                if expr.field == f"_{index}" and index < len(obj_type.generic_args):
                    return obj_type.generic_args[index]
            return None
        if obj_type and obj_type.base in self.index.rich_enum_table:
            if expr.field == "tag":
                return TypeExpr(base="int")
            return None
        if canonical_obj and (not canonical_obj.is_array) and canonical_obj.pointer_depth <= 1:
            if (
                canonical_obj.base in {"Array", "List", "Map", "Set", "Vector"}
                and canonical_obj.generic_args
                and expr.field in {"len", "length", "size"}
                and canonical_obj.base in self.index.class_table
                and self.index.class_table[canonical_obj.base].fields.get("len") is not None
            ):
                if expr.field == "length":
                    return TypeExpr(base="int")
                return TypeExpr(base="int", is_const=obj_type.is_const)
            if (
                canonical_obj.base in {"Bytes", "StringBuilder"}
                and (not canonical_obj.generic_args)
                and expr.field == "length"
                and canonical_obj.base in self.index.class_table
                and self.index.class_table[canonical_obj.base].fields.get("len") is not None
            ):
                return TypeExpr(base="int")
        if isinstance(expr.obj, FieldAccessExpr) and isinstance(expr.obj.obj, FieldAccessExpr):
            data_expr = expr.obj.obj
            if isinstance(data_expr.obj, (Identifier, FieldAccessExpr)):
                s_type = self._infer_type(data_expr.obj)
                if s_type and s_type.base in self.index.rich_enum_table:
                    enum_decl = self.index.rich_enum_table[s_type.base]
                    variant_name = expr.obj.field
                    for v in enum_decl.variants:
                        if v.name == variant_name:
                            for p in v.params:
                                if p.name == expr.field:
                                    return p.type
        if obj_type and obj_type.base in self.index.class_table:
            cls = self.index.class_table[obj_type.base]
            field_type = None
            is_property = False
            if expr.field in cls.static_properties:
                self.session.error(
                    f"Class property '{expr.field}' must be accessed on '{cls.name}', not on an instance",
                    expr.line,
                    expr.col,
                )
                return
            if expr.field in cls.properties:
                field_type = cls.properties[expr.field].type
                is_property = True
            elif expr.field in cls.fields:
                field_type = cls.fields[expr.field].type
            if field_type and cls.generic_params and obj_type.generic_args:
                subs = dict(zip(cls.generic_params, obj_type.generic_args))
                field_type = self.types.substitute_type(field_type, subs)
            return self._const_member_type(obj_type, field_type, is_property)
        if obj_type and not self.types.is_active_type_parameter(obj_type):
            struct_name = self.types.record_tag_name(obj_type.base)
            struct_decl = self.index.struct_table.get(struct_name)
            if struct_decl:
                member = self.types.record_member(struct_decl, expr.field)
                field_type = member.type if member is not None else None
                return self._const_member_type(obj_type, field_type)
        return None

    @staticmethod
    def _const_member_type(receiver_type, field_type, is_property=False):
        if (
            field_type is not None
            and receiver_type.is_const
            and (not is_property)
            and (field_type.pointer_depth == 0)
            and (field_type.base != "string")
        ):
            return replace(field_type, is_const=True)
        return field_type

    # Every evaluated integer constant is a C ``long long``, as in btrc's
    # ConstantValidator: an operation whose result leaves that range is not a
    # constant expression, and a value only an unsigned type can hold is a
    # constant btrc cannot evaluate.
    _LLONG_MIN = -(1 << 63)
    _LLONG_MAX = (1 << 63) - 1

    def lookup_const_identifier(self, name: str) -> tuple[bool, int | None]:
        return self._constant_identifier(name, None, frozenset())

    def lookup_const_field(self, field_expr: FieldAccessExpr) -> tuple[bool, int | None]:
        return self._constant_field(field_expr, None, frozenset())

    def char_literal_value(self, raw: str) -> int:
        return self._character_constant_value(raw)

    def evaluate_const_generic(
        self, expression, env: dict[str, int] | None = None
    ) -> tuple[bool, int | None, str | None]:
        return ValueGenericEvaluator.eval_const_generic_expr(expression, env or {}, self)

    def integer_constant_expression(
        self, expression, *, enum_owner=None, allowed_enum_members=()
    ) -> tuple[bool, int | None]:
        """The one integer-constant query, with three answers: ``(False, None)``
        for an expression that is not an integer constant expression, ``(True,
        None)`` for a constant btrc cannot evaluate (``sizeof``, a C macro, a
        value beyond ``long long``), and ``(True, value)``."""
        allowed = frozenset(allowed_enum_members)
        return self._integer_constant_node(expression, enum_owner, allowed)

    def _integer_constant_node(self, expression, enum_owner, allowed):
        if isinstance(expression, IntLiteral):
            return (True, expression.value if expression.value <= self._LLONG_MAX else None)
        if isinstance(expression, BoolLiteral):
            return (True, int(expression.value))
        if isinstance(expression, CharLiteral):
            return (True, self._character_constant_value(expression.value))
        if isinstance(expression, Identifier):
            self._refuse_undefined_macro_use(expression)
            return self._constant_identifier(expression.name, enum_owner, allowed)
        if isinstance(expression, FieldAccessExpr):
            return self._constant_field(expression, enum_owner, allowed)
        if isinstance(expression, SizeofExpr):
            if isinstance(expression.operand, SizeofExprOp):
                operand = expression.operand.expr
                # A constant context (an array bound, an enum value) may never
                # analyze the operand, so the piece refusal is raised here too.
                if isinstance(operand, StringConcat) and self._refuse_unresolved_string_piece(operand):
                    return (False, None)
                decoded = self.index.source_macros.string_constant(operand)
                if decoded is not None:
                    return (True, len(decoded) + 1)
            return (True, None)
        if isinstance(expression, CastExpr):
            if not self.types.is_integral_value(expression.target_type):
                return (False, None)
            target = self.types.canonical_type(expression.target_type)
            if target is None:
                return (False, None)
            if isinstance(expression.expr, FloatLiteral):
                return self._converted_constant(self.types.float_literal_value(expression.expr.raw), target.base)
            valid, value = self._integer_constant_node(expression.expr, enum_owner, allowed)
            if not valid or value is None:
                return (valid, value)
            return self._converted_constant(value, target.base)
        if isinstance(expression, UnaryExpr) and expression.op in {"+", "-", "~", "!"}:
            valid, value = self._integer_constant_node(expression.operand, enum_owner, allowed)
            if not valid or value is None:
                return (valid, None)
            return self._apply_constant_unary(expression.op, value)
        if isinstance(expression, BinaryExpr):
            if expression.op not in {
                "+",
                "-",
                "*",
                "/",
                "%",
                "<<",
                ">>",
                "&",
                "|",
                "^",
                "==",
                "!=",
                "<",
                ">",
                "<=",
                ">=",
                "&&",
                "||",
            }:
                return (False, None)
            left_valid, left = self._integer_constant_node(expression.left, enum_owner, allowed)
            right_valid, right = self._integer_constant_node(expression.right, enum_owner, allowed)
            if not left_valid or not right_valid:
                return (False, None)
            if left is None or right is None:
                return (True, None)
            return self._apply_constant_binary(expression.op, left, right)
        if isinstance(expression, TernaryExpr):
            condition_valid, condition = self._integer_constant_node(expression.condition, enum_owner, allowed)
            true_valid, true_value = self._integer_constant_node(expression.true_expr, enum_owner, allowed)
            false_valid, false_value = self._integer_constant_node(expression.false_expr, enum_owner, allowed)
            if not condition_valid or not true_valid or (not false_valid):
                return (False, None)
            if condition is not None:
                return (True, true_value if condition else false_value)
            if true_value == false_value:
                return (True, true_value)
            return (True, None)
        return (False, None)

    def _constant_identifier(self, name, enum_owner, allowed):
        if enum_owner is not None:
            if name in allowed:
                return (True, self.index.enum_constant_values.get((enum_owner, name)))
            if name in self.index.enum_table.get(enum_owner, ()):
                return (False, None)
            if self._is_constant_macro_name(name):
                return (True, None)
            return (False, None)
        owners = self.index.enum_member_owners.get(name, set())
        if len(owners) == 1:
            owner = next(iter(owners))
            return (True, self.index.enum_constant_values.get((owner, name)))
        sym = self.session.scope.lookup(name)
        if sym is not None and sym.const_generic:
            return (True, None)
        gdecl = self.index.global_declarations.get(name)
        if (
            gdecl is not None
            and getattr(gdecl, "type", None) is not None
            and gdecl.type.is_const
            and getattr(gdecl, "initializer", None) is not None
            and not gdecl.type.is_array
            and gdecl.type.pointer_depth == 0
        ):
            return self._integer_constant_node(gdecl.initializer, enum_owner, allowed)
        if self._is_constant_macro_name(name):
            return (True, None)
        return (False, None)

    def _constant_field(self, expression, enum_owner, allowed):
        if not isinstance(expression.obj, Identifier):
            return (False, None)
        owner = expression.obj.name
        values = self.index.enum_table.get(owner)
        if values is None and owner in self.index.rich_enum_table:
            if enum_owner is not None:
                return (False, None)
            for index, variant in enumerate(self.index.rich_enum_table[owner].variants):
                if expression.field == variant.name:
                    return (True, index)
        if values is None or expression.field not in values:
            return (False, None)
        if enum_owner is not None and (owner != enum_owner or expression.field not in allowed):
            return (False, None)
        return (True, self.index.enum_constant_values.get((owner, expression.field)))

    def _refuse_unresolved_string_piece(self, expression) -> bool:
        """Refuse, once, a concatenation piece that is no string-literal macro."""
        unresolved = self.index.source_macros.unresolved_string_piece(expression)
        if unresolved is None:
            return False
        if id(expression) not in self._refused_string_concats:
            self._refused_string_concats.add(id(expression))
            self.session.error(
                f"Cannot concatenate '{unresolved.name}' with an adjacent string literal: "
                "it is not a source macro that expands to a string literal",
                expression.line,
                expression.col,
            )
        return True

    def _refuse_undefined_macro_use(self, expression: Identifier) -> None:
        """Code, constant contexts included, may not use an #undef'd source macro (U1, U2)."""

        violation = self.index.source_macros.code_use_violation(expression.name)
        if violation is not None and id(expression) not in self._refused_macro_uses:
            self._refused_macro_uses.add(id(expression))
            self.session.error(violation, expression.line, expression.col)

    def _is_constant_macro_name(self, name) -> bool:
        return self.index.source_macros.declared(name) or (name.isupper() and name != "NULL")

    def _character_constant_value(self, raw):
        return LiteralDecoder.decode_character(raw)

    def _converted_constant(self, value, target_base):
        """Convert a constant as a cast does: a value outside a known target
        range is not a constant, and one beyond ``long long`` (or a target
        without known bounds) cannot be evaluated."""
        converted = self.types.convert_integral_literal(value, target_base)
        if converted is None:
            return (not self.types.has_integral_range(target_base), None)
        if not self._LLONG_MIN <= converted <= self._LLONG_MAX:
            return (True, None)
        return (True, converted)

    @classmethod
    def _apply_constant_unary(cls, operator, value):
        if operator == "-" and value == cls._LLONG_MIN:
            return (False, None)
        return (
            True,
            {"+": lambda: value, "-": lambda: -value, "~": lambda: ~value, "!": lambda: int(not value)}[operator](),
        )

    @classmethod
    def _apply_constant_binary(cls, operator, left, right):
        if operator in {"/", "%"} and (right == 0 or (left == cls._LLONG_MIN and right == -1)):
            return (False, None)
        if operator in {"<<", ">>"} and (not 0 <= right < 64):
            return (False, None)
        if operator == "<<" and (left < 0 or left > cls._LLONG_MAX >> right):
            return (False, None)
        if operator == ">>" and left < 0:
            return (True, None)
        if operator == "/":
            quotient = abs(left) // abs(right)
            value = -quotient if (left < 0) != (right < 0) else quotient
            return (True, value)
        if operator == "%":
            _, quotient = cls._apply_constant_binary("/", left, right)
            return (True, left - quotient * right)
        operations = {
            "+": lambda: left + right,
            "-": lambda: left - right,
            "*": lambda: left * right,
            "<<": lambda: left << right,
            ">>": lambda: left >> right,
            "&": lambda: left & right,
            "|": lambda: left | right,
            "^": lambda: left ^ right,
            "==": lambda: int(left == right),
            "!=": lambda: int(left != right),
            "<": lambda: int(left < right),
            ">": lambda: int(left > right),
            "<=": lambda: int(left <= right),
            ">=": lambda: int(left >= right),
            "&&": lambda: int(bool(left) and bool(right)),
            "||": lambda: int(bool(left) or bool(right)),
        }
        try:
            value = operations[operator]()
        except KeyError, OverflowError:
            return (False, None)
        if not cls._LLONG_MIN <= value <= cls._LLONG_MAX:
            return (False, None)
        return (True, value)

    @staticmethod
    def _is_optional_value_expression(expression) -> bool:
        if isinstance(expression, FieldAccessExpr):
            return expression.optional
        return (
            isinstance(expression, CallExpr)
            and isinstance(expression.callee, FieldAccessExpr)
            and expression.callee.optional
        )

    def _validate_binary_expr(self, expression):
        left = self._infer_type(expression.left)
        right = self._infer_type(expression.right)
        if left is None or right is None:
            return
        self.aggregates.reject_thread_observation(expression.left)
        self.aggregates.reject_thread_observation(expression.right)
        operator = expression.op
        if self.gpu.values.involves_value(left, right):
            if self.gpu.values.binary(operator, left, right, expression.left, expression.right) is None:
                self.session.error(
                    f"Operator '{operator}' is not defined for '{self.types.format_type(left)}' and '{self.types.format_type(right)}'",
                    expression.line,
                    expression.col,
                )
            return
        left = self.gpu.values.read_type(left)
        right = self.gpu.values.read_type(right)
        if left.base == right.base and self.types.is_active_type_parameter(left):
            return
        overload = self.types.operator_method(left, operator, right_type=right)
        if overload is not None:
            self.validate_operator_argument(expression, operator, expression.right, right, overload)
            self.validate_operator_access(left, operator, expression, right_type=right, resolved_method=overload[0])
            return
        reverse_overload = self.types.reverse_operator_method(left, right, operator)
        if reverse_overload is not None:
            rev_method, _, _ = reverse_overload
            self.validate_operator_access(right, operator, expression, resolved_method=rev_method)
            return
        if operator == "+" and self.types.is_scalar_string_value(left) and self.types.is_scalar_string_value(right):
            return
        if operator in {"+", "-", "*", "/", "%", "&", "|", "^", "<<", ">>", "==", "!=", "<", ">", "<=", ">="} and (
            not self._validate_portable_numeric_mix(expression, left, right, f"Operator '{operator}'")
        ):
            return
        if operator == "??":
            try:
                self.types.coalesce_domain(
                    self.types.canonical_type(left),
                    self.types.canonical_type(right),
                    left_is_optional_value=self._is_optional_value_expression(expression.left),
                )
            except OperatorTypeError as error:
                self.session.error(str(error), expression.line, expression.col)
            return
        if operator in ("&&", "||"):
            valid = left.base == right.base == "bool"
        elif operator in ("&", "|", "^", "<<", ">>"):
            valid = self.types.is_integral_value(left) and self.types.is_integral_value(right)
        elif operator in ("+", "-"):
            numeric = self.types.is_numeric_value(left) and self.types.is_numeric_value(right)
            pointer_offset = (self.storage.is_raw_pointer_value(left) and self.types.is_integral_value(right)) or (
                operator == "+" and self.types.is_integral_value(left) and self.storage.is_raw_pointer_value(right)
            )
            pointer_difference = (
                operator == "-"
                and self.storage.is_raw_pointer_value(left)
                and self.storage.is_raw_pointer_value(right)
                and (self.types.types_compatible(left, right) or self.types.types_compatible(right, left))
            )
            valid = numeric or pointer_offset or pointer_difference
        elif operator in ("*", "/", "%"):
            valid = self.types.is_numeric_value(left) and self.types.is_numeric_value(right)
        elif operator in ("==", "!=", "<", ">", "<=", ">="):
            try:
                self.types.comparison_domain(
                    operator, self.types.canonical_type(left), self.types.canonical_type(right)
                )
            except OperatorTypeError as error:
                self.session.error(str(error), expression.line, expression.col)
            return
        else:
            return
        if not valid:
            self.session.error(
                f"Operator '{operator}' is not defined for '{self.types.format_type(left)}' and '{self.types.format_type(right)}'",
                expression.line,
                expression.col,
            )

    def _validate_ternary_expr(self, expression):
        condition_type = self._infer_type(expression.condition)
        if (
            condition_type is not None
            and not self.types.type_contains_params(condition_type, self.storage.active_type_parameters())
            and not self.types.is_scalar_condition_type(condition_type)
        ):
            self.session.error(
                f"Ternary expression requires a scalar condition, got '{self.types.format_type(condition_type)}'",
                expression.condition.line,
                expression.condition.col,
            )
        true_type = self._infer_type(expression.true_expr)
        false_type = self._infer_type(expression.false_expr)
        if (
            true_type
            and false_type
            and (not self._validate_portable_numeric_mix(expression, true_type, false_type, "Ternary expression"))
        ):
            return
        # A Span<T> branch beside a Span<const T> one has no common C type.
        if (
            true_type
            and false_type
            and (
                (
                    not self.types.types_compatible(true_type, false_type)
                    and not self.types.types_compatible(false_type, true_type)
                )
                or (
                    not self._is_span_constructor(expression.true_expr)
                    and not self._is_span_constructor(expression.false_expr)
                    and (
                        self.types.read_only_span_view(true_type, false_type)
                        or self.types.read_only_span_view(false_type, true_type)
                    )
                )
            )
        ):
            self.session.error(
                f"Ternary branches have incompatible types '{self.types.format_source_type(true_type)}' and '{self.types.format_source_type(false_type)}'",
                expression.line,
                expression.col,
            )

    @staticmethod
    def _is_span_constructor(expression) -> bool:
        """A `Span(...)` call, which takes the span type its context expects."""
        return (
            isinstance(expression, CallExpr)
            and isinstance(expression.callee, Identifier)
            and expression.callee.name == "Span"
        )

    def _validate_portable_numeric_mix(self, expression, left, right, context) -> bool:
        left = self.types.canonical_type(left)
        right = self.types.canonical_type(right)
        enum_names = frozenset(self.index.enum_table)
        if not (
            self.types.is_numeric_type(left, enum_names) and self.types.is_numeric_type(right, enum_names)
        ) or self.types.integer_mix_is_portable(left, right):
            return True
        self.session.error(
            f"{context} mixes ABI-dependent integer type '{self.types.format_type(left)}' with '{self.types.format_type(right)}'; cast explicitly to a fixed-width or built-in integer type",
            expression.line,
            expression.col,
        )
        return False

    def _inside_generic_declaration(self) -> bool:
        return bool(
            (self.session.current_class and self.session.current_class.generic_params)
            or (self.session.current_method and self.session.current_method.generic_params)
        )

    def _analyze_binary_tree(self, root: BinaryExpr) -> None:
        # Each iterator retains the right operand's flow frame while its subtree is analyzed.
        frames = [self._binary_operands(root)]
        try:
            while frames:
                operand = next(frames[-1], None)
                if operand is None:
                    frames.pop()
                elif isinstance(operand, BinaryExpr):
                    frames.append(self._binary_operands(operand))
                else:
                    self._analyze_expr(operand)
        finally:
            for frame in reversed(frames):
                frame.close()

    def _binary_operands(self, node: BinaryExpr):
        yield node.left
        if node.op in ("&&", "||"):
            before_right = self.session.nonnull_paths
            seed = self.session.expression_flow_seeds.get(id(node.right), before_right)
            with self.session.nonnull_frame(seed):
                yield node.right
                right_flow = self.session.nonnull_paths
            self.session.replace_nonnull_paths(before_right & right_flow)
        else:
            yield node.right
        self._validate_literal_divisor(node.op, node.right)
        self._validate_binary_expr(node)
        self._infer_type(node)

    def _analyze_expr(self, expr, *, native_callback_write=False):
        if expr is None:
            return
        if isinstance(expr, (IntLiteral, FloatLiteral, StringLiteral, CharLiteral, BoolLiteral, NullLiteral)):
            pass
        elif isinstance(expr, StringConcat):
            self._refuse_unresolved_string_piece(expr)
        elif isinstance(expr, Identifier):
            self.calls.validate_default_macro_context(expr)
            if expr.name in self.index.native_lifetime_operations:
                self.session.error(
                    "Native resource lifetime operations are reserved for managed cleanup", expr.line, expr.col
                )
            self._analyze_identifier_value(expr)
        elif isinstance(expr, SelfExpr):
            self._record_lambda_self(expr)
            self._validate_self(expr)
        elif isinstance(expr, SuperExpr):
            if self.session.analyzing_constructor_default:
                self.session.error(
                    "Constructor defaults cannot reference 'super' before allocation", expr.line, expr.col
                )
            elif not self.session.current_class:
                self.session.error("'super' can only be used inside a class", expr.line, expr.col)
            elif self.session.current_method is not None and self.session.current_method.access == "class":
                self.session.error("'super' cannot be used in a class (static) method", expr.line, expr.col)
            elif not self.session.current_class.parent:
                self.session.error(
                    f"'super' cannot be used in class '{self.session.current_class.name}' which does not extend another class",
                    expr.line,
                    expr.col,
                )
        elif isinstance(expr, GenericTypeRef):
            self._analyze_generic_type_ref(expr)
        elif isinstance(expr, BinaryExpr):
            self._analyze_binary_tree(expr)
        elif isinstance(expr, UnaryExpr):
            self._analyze_expr(expr.operand)
            if isinstance(expr.operand, Identifier):
                sym = self.session.scope.lookup(expr.operand.name)
                if sym is not None and sym.const_generic:
                    if expr.op == "&":
                        self.session.error(
                            f"Cannot take the address of constant generic parameter '{expr.operand.name}'",
                            expr.line,
                            expr.col,
                        )
                    elif expr.op in ("++", "--", "post++", "post--"):
                        self.session.error(
                            f"Cannot assign to constant generic parameter '{expr.operand.name}'",
                            expr.line,
                            expr.col,
                        )
            self._validate_unary_expr(expr)
        elif isinstance(expr, CallExpr):
            if isinstance(expr.callee, Identifier):
                self.calls.validate_default_macro_context(expr.callee)
                self._analyze_identifier_value(expr.callee, direct_callee=True)
            elif isinstance(expr.callee, FieldAccessExpr):
                self._analyze_field_access(expr.callee, call_target=True)
            else:
                self._analyze_expr(expr.callee)
            self._infer_type(expr.callee)
            for argument, expected in self.calls.call_argument_expected_types(expr):
                self.contextualize_ternary_literals(argument, expected)
            for argument in expr.args:
                self._analyze_expr(argument)
            # r13, in btrcc's order: inferred method type arguments, then the
            # arguments themselves, before the call's own type and arity checks.
            self.calls.reject_inferred_flexible_arguments(expr)
            self._reject_flexible_array_arguments(expr.args)
            self._validate_mutex_destroy_receiver(expr)
            if isinstance(expr.callee, Identifier) and expr.callee.name == "free" and len(expr.args) == 1:
                freed = expr.args[0]
                while isinstance(freed, CastExpr):
                    freed = freed.expr
                self.reject_borrowed_owner_mutation(freed, "free", expr.line, expr.col)
            elif (
                isinstance(expr.callee, FieldAccessExpr)
                and expr.callee.field == "free"
                and not expr.args
                and self.types.array_object_element(self.types.canonical_type(self.infer_type(expr.callee.obj)))
                is not None
            ):
                self.reject_borrowed_owner_mutation(expr.callee.obj, "free", expr.line, expr.col)
            self.calls.analyze_call(expr)
        elif isinstance(expr, IndexExpr):
            self._analyze_expr(expr.obj)
            self._analyze_expr(expr.index)
            self._validate_index_expr(expr)
        elif isinstance(expr, FieldAccessExpr):
            self._analyze_field_access(expr, native_callback_write=native_callback_write)
        elif isinstance(expr, AssignExpr):
            if isinstance(expr.target, Identifier):
                sym = self.session.scope.lookup(expr.target.name)
                if sym is not None and sym.const_generic:
                    self.session.error(
                        f"Cannot assign to constant generic parameter '{expr.target.name}'",
                        expr.line,
                        expr.col,
                    )
            with self.session.assignment_target():
                self._analyze_expr(expr.target, native_callback_write=expr.op == "=")
            target_type = self._infer_type(expr.target)
            if target_type is not None:
                self.contextualize_ternary_literals(expr.value, target_type)
            self._analyze_expr(expr.value)
            self._validate_literal_divisor(expr.op, expr.value)
            if isinstance(expr.value, (ListLiteral, MapLiteral, BraceInitializer, TernaryExpr)):
                if target_type:
                    self.calls.apply_initializer_plan(
                        self.aggregates.plan_aggregate_initializer(
                            target_type, expr.value, "Assignment", expr.line, expr.col
                        )
                    )
                    self.calls.apply_initializer_plan(
                        self.aggregates.plan_collection_initializer(
                            target_type, expr.value, "Assignment", expr.line, expr.col
                        )
                    )
            self._validate_assignment(expr)
            self.ownership.validate_opaque_borrow_storage(
                self._infer_type(expr.target), expr.value, "Assignment", expr.line, expr.col
            )
        elif isinstance(expr, CommaExpr):
            # Each operand runs in order; every value but the last is discarded.
            for element in expr.elements:
                self._analyze_expr(element)
                self.aggregates.reject_thread_observation(element)
        elif isinstance(expr, TernaryExpr):
            self._analyze_expr(expr.condition)
            self.aggregates.reject_thread_observation(expr.condition)
            before_branches = set(self.session.nonnull_paths)
            true_seed = self.session.expression_flow_seeds.get(id(expr.true_expr), frozenset(before_branches))
            with self.session.nonnull_frame(true_seed):
                self._analyze_expr(expr.true_expr)
                true_flow = set(self.session.nonnull_paths)
            false_seed = self.session.expression_flow_seeds.get(id(expr.false_expr), frozenset(before_branches))
            with self.session.nonnull_frame(false_seed):
                self._analyze_expr(expr.false_expr)
                false_flow = set(self.session.nonnull_paths)
            self.session.replace_nonnull_paths(true_flow & false_flow)
            self.contextualize_ternary_literals(expr)
            self._validate_ternary_expr(expr)
            self._reject_flexible_array_operand(expr, "Conditional expression")
        elif isinstance(expr, CastExpr):
            expr.target_type = self.types.upgrade_class_type(expr.target_type)
            self.types.validate_type_name_storage(expr.target_type)
            self.generics.collect_type_instances(expr.target_type)
            self._analyze_expr(expr.expr)
            self._validate_cast_expr(expr)
        elif isinstance(expr, SizeofExpr):
            value = self.sizeof_value_operand(expr)
            if value is not None:
                self._refuse_captured_array_sizeof(value)
                self._analyze_expr(value)
            else:
                if isinstance(expr.operand, SizeofType):
                    self.types.validate_type_name_storage(expr.operand.type)
                    self.generics.collect_type_instances(expr.operand.type)
                    bare_name = TypeIdentity.ordinary_identifier(expr.operand.type)
                    if (
                        bare_name is not None
                        and bare_name != self.session.initializing_variable
                        and not self.types.is_known_declaration_type(
                            expr.operand.type, self.storage.active_type_parameters()
                        )
                        and not self.index.source_macros.declared(bare_name)
                        and not self.calls.generated_symbols.has_unmodeled_include()
                        and not self.calls.generated_symbols.foreign_constant(bare_name, False)
                    ):
                        self.session.error(
                            f"Unknown type or identifier '{bare_name}' in sizeof",
                            expr.operand.type.line or expr.line,
                            expr.operand.type.col or expr.col,
                        )
                elif isinstance(expr.operand, SizeofExprOp):
                    self._analyze_expr(expr.operand.expr)
                self.aggregates.validate_sizeof_operand(expr)
        elif isinstance(expr, ListLiteral):
            for el in expr.elements:
                self._analyze_expr(el)
                self.aggregates.reject_thread_value_escape(el, "embedded in aggregate values")
                self._reject_flexible_array_operand(el, "List literal element")
            self._record_inferred_literal(expr)
            inferred_literal = self._infer_type(expr)
            if expr.elements:
                if (
                    id(expr) not in self.session.contextual_literal_ids
                    and inferred_literal is not None
                    and len(inferred_literal.generic_args) == 1
                ):
                    pending = {id(m[0]) for m in self.session.inferred_literal_mismatches}
                    if not any(id(el) in pending for el in expr.elements):
                        for el in expr.elements:
                            if self.types.is_empty_contextual_literal(el):
                                self.calls.contextualize_empty_collection(inferred_literal.generic_args[0], el)
                self.generics.record_class_method_use(inferred_literal, "push")
        elif isinstance(expr, MapLiteral):
            for entry in expr.entries:
                self._analyze_expr(entry.key)
                self._analyze_expr(entry.value)
                self.aggregates.reject_thread_value_escape(entry.key, "embedded in aggregate values")
                self.aggregates.reject_thread_value_escape(entry.value, "embedded in aggregate values")
                self._reject_flexible_array_operand(entry.key, "Map literal key")
                self._reject_flexible_array_operand(entry.value, "Map literal value")
            self._record_inferred_literal(expr)
            inferred_literal = self._infer_type(expr)
            if expr.entries:
                if (
                    id(expr) not in self.session.contextual_literal_ids
                    and inferred_literal is not None
                    and len(inferred_literal.generic_args) == 2
                ):
                    pending = {id(m[0]) for m in self.session.inferred_literal_mismatches}
                    parts = [p for e in expr.entries for p in (e.key, e.value)]
                    if not any(id(p) in pending for p in parts):
                        for entry in expr.entries:
                            if self.types.is_empty_contextual_literal(entry.key):
                                self.calls.contextualize_empty_collection(inferred_literal.generic_args[0], entry.key)
                            if self.types.is_empty_contextual_literal(entry.value):
                                self.calls.contextualize_empty_collection(inferred_literal.generic_args[1], entry.value)
                self.generics.record_class_method_use(inferred_literal, "put")
        elif isinstance(expr, FStringLiteral):
            for part in expr.parts:
                if isinstance(part, FStringExpr):
                    self._analyze_expr(part.expression)
                    self.aggregates.reject_thread_value_escape(part.expression, "formatted as values")
                    self._reject_flexible_array_operand(part.expression, "Formatted value")
                    part_type = self._infer_type(part.expression)
                    self.types.validate_formatted_value(part_type, part.expression.line, part.expression.col)
                    if self.types.has_scalar_to_string(part_type):
                        self.generics.record_class_method_use(part_type, "toString")
        elif isinstance(expr, TupleLiteral):
            for el in expr.elements:
                self._analyze_expr(el)
                self.aggregates.reject_thread_value_escape(el, "embedded in aggregate values")
            elem_types = []
            for el in expr.elements:
                t = self._infer_type(el)
                elem_types.append(t if t else TypeExpr(base="int"))
            tuple_type = TypeExpr(base="Tuple", generic_args=elem_types)
            self.aggregates.reject_flexible_array_value(tuple_type, "Tuple literal", expr.line, expr.col)
            self.generics.collect_type_instances(tuple_type)
        elif isinstance(expr, LambdaExpr):
            if id(expr) not in self.session.lambda_body_facts:
                self.session.error("Lambda body was not prepared by statement analysis", expr.line, expr.col)
            self._reject_flexible_array_lambda(expr)
        elif isinstance(expr, NewExpr):
            self.types.validate_tag_keyword(expr.type, expr.line, expr.col)
            self.types.validate_type_name_storage(expr.type)
            # A re-analysed tree already carries the implicit class pointer.
            written_depth = expr.type.pointer_depth - int(getattr(expr.type, "auto_upgraded", False))
            if written_depth or expr.type.is_array or expr.type.is_nullable:
                self.session.error(
                    f"new requires an unqualified class type, got '{self.types.format_type(expr.type)}'",
                    expr.line,
                    expr.col,
                )
            elif (
                expr.type.base != "Mutex"
                and expr.type.base not in _MANAGED_COLLECTION_BASES
                and expr.type.base not in self.index.class_table
            ):
                # The collections are stdlib classes; a real compile has already
                # rejected one used without its import.
                self.session.error(
                    f"new requires a class type, got '{self.types.format_type(expr.type)}'", expr.line, expr.col
                )
            expr.type = self.types.upgrade_class_type(expr.type)
            self.generics.collect_type_instances(expr.type)
            for arg in expr.args:
                self._analyze_expr(arg)
                self.aggregates.reject_thread_value_escape(arg, "passed as arguments")
            self._reject_flexible_array_arguments(expr.args)
            for index, argument in enumerate(expr.type.generic_args):
                self.aggregates.reject_flexible_array_value(
                    argument, f"Generic argument {index + 1} of new expression", expr.line, expr.col
                )
            if expr.type.base == "Mutex":
                if any(expr.arg_names or []):
                    self.session.error("'new Mutex<T>()' does not accept named arguments", expr.line, expr.col)
                if len(expr.args) != 1:
                    self.session.error("'new Mutex<T>()' expects exactly 1 argument", expr.line, expr.col)
                elif expr.type.generic_args:
                    actual = self._infer_type(expr.args[0])
                    expected = expr.type.generic_args[0]
                    self.calls.validate_managed_string_source(
                        expected, expr.args[0], "Mutex initializer", expr.line, expr.col
                    )
                    self.storage.validate_mutex_volatile_initializer(expected, expr)
                    if actual and (not self.types.types_compatible(expected, actual)):
                        self.session.error(
                            f"Mutex initializer expects '{self.types.format_type(expected)}' but got '{self.types.format_type(actual)}'",
                            expr.line,
                            expr.col,
                        )
            if expr.type.base in self.index.class_table:
                cls = self.index.class_table[expr.type.base]
                if cls.is_abstract:
                    self.session.error(f"Cannot instantiate abstract class '{cls.name}'", expr.line, expr.col)
                if cls.is_aspect:
                    self.session.error(
                        f"@aspect class '{cls.name}' cannot be instantiated at runtime", expr.line, expr.col
                    )
                substitutions = dict(zip(cls.generic_params, expr.type.generic_args))
                self.calls.validate_constructor_args(cls, expr.args, expr.arg_names, expr.line, expr.col, substitutions)
                if cls.name == "CallbackRegistration":
                    self.calls.validate_direct_realtime_callback(cls, expr, "invoke")
                elif cls.name == "RealtimeAudioProgram":
                    self.calls.validate_direct_realtime_callback(cls, expr, "process")
        elif isinstance(expr, SpawnExpr):
            if isinstance(expr.fn, LambdaExpr):
                self.session.spawned_lambda_ids.add(id(expr.fn))
            self._analyze_expr(expr.fn)
            self._validate_spawn_expr(expr)
            ret_type = self._infer_spawn_return_type(expr.fn)
            thread_type = TypeExpr(base="Thread", generic_args=[ret_type])
            self.generics.collect_type_instances(thread_type)
        elif isinstance(expr, BraceInitializer):
            self._analyze_designator_indexes(expr)
            for el in expr.elements:
                self._analyze_expr(el)
                self.aggregates.reject_thread_value_escape(el, "embedded in aggregate values")
        inferred = self._infer_type(expr)
        if inferred:
            self.session.record_node_type(expr, inferred)
        self._reject_nonescaping_construction(expr, inferred)

    def _analyze_designator_indexes(self, initializer: BraceInitializer) -> None:
        for designation in initializer.entries:
            for part in designation.parts:
                if not isinstance(part, IndexDesignator):
                    continue
                self._analyze_expr(part.index)
                constant, value = self.integer_constant_expression(part.index)
                if not constant:
                    self.session.error(
                        "Array designator index must be an integer constant expression", part.line, part.col
                    )
                elif value is None:
                    self.session.error(
                        "Array designator index is a constant expression btrc cannot evaluate; write its integer value",
                        part.line,
                        part.col,
                    )
                else:
                    self.session.designator_index_values[id(part)] = value

    def _reject_nonescaping_construction(self, expr, inferred) -> None:
        """A constructed class instance may not hold a nonescaping rich enum."""
        construction = isinstance(expr, NewExpr) or (
            isinstance(expr, CallExpr)
            and isinstance(expr.callee, Identifier)
            and self.session.scope.lookup(expr.callee.name) is None
            and expr.callee.name in self.index.class_table
        )
        constructed = self.types.canonical_type(inferred) if construction else None
        if constructed is None or self.types.nonescaping_rich_enum(constructed) is not None:
            return
        contained = self.types.contains_nonescaping_rich_enum(constructed)
        if contained is not None:
            self.session.error(
                f"Constructed '{constructed.base}' cannot contain nonescaping rich enum '{contained}' "
                "in aggregate or managed storage",
                expr.line,
                expr.col,
            )
            return
        if self.types.nonescaping_struct(constructed) is None:
            contained_struct = self.types.contains_nonescaping_struct(constructed)
            if contained_struct is not None:
                self.session.error(
                    f"Constructed '{constructed.base}' cannot contain nonescaping struct '{contained_struct}' "
                    "in aggregate or managed storage",
                    expr.line,
                    expr.col,
                )

    def sizeof_value_operand(self, expression) -> Identifier | None:
        """The object a ``sizeof(name)`` operand names when ``name`` is a binding in scope."""
        operand = expression.operand
        if not isinstance(operand, SizeofType):
            return None
        name = TypeIdentity.ordinary_identifier(operand.type)
        symbol = None if name is None else self.session.scope.lookup(name)
        if symbol is None:
            if (
                name is not None
                and name in self.index.enum_member_owners
                and name not in self.storage.active_type_parameters()
                and not self.index.declares_type_name(name)
            ):
                return Identifier(name=name, line=operand.type.line, col=operand.type.col)
            return None
        # A local binding hides any type of that name, as in C; a global does
        # not hide a type parameter or a declared type (Map's sizeof(K) beside
        # a user's global K measures the type).
        if symbol is self.session.global_scope.lookup(name) and (
            name in self.storage.active_type_parameters() or self.index.declares_type_name(name)
        ):
            return None
        return Identifier(name=name, line=operand.type.line, col=operand.type.col)

    def _refuse_captured_array_sizeof(self, value) -> None:
        """A lambda captures an array as a pointer, so sizeof would measure the pointer."""
        symbol = self.session.scope.lookup(value.name)
        captured = symbol is not None and (
            symbol.kind == "capture"
            or any(outer.get(value.name) is symbol for outer, _captures in self.session.lambda_capture_contexts)
        )
        if captured and symbol.type is not None and symbol.type.is_array:
            self.session.error(
                f"sizeof cannot measure array '{value.name}' inside a lambda, which captures it as a pointer; "
                "measure it outside the lambda",
                value.line,
                value.col,
            )

    def _validate_index_expr(self, expression):
        object_type = self.types.canonical_type(self._infer_type(expression.obj))
        index_type = self._infer_type(expression.index)
        if object_type is None:
            return
        if object_type.base == "Tuple" and not object_type.is_array and object_type.pointer_depth == 0:
            self.session.error(
                "Tuple values are not dynamically indexable; use ._N fields", expression.line, expression.col
            )
            return
        if self.gpu.values.index_type(object_type) is not None:
            if index_type and not self.types.is_integral_value(index_type):
                self.session.error(
                    "Index expression must have an integral type", expression.index.line, expression.index.col
                )
            return
        expected_index = None
        # An array of collections indexes its storage, not a collection.
        collection = not object_type.is_array
        if collection and object_type.base == "Map" and len(object_type.generic_args) == 2:
            expected_index = object_type.generic_args[0]
        protocol = (
            self.types.resolve_index_protocol(object_type, active_type_params=self.storage.active_type_parameters())
            if collection
            else None
        )
        if expected_index is None and protocol is not None:
            assigning = self.session.analyzing_assignment_target
            method = None if assigning else protocol.getter
            if method is not None:
                expected_index = method.params[0].type
                if object_type.generic_args:
                    substitutions = protocol.substitutions(object_type)
                    expected_index = self.types.substitute_type(expected_index, substitutions)
            if not assigning and protocol.getter is None:
                self.session.error(
                    f"Type '{self.types.format_type(object_type)}' has no indexed getter; indexing requires an instance get(index) method",
                    expression.line,
                    expression.col,
                )
            elif not assigning:
                self._validate_indexed_method_access(protocol, protocol.getter, expression.line, expression.col)
        integral_index = (
            object_type.base in ("string", "Vector", "List", "Array")
            or self.storage.is_raw_pointer_value(object_type)
            or object_type.is_array
        )
        if expected_index is not None and index_type:
            if not self.types.types_compatible(expected_index, index_type):
                self.session.error(
                    f"Index expression expects '{self.types.format_type(expected_index)}' but got '{self.types.format_type(index_type)}'",
                    expression.index.line,
                    expression.index.col,
                )
        elif integral_index and index_type and (not self.types.is_integral_value(index_type)):
            self.session.error(
                "Index expression must have an integral type", expression.index.line, expression.index.col
            )
        indexable = expected_index is not None or integral_index or protocol is not None
        if not indexable:
            if object_type.base in self.index.class_table:
                self.session.error(
                    f"Type '{self.types.format_type(object_type)}' has no indexed getter; indexing requires an instance get(index) method",
                    expression.line,
                    expression.col,
                )
            else:
                self.session.error(
                    f"Type '{self.types.format_type(object_type)}' is not indexable", expression.line, expression.col
                )

    def _record_lambda_identifier(self, expression):
        if not self.session.lambda_capture_contexts:
            return
        symbol = self.session.scope.lookup(expression.name)
        if symbol is None:
            return
        for outer_symbols, captures in self.session.lambda_capture_contexts:
            if outer_symbols.get(expression.name) is symbol:
                if symbol.type is not None and symbol.type.is_register:
                    self.session.error(
                        f"Cannot capture register object '{expression.name}'", expression.line, expression.col
                    )
                    return
                captures[expression.name] = symbol.type
        current_outer, _current_captures = self.session.lambda_capture_contexts[-1]
        if current_outer.get(expression.name) is symbol:
            self.session.scope.define(expression.name, dataclasses.replace(symbol, kind="capture", owned_storage=False))

    def _record_lambda_self(self, expression):
        if not self.session.lambda_capture_contexts:
            return
        symbol = self.session.scope.lookup("self")
        if symbol is None:
            return
        for outer_symbols, captures in self.session.lambda_capture_contexts:
            if outer_symbols.get("self") is symbol:
                captures["self"] = symbol.type
        current_outer, _current_captures = self.session.lambda_capture_contexts[-1]
        if current_outer.get("self") is symbol:
            self.session.scope.define("self", dataclasses.replace(symbol, kind="capture", owned_storage=False))

    def _infer_spawn_return_type(self, fn_expr) -> TypeExpr:
        """Infer the return type of a spawned callable (usually a lambda)."""
        if isinstance(fn_expr, LambdaExpr):
            if fn_expr.return_type:
                return fn_expr.return_type
            return self._infer_lambda_return(fn_expr)
        fn_type = self.types.canonical_type(self._infer_type(fn_expr))
        if fn_type and fn_type.base in {"__fn_ptr", "__realtime_fn_ptr"} and fn_type.generic_args:
            return fn_type.generic_args[0]
        return TypeExpr(base="void")

    def _infer_lambda_return(self, expr) -> TypeExpr:
        """Infer the return type of a lambda from its body."""
        inferred, _ = self.infer_lambda_return_details(expr)
        return inferred

    def infer_lambda_return_details(self, expr):
        if isinstance(expr.body, LambdaExprBody):
            inferred = self._infer_type(expr.body.expression)
            return (inferred or TypeExpr(base="void"), [])
        return_types = []
        self._collect_lambda_return_types(expr.body, return_types)
        if not return_types:
            return (TypeExpr(base="void"), [])
        inferred = return_types[0]
        conflicts = [
            actual
            for actual in return_types[1:]
            if not self.types.types_compatible(inferred, actual) and (not self.types.types_compatible(actual, inferred))
        ]
        return (inferred, conflicts)

    def _collect_lambda_return_types(self, node, result):
        if node is None:
            return
        if isinstance(node, ReturnStmt):
            result.append(
                self._infer_type(node.value) or TypeExpr(base="void")
                if node.value is not None
                else TypeExpr(base="void")
            )
            return
        if isinstance(node, LambdaExpr):
            return
        if not dataclasses.is_dataclass(node):
            return
        for field in dataclasses.fields(node):
            child = getattr(node, field.name, None)
            if isinstance(child, (list, tuple)):
                for item in child:
                    self._collect_lambda_return_types(item, result)
            else:
                self._collect_lambda_return_types(child, result)

    def _analyze_field_access(self, expr, *, call_target=False, native_callback_write=False):
        if isinstance(expr.obj, Identifier) and expr.obj.name == "MemoryOrder":
            if expr.field not in {"RELAXED", "ACQUIRE", "RELEASE", "ACQ_REL", "SEQ_CST"}:
                self.session.error(f"MemoryOrder has no member '{expr.field}'", expr.line, expr.col)
            return
        if isinstance(expr.obj, Identifier):
            self._analyze_identifier_value(expr.obj, qualification_receiver=True)
        else:
            self._analyze_expr(expr.obj)
        obj_type = self._infer_type(expr.obj)
        canonical = self.types.canonical_type(obj_type)
        structure = (
            self.index.struct_table.get(self.types.record_tag_name(canonical.base))
            if (canonical and not self.types.is_active_type_parameter(canonical))
            else None
        )
        origin = getattr(structure, "source_file", None)
        if (
            not native_callback_write
            and isinstance(origin, NativeHeaderSource)
            and expr.field in origin.field_contracts
        ):
            self.session.error(
                "Reading a native callback field with non-null parameters requires a checked callback adapter",
                expr.line,
                expr.col,
            )
        if (
            isinstance(expr.obj, Identifier)
            and self.session.scope.lookup(expr.obj.name) is None
            and (expr.obj.name in self.index.rich_enum_table)
        ):
            declaration = self.index.rich_enum_table[expr.obj.name]
            if not call_target and (not any(variant.name == expr.field for variant in declaration.variants)):
                self.session.error(f"Rich enum '{declaration.name}' has no variant '{expr.field}'", expr.line, expr.col)
            return
        if isinstance(expr.obj, GenericTypeRef):
            self._analyze_expr(expr.obj)
            cls = self.index.class_table.get(expr.obj.type.base)
            if cls is not None and cls.generic_params and len(expr.obj.type.generic_args) == len(cls.generic_params):
                self._validate_static_member_access(expr, cls, call_target=call_target, owner_type=expr.obj.type)
            return
        if (
            isinstance(expr.obj, Identifier)
            and self.session.scope.lookup(expr.obj.name) is None
            and (expr.obj.name in self.index.class_table)
        ):
            cls = self.index.class_table[expr.obj.name]
            if cls.generic_params:
                self.session.error(
                    f"Generic class '{cls.name}' requires type arguments to access static member '{expr.field}'",
                    expr.line,
                    expr.col,
                )
                return
            self._validate_static_member_access(expr, cls, call_target=call_target, owner_type=TypeExpr(base=cls.name))
            return
        if (
            obj_type
            and getattr(obj_type, "is_nullable", False)
            and (not getattr(expr, "optional", False))
            and id(expr.obj) not in self.session.known_nonnull_expression_ids
        ):
            msg = f"Non-optional access '.{expr.field}' on nullable type '{obj_type.base}?' — use '?.{expr.field}' or check for null"
            if getattr(self.session, "warn_nullable", False):
                self.session.warning(msg, expr.line, expr.col)
            else:
                self.session.error(msg, expr.line, expr.col)
        canonical_obj = self.types.canonical_type(obj_type)
        if canonical_obj is not None and canonical_obj.is_array and canonical_obj.base != "Tuple":
            arrow_record = (
                expr.arrow
                and canonical_obj.pointer_depth == 0
                and (
                    (
                        not self.types.is_active_type_parameter(canonical_obj)
                        and self.types.record_tag_name(canonical_obj.base) in self.index.struct_table
                    )
                    or canonical_obj.base in self.index.class_table
                    or canonical_obj.base in self.index.interface_table
                    or canonical_obj.base.startswith(("struct ", "union "))
                )
            )
            if not arrow_record:
                self.session.error(
                    f"'{self.types.format_type(canonical_obj)}' has no member '{expr.field}'", expr.line, expr.col
                )
                return
        if obj_type and obj_type.base == "Thread":
            valid = {"join"}
            if expr.field not in valid:
                self.session.error(f"Thread<T> has no method '{expr.field}'", expr.line, expr.col)
            return
        if obj_type and obj_type.base == "Mutex":
            valid = {"get", "set", "destroy"}
            if expr.field not in valid:
                self.session.error(f"Mutex<T> has no method '{expr.field}'", expr.line, expr.col)
            return
        if obj_type and obj_type.base == "Atomic":
            if expr.field not in {
                "init",
                "load",
                "store",
                "exchange",
                "fetchAdd",
                "fetchSub",
                "fetchAnd",
                "fetchOr",
                "fetchXor",
                "compareExchangeStrong",
            }:
                self.session.error(f"Atomic<T> has no method '{expr.field}'", expr.line, expr.col)
            return
        if obj_type and obj_type.base == "Span":
            if expr.field not in {"length", "isEmpty", "isValid", "tryGet", "trySet"}:
                self.session.error(f"Span<T> has no method '{expr.field}'", expr.line, expr.col)
            return
        if obj_type and obj_type.base in self.index.rich_enum_table:
            if expr.field not in {"tag", "data"} and (not (call_target and expr.field == "toString")):
                self.session.error(f"Rich enum '{obj_type.base}' has no field '{expr.field}'", expr.line, expr.col)
            return
        if obj_type and (self.gpu.values.value_type(obj_type) is not None or self.gpu.values.is_storage(obj_type)):
            if call_target or self.gpu.values.member(obj_type, expr.field) is None:
                self.session.error(
                    f"'{self.types.format_type(obj_type)}' has no member '{expr.field}'", expr.line, expr.col
                )
            return
        if canonical_obj and self.types.is_scalar_string_value(canonical_obj):
            if not call_target and expr.field != "length":
                self.session.error(
                    f"Type 'string' has no field '{expr.field}'; use a string method call", expr.line, expr.col
                )
            return
        if obj_type and self.aggregates.validate_tuple_field_access(expr, obj_type):
            return
        if obj_type and self.aggregates.validate_struct_field_access(expr, obj_type):
            return
        if obj_type and obj_type.base in self.index.interface_table:
            interface = self.index.interface_table[obj_type.base]
            if expr.field not in interface.methods:
                self.session.error(f"Interface '{interface.name}' has no method '{expr.field}'", expr.line, expr.col)
            elif not call_target:
                self.session.error(
                    "Interface methods require a receiver-bound call; capture the receiver in a closure",
                    expr.line,
                    expr.col,
                )
            return
        if obj_type and obj_type.base in self.index.class_table:
            cls = self.index.class_table[obj_type.base]
            if expr.field in cls.static_properties:
                self.session.error(
                    f"Class property '{expr.field}' must be accessed on '{cls.name}', not on an instance",
                    expr.line,
                    expr.col,
                )
                return
            if expr.field in cls.properties:
                prop = cls.properties[expr.field]
                accessor = "set" if self.session.analyzing_assignment_target else "get"
                self.generics.record_class_callable_use(obj_type, accessor, expr.field)
                if prop.access == "private":
                    owner = cls.property_owners.get(expr.field, cls.name)
                    if not self._can_access_private(owner):
                        self.session.error(
                            f"Cannot access private property '{expr.field}' of class '{owner}'", expr.line, expr.col
                        )
                if not self.session.analyzing_assignment_target and (not prop.has_getter):
                    self.session.error(f"Property '{expr.field}' has no getter", expr.line, expr.col)
                return
            if call_target and expr.field in cls.methods and not cls.methods[expr.field].is_constructor:
                method = cls.methods[expr.field]
                if method.access == "class":
                    self.session.error(
                        f"Class method '{expr.field}' must be accessed on '{cls.name}', not on an instance",
                        expr.line,
                        expr.col,
                    )
                if method.access == "private":
                    owner = cls.method_owners.get(expr.field, cls.name)
                    if not self._can_access_private(owner):
                        self.session.error(
                            f"Cannot access private method '{expr.field}' of class '{owner}'", expr.line, expr.col
                        )
            elif expr.field in cls.fields:
                field_decl = cls.fields[expr.field]
                if field_decl.access == "private":
                    owner = cls.field_owners.get(expr.field, cls.name)
                    if not self._can_access_private(owner):
                        self.session.error(
                            f"Cannot access private field '{expr.field}' of class '{owner}'", expr.line, expr.col
                        )
            elif expr.field in cls.methods and not cls.methods[expr.field].is_constructor:
                method = cls.methods[expr.field]
                if method.access == "class":
                    self.session.error(
                        f"Class method '{expr.field}' must be accessed on '{cls.name}', not on an instance",
                        expr.line,
                        expr.col,
                    )
                if method.access == "private":
                    owner = cls.method_owners.get(expr.field, cls.name)
                    if not self._can_access_private(owner):
                        self.session.error(
                            f"Cannot access private method '{expr.field}' of class '{owner}'", expr.line, expr.col
                        )
            elif (
                not call_target
                and expr.field == "length"
                and canonical_obj is not None
                and (not canonical_obj.is_array)
                and canonical_obj.pointer_depth <= 1
                and cls.fields.get("len") is not None
                and (
                    (
                        canonical_obj.base in {"Array", "List", "Map", "Set", "Vector"}
                        and bool(canonical_obj.generic_args)
                    )
                    or (canonical_obj.base in {"Bytes", "StringBuilder"} and (not canonical_obj.generic_args))
                )
            ):
                return
            else:
                self.session.error(f"Class '{cls.name}' has no field or method '{expr.field}'", expr.line, expr.col)

    def _analyze_generic_type_ref(self, expr: GenericTypeRef) -> None:
        expr.type = self.types.upgrade_class_type(expr.type)
        self.types.validate_type_name_storage(expr.type)
        cls = self.index.class_table.get(expr.type.base)
        if cls is None:
            self.session.error(f"Unknown generic class '{expr.type.base}'", expr.line, expr.col)
            return
        if not cls.generic_params:
            self.session.error(f"Class '{cls.name}' is not generic and takes no generic arguments", expr.line, expr.col)
            return
        self.types.validate_declared_type(
            expr.type,
            f"Generic class reference '{cls.name}'",
            expr.line,
            expr.col,
            active_type_params=self.storage.active_type_parameters(),
        )
        for index, argument in enumerate(expr.type.generic_args):
            self.aggregates.reject_flexible_array_value(
                argument, f"Generic argument {index + 1} of '{cls.name}'", expr.line, expr.col
            )
        self.generics.collect_type_instances(expr.type)

    def _validate_static_member_access(self, expression, class_info, *, call_target=False, owner_type=None) -> None:
        name = expression.field
        member = class_info.static_fields.get(name)
        if member is not None:
            self._validate_private_member_access(
                member, class_info.field_owners.get(name, class_info.name), "field", name, expression
            )
            return
        prop = class_info.static_properties.get(name)
        if prop is not None:
            self._validate_private_member_access(
                prop, class_info.property_owners.get(name, class_info.name), "property", name, expression
            )
            accessor = "set" if self.session.analyzing_assignment_target else "get"
            self.generics.record_class_callable_use(owner_type, accessor, name)
            if not self.session.analyzing_assignment_target and (not prop.has_getter):
                self.session.error(f"Property '{name}' has no getter", expression.line, expression.col)
            return
        method = class_info.methods.get(name)
        if method is not None and not method.is_constructor:
            if method.access != "class":
                self.session.error(
                    f"Method '{name}' is not a class method, cannot access it statically",
                    expression.line,
                    expression.col,
                )
                return
            self._validate_private_member_access(
                method, class_info.method_owners.get(name, class_info.name), "method", name, expression
            )
            if not call_target:
                if method.generic_params:
                    self.session.error(
                        f"Generic static method '{class_info.name}.{name}' cannot be used as a value without a call",
                        expression.line,
                        expression.col,
                    )
                else:
                    self.generics.record_class_method_use(owner_type, name)
            return
        if name in class_info.fields or name in class_info.properties:
            self.session.error(
                f"Instance member '{name}' cannot be accessed on class '{class_info.name}'",
                expression.line,
                expression.col,
            )
            return
        self.session.error(
            f"Class '{class_info.name}' has no static field or method '{name}'", expression.line, expression.col
        )

    def _can_access_private(self, owner: str) -> bool:
        current = self.session.current_class.name if self.session.current_class is not None else None
        return self.index.can_access_private(current, owner)

    def _validate_private_member_access(self, member, owner, kind, name, expression):
        if (member.access == "private" or member.is_private_static) and not self._can_access_private(owner):
            self.session.error(
                f"Cannot access private {kind} '{name}' of class '{owner}'", expression.line, expression.col
            )

    def _validate_self(self, expr):
        if self.session.analyzing_constructor_default:
            self.session.error("Constructor defaults cannot reference 'self' before allocation", expr.line, expr.col)
        elif self.session.current_class is None:
            self.session.error("'self' used outside of a class", expr.line, expr.col)
        elif self.session.current_method is None:
            self.session.error("'self' used outside of a method", expr.line, expr.col)
        elif self.session.current_method.access == "class":
            self.session.error("'self' cannot be used in a class (static) method", expr.line, expr.col)


__all__ = ["ExpressionAnalyzer", "ExpressionValuePlan"]
