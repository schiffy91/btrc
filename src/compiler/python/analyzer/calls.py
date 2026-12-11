"""Call binding, callable values, signatures, and hosted calls."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from src.compiler.python.abi.declarations import DEALLOC_FREE, RETURN_ALIAS, RETURN_FRESH, RETURN_INDEPENDENT
from src.compiler.python.abi.hosted import HOSTED_ABI
from src.compiler.python.analyzer.aggregates import (
    InitializerArrayFieldCheck,
    InitializerCompatibilityCheck,
    InitializerPlan,
    InitializerStringConversionCheck,
    InitializerTypeContext,
    InitializerValueCheck,
)
from src.compiler.python.analyzer.generics import GenericMethodInferencePlan
from src.compiler.python.analyzer.gpu import GpuCallTypes, GpuTypedCalls
from src.compiler.python.analyzer.ownership import ConsumptionArgumentPlan
from src.compiler.python.analyzer.program import DeclarationIndex
from src.compiler.python.analyzer.types import (
    C_POINTER_CALL_RESULTS,
    C_SCALAR_CALL_RESULTS,
    GENERIC_COMPARISON_INTRINSICS,
    GENERIC_INTRINSICS,
    STRING_METHODS,
    OperatorTypeError,
    TypeSystem,
)
from src.compiler.python.frontend.native.models import NativeHeaderSource
from src.compiler.python.syntax.ast.generated import (
    BraceInitializer,
    CallExpr,
    CastExpr,
    FieldAccessExpr,
    GenericTypeRef,
    Identifier,
    LambdaExpr,
    ListLiteral,
    MapLiteral,
    SuperExpr,
    TernaryExpr,
    TypeExpr,
)

if TYPE_CHECKING:
    from src.compiler.python.analyzer.aggregates import AggregateAnalyzer
    from src.compiler.python.analyzer.generated_symbols import GeneratedSymbolRegistry
    from src.compiler.python.analyzer.generics import GenericAnalyzer
    from src.compiler.python.analyzer.gpu import GpuAnalyzer
    from src.compiler.python.analyzer.macros import SourceMacroAnalyzer
    from src.compiler.python.analyzer.ownership import OwnershipAnalyzer
    from src.compiler.python.analyzer.program import AnalysisSession
    from src.compiler.python.analyzer.storage import StorageModel


_CONTEXT_SENSITIVE_PREDEFINED = frozenset({"__func__", "__LINE__", "__FILE__"})
_MEMORY_ORDERS = frozenset({"RELAXED", "ACQUIRE", "RELEASE", "ACQ_REL", "SEQ_CST"})
_ATOMIC_METHODS = frozenset(
    {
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
    }
)
_ATOMIC_ORDER_DOMAINS = {
    "load": frozenset({"RELAXED", "ACQUIRE", "SEQ_CST"}),
    "store": frozenset({"RELAXED", "RELEASE", "SEQ_CST"}),
}
_CAS_FAILURE_ORDERS = {
    "RELAXED": frozenset({"RELAXED"}),
    "ACQUIRE": frozenset({"RELAXED", "ACQUIRE"}),
    "RELEASE": frozenset({"RELAXED"}),
    "ACQ_REL": frozenset({"RELAXED", "ACQUIRE"}),
    "SEQ_CST": frozenset({"RELAXED", "ACQUIRE", "SEQ_CST"}),
}


class CallAnalyzer:
    """Call binding, callable values, signatures, and hosted calls."""

    def __init__(
        self,
        session: AnalysisSession,
        index: DeclarationIndex,
        types: TypeSystem,
        aggregates: AggregateAnalyzer,
        storage: StorageModel,
        ownership: OwnershipAnalyzer,
        gpu: GpuAnalyzer,
        macros: SourceMacroAnalyzer,
        generics: GenericAnalyzer,
        generated_symbols: GeneratedSymbolRegistry,
    ) -> None:
        self.session = session
        self.index = index
        self.aggregates = aggregates
        self.generics = generics
        self.generated_symbols = generated_symbols
        self.gpu = gpu
        self.macros = macros
        self.ownership = ownership
        self.storage = storage
        self.types = types

    def apply_initializer_plan(self, plan: InitializerPlan) -> bool:
        """Apply an initializer shape plan through the active semantic policies."""
        for step in plan.steps:
            if isinstance(step, InitializerValueCheck):
                self.validate_managed_string_source(step.expected, step.value, step.subject, step.line, step.col)
                self.ownership.validate_opaque_borrow_storage(
                    step.expected, step.value, step.subject, step.line, step.col
                )
                self.storage.validate_volatile_reference_conversion(
                    step.expected, step.value, step.subject, step.line, step.col
                )
                if step.validate_fixed_array:
                    self.aggregates.validate_fixed_array_initializer(
                        step.expected, step.value, step.subject, step.line, step.col
                    )
                    self.aggregates.validate_char_array_initializer(
                        step.expected, step.value, self.aggregates.recorded_array_bound(step.expected)
                    )
                if step.contextualize_constructor:
                    self.contextualize_generic_constructor(step.expected, step.value)
            elif isinstance(step, InitializerArrayFieldCheck):
                self.aggregates.validate_pointer_backed_array_field_initializer(
                    step.field, step.value, step.subject, step.line, step.col
                )
            elif isinstance(step, InitializerStringConversionCheck):
                if self.types.requires_string_conversion(step.expected, self.type_of(step.value)):
                    self.session.error(step.message, step.line, step.col)
            elif isinstance(step, InitializerCompatibilityCheck):
                actual = self.type_of(step.value)
                if actual is None:
                    continue
                if step.reject_void and self.types.is_void_value(actual):
                    self.session.error(
                        f"{step.subject} cannot be initialized from a void expression", step.line, step.col
                    )
                elif self.aggregates.char_array_string_initializer(step.expected, step.value):
                    continue
                elif not self.types.types_compatible(step.expected, actual):
                    suffix = " elements" if step.element else ""
                    self.session.error(
                        f"{step.subject} expects '{self.types.format_type(step.expected)}'{suffix} but got '{self.types.format_type(actual)}'",
                        step.line,
                        step.col,
                    )
            elif isinstance(step, InitializerTypeContext):
                self.session.record_node_type(step.value, step.expected)
                self.generics.collect_type_instances(step.expected)
                if isinstance(step.value, ListLiteral) and step.value.elements:
                    self.generics.record_class_method_use(step.expected, "push")
                elif isinstance(step.value, MapLiteral) and step.value.entries:
                    self.generics.record_class_method_use(step.expected, "put")
        return plan.contextual

    def type_of(self, expression):
        """Read a type fact produced by ExpressionAnalyzer."""
        return self.session.node_types.get(id(expression))

    def _constructor_target(self, expression):
        """Resolve a direct or typedef-spelled class constructor call."""
        if not (isinstance(expression, CallExpr) and isinstance(expression.callee, Identifier)):
            return None
        name = expression.callee.name
        cls = self.index.class_table.get(name)
        if cls is not None:
            return cls, self._infer_constructor_call_type(expression, cls)
        if name not in self.index.typedef_table:
            return None
        instance = self.types.canonical_type(
            TypeExpr(base=name, line=expression.callee.line, col=expression.callee.col)
        )
        if instance is None or instance.is_array:
            return None
        cls = self.index.class_table.get(instance.base)
        if cls is None or len(instance.generic_args) != len(cls.generic_params):
            return None
        return cls, instance

    def _validate_source_macro_call(self, call) -> bool:
        plan = self.macros.plan_call(call)
        if plan is None:
            return False
        for argument_plan in plan.arguments:
            argument = argument_plan.argument
            if argument_plan.callable_value:
                self.session.error(
                    f"Source macro '{plan.name}' cannot accept callable argument {argument_plan.index + 1} because macro expansion bypasses semantic call analysis",
                    getattr(argument, "line", call.line),
                    getattr(argument, "col", call.col),
                )
                continue
            needs_boundary = argument_plan.type_requires_boundary or self.ownership.expression_is_opaque_borrow(
                argument
            )
            if not needs_boundary:
                continue
            expected = argument_plan.read_only_type
            actual = self.type_of(argument)
            safe = bool(
                expected is not None
                and (not self.ownership.expression_produces_owned_result(argument))
                and actual is not None
                and (
                    self._hosted_argument_type_is_deferred(expected, actual)
                    or self.types.types_compatible(expected, actual)
                )
            )
            if safe:
                continue
            self.session.error(
                f"Source macro '{plan.name}' cannot accept managed or opaque-borrow argument {argument_plan.index + 1} because its expansion is not a proven read-only hosted call",
                getattr(argument, "line", call.line),
                getattr(argument, "col", call.col),
            )
        return True

    def _generic_method_plan(self, expression, parameters) -> GenericMethodInferencePlan:
        names = self._arg_names(expression.args, expression.arg_names)
        return GenericMethodInferencePlan(
            arguments=tuple(expression.args),
            bindings=tuple(self._bound_arguments(parameters, names)),
        )

    def _consumption_argument_plan(self, parameters, arguments, argument_names) -> ConsumptionArgumentPlan:
        names = self._arg_names(arguments, argument_names)
        return ConsumptionArgumentPlan(
            arguments=tuple(arguments),
            bindings=tuple(self._bound_arguments(parameters, names)),
        )

    def _static_method_target(self, callee: FieldAccessExpr):
        if isinstance(callee.obj, GenericTypeRef):
            cls = self.index.class_table.get(callee.obj.type.base)
            if cls is not None and cls.generic_params and len(callee.obj.type.generic_args) == len(cls.generic_params):
                return cls, callee.obj.type
            return None, None
        if (
            isinstance(callee.obj, Identifier)
            and self.session.scope.lookup(callee.obj.name) is None
            and callee.obj.name in self.index.class_table
        ):
            cls = self.index.class_table[callee.obj.name]
            if cls.generic_params:
                return None, None
            return cls, TypeExpr(base=cls.name)
        return None, None

    def _validate_builtin_method_call(self, expression, receiver_type) -> bool:
        callee = expression.callee
        if isinstance(callee.obj, GenericTypeRef):
            return False
        if isinstance(callee.obj, Identifier) and self.session.scope.lookup(callee.obj.name) is None:
            if callee.obj.name in self.index.rich_enum_table:
                self._validate_rich_enum_constructor(expression)
                return True
            if callee.obj.name in self.index.class_table:
                return False
        receiver_type = self.types.canonical_type(receiver_type)
        if self.types.is_scalar_string_value(receiver_type):
            spec = STRING_METHODS.get(callee.field)
            if spec is None:
                self.session.error(f"String has no method '{callee.field}'", expression.line, expression.col)
            else:
                expected = [TypeExpr(base=name) for name in spec.argument_types]
                self._validate_builtin_signature(f"String.{callee.field}", expected, expression)
            return True
        if receiver_type and receiver_type.base == "Thread":
            if callee.field == "join":
                self._validate_builtin_signature("Thread.join", [], expression)
                self.aggregates.validate_thread_join_receiver(expression)
            else:
                self.session.error(f"Thread<T> has no method '{callee.field}'", expression.line, expression.col)
            return True
        if receiver_type and receiver_type.base == "Mutex":
            signatures = {"get": [], "destroy": [], "set": list(receiver_type.generic_args[:1])}
            if callee.field in signatures:
                self._validate_builtin_signature(f"Mutex.{callee.field}", signatures[callee.field], expression)
            else:
                self.session.error(f"Mutex<T> has no method '{callee.field}'", expression.line, expression.col)
            return True
        if receiver_type and receiver_type.base == "Atomic" and receiver_type.generic_args:
            self._validate_atomic_method(expression, receiver_type)
            return True
        if receiver_type and receiver_type.base == "Span" and receiver_type.generic_args:
            element = receiver_type.generic_args[0]
            output_element = replace(element, is_const=False, is_volatile=False)
            signatures = {
                "length": [],
                "isEmpty": [],
                "isValid": [],
                "tryGet": [TypeExpr(base="size_t"), self.types.add_outer_pointer(output_element)],
                "trySet": [TypeExpr(base="size_t"), element],
            }
            if callee.field not in signatures:
                self.session.error(f"Span<T> has no method '{callee.field}'", expression.line, expression.col)
            else:
                self._validate_builtin_signature(f"Span.{callee.field}", signatures[callee.field], expression)
                if callee.field == "trySet" and element.is_const:
                    self.session.error("Span<const T>.trySet is not available", expression.line, expression.col)
            return True
        if receiver_type and receiver_type.base in self.index.rich_enum_table:
            if callee.field != "toString":
                self.session.error(
                    f"Rich enum '{receiver_type.base}' has no method '{callee.field}'", expression.line, expression.col
                )
            else:
                self._validate_builtin_signature(f"{receiver_type.base}.toString", [], expression)
            return True
        if self._is_builtin_scalar_receiver(receiver_type):
            if callee.field != "toString":
                self.session.error(
                    f"Type '{self.types.format_type(receiver_type)}' has no method '{callee.field}'",
                    expression.line,
                    expression.col,
                )
            else:
                self._validate_builtin_signature(f"{self.types.format_type(receiver_type)}.toString", [], expression)
            return True
        return False

    def _validate_atomic_method(self, expression, receiver_type) -> None:
        method = expression.callee.field
        if method not in _ATOMIC_METHODS:
            self.session.error(f"Atomic<T> has no method '{method}'", expression.line, expression.col)
            return
        payload = receiver_type.generic_args[0]
        order = TypeExpr(base="MemoryOrder")
        signatures = {
            "init": [payload],
            "load": [order],
            "store": [payload, order],
            "exchange": [payload, order],
            "fetchAdd": [payload, order],
            "fetchSub": [payload, order],
            "fetchAnd": [payload, order],
            "fetchOr": [payload, order],
            "fetchXor": [payload, order],
            "compareExchangeStrong": [self.types.add_outer_pointer(payload), payload, order, order],
        }
        self._validate_builtin_signature(f"Atomic.{method}", signatures[method], expression)
        if method.startswith("fetch") and not self.types.is_integral_value(payload):
            self.session.error(f"Atomic.{method} requires an integral payload", expression.line, expression.col)
        order_indices = {
            "load": (0,),
            "store": (1,),
            "exchange": (1,),
            "fetchAdd": (1,),
            "fetchSub": (1,),
            "fetchAnd": (1,),
            "fetchOr": (1,),
            "fetchXor": (1,),
            "compareExchangeStrong": (2, 3),
        }.get(method, ())
        names = [
            self._literal_memory_order(expression.args[index], f"Atomic.{method}")
            for index in order_indices
            if index < len(expression.args)
        ]
        if method in _ATOMIC_ORDER_DOMAINS and names:
            accepted = _ATOMIC_ORDER_DOMAINS[method]
            if names[0] is not None and names[0] not in accepted:
                self.session.error(
                    f"Atomic.{method} does not accept MemoryOrder.{names[0]}",
                    expression.line,
                    expression.col,
                )
        if method == "compareExchangeStrong" and len(names) == 2 and all(name is not None for name in names):
            success, failure = names
            if failure not in _CAS_FAILURE_ORDERS[success]:
                self.session.error(
                    f"Atomic.compareExchangeStrong failure order MemoryOrder.{failure} is not allowed with success order MemoryOrder.{success}",
                    expression.line,
                    expression.col,
                )

    def _literal_memory_order(self, argument, operation: str) -> str | None:
        if (
            not isinstance(argument, FieldAccessExpr)
            or not isinstance(argument.obj, Identifier)
            or argument.obj.name != "MemoryOrder"
            or argument.field not in _MEMORY_ORDERS
        ):
            self.session.error(f"{operation} requires a literal MemoryOrder member", argument.line, argument.col)
            return None
        return argument.field

    def _is_builtin_scalar_receiver(self, type_expr) -> bool:
        return bool(
            type_expr
            and (
                type_expr.base in self.types.NUMERIC_TYPES
                or type_expr.base == "bool"
                or type_expr.base in self.index.enum_table
            )
            and (type_expr.pointer_depth == 0)
            and (not type_expr.is_array)
            and (not type_expr.generic_args)
        )

    def _validate_builtin_signature(self, name, expected_types, expression):
        if any(expression.arg_names or []):
            self.session.error(f"'{name}()' does not accept named arguments", expression.line, expression.col)
        if len(expression.args) != len(expected_types):
            self.session.error(
                f"'{name}()' expects {len(expected_types)} argument(s) but got {len(expression.args)}",
                expression.line,
                expression.col,
            )
        for index, (expected, argument) in enumerate(zip(expected_types, expression.args), 1):
            self.ownership.validate_opaque_call_argument(None, index - 1, expected, argument, name)
            self.storage.validate_volatile_reference_conversion(
                expected,
                argument,
                f"Argument {index} to '{name}()'",
                getattr(argument, "line", expression.line),
                getattr(argument, "col", expression.col),
            )
            actual = self.type_of(argument)
            if actual and (not self.types.types_compatible(expected, actual)):
                self.session.error(
                    f"Argument {index} to '{name}()' expects '{self.types.format_source_type(expected)}' but got '{self.types.format_source_type(actual)}'",
                    getattr(argument, "line", expression.line),
                    getattr(argument, "col", expression.col),
                )

    def _validate_rich_enum_constructor(self, expression):
        callee = expression.callee
        enum_decl = self.index.rich_enum_table[callee.obj.name]
        variant = next((item for item in enum_decl.variants if item.name == callee.field), None)
        if variant is None:
            self.session.error(
                f"Rich enum '{enum_decl.name}' has no variant '{callee.field}'", expression.line, expression.col
            )
            return
        self._validate_call_signature(
            f"{enum_decl.name}.{variant.name}",
            variant.params,
            expression.args,
            expression.arg_names,
            expression.line,
            expression.col,
        )
        self._reject_owned_rich_enum_defaults(expression, enum_decl, variant)

    def _reject_owned_rich_enum_defaults(self, expression, enum_decl, variant):
        names = self._arg_names(expression.args, expression.arg_names)
        supplied = {
            parameter_index for parameter_index, _argument_index in self._bound_arguments(variant.params, names)
        }
        for index, parameter in enumerate(variant.params):
            default = parameter.default
            if default is None or index in supplied:
                continue
            if id(default) not in self.session.rich_enum_unsafe_default_ids:
                continue
            self.session.error(
                f"Omitted default for rich-enum payload '{enum_decl.name}.{variant.name}.{parameter.name}' produces a caller-owned temporary; rich-enum payloads are shallow borrowed references, so pass a prebound owner explicitly",
                expression.line,
                expression.col,
            )

    def _arg_names(self, args, arg_names):
        names = list(arg_names or [])
        while len(names) < len(args):
            names.append("")
        return names

    def _validate_call_arity(self, name, params, args, names, line, col):
        if any(names):
            self._validate_named_call(name, params, args, names, line, col)
            return
        required = sum(1 for param in params if getattr(param, "default", None) is None)
        if len(args) < required:
            self.session.error(f"'{name}()' expects at least {required} argument(s) but got {len(args)}", line, col)
        elif len(args) > len(params):
            self.session.error(f"'{name}()' expects at most {len(params)} argument(s) but got {len(args)}", line, col)

    def _validate_named_call(self, name, params, args, names, line, col):
        parameter_names = [param.name for param in params]
        supplied = set()
        positional_index = 0
        saw_named = False
        for argument_name in names:
            if argument_name:
                saw_named = True
                if argument_name not in parameter_names:
                    self.session.error(f"'{name}()' has no parameter named '{argument_name}'", line, col)
                    continue
                parameter_index = parameter_names.index(argument_name)
                if parameter_index in supplied:
                    self.session.error(f"'{name}()' got argument '{argument_name}' more than once", line, col)
                supplied.add(parameter_index)
                continue
            if saw_named:
                self.session.error(f"'{name}()' positional argument follows named argument", line, col)
                continue
            if positional_index >= len(params):
                self.session.error(
                    f"'{name}()' expects at most {len(params)} argument(s) but got {len(args)}", line, col
                )
                continue
            supplied.add(positional_index)
            positional_index += 1
        for index, param in enumerate(params):
            if index not in supplied and getattr(param, "default", None) is None:
                label = f"'{param.name}'" if param.name else str(index + 1)
                self.session.error(f"'{name}()' missing required argument {label}", line, col)

    def _bound_arguments(self, params, names):
        parameter_names = [param.name for param in params]
        positional_index = 0
        saw_named = False
        for argument_index, argument_name in enumerate(names):
            if argument_name:
                saw_named = True
                if argument_name in parameter_names:
                    yield (parameter_names.index(argument_name), argument_index)
                continue
            if saw_named or positional_index >= len(params):
                continue
            yield (positional_index, argument_index)
            positional_index += 1

    def _validate_call_signature(
        self,
        name,
        params,
        args,
        arg_names,
        line,
        col,
        substitutions=None,
        unresolved=(),
        declaration=None,
        bodyless_ffi=False,
    ):
        names = self._arg_names(args, arg_names)
        self._validate_call_arity(name, params, args, names, line, col)
        bound_argument_indices = {
            argument_index for _parameter_index, argument_index in self._bound_arguments(params, names)
        }
        transferred = frozenset()
        if declaration is not None:
            transferred = self.ownership.owned_transfer_param_indices(declaration)
        # A function a native binding imports from a C header keeps C's
        # nullable function-pointer parameters, as a hosted one does.
        native_c_declaration = isinstance(getattr(declaration, "source_file", None), NativeHeaderSource)
        for param_index, arg_index in self._bound_arguments(params, names):
            if arg_index >= len(args):
                continue
            expected = params[param_index].type
            if substitutions:
                expected = self.types.substitute_type(expected, substitutions)
            if expected.base in unresolved:
                continue
            argument = args[arg_index]
            param_name = params[param_index].name
            arg_label = (
                f"Argument '{param_name}' to '{name}()'" if param_name else f"Argument {param_index + 1} to '{name}()'"
            )
            if isinstance(argument, (BraceInitializer, ListLiteral)):
                self.aggregates.validate_array_object_initializer(
                    expected,
                    argument,
                    arg_label,
                    getattr(argument, "line", line),
                    getattr(argument, "col", col),
                )
            expected = self.aggregates.array_parameter_initializer_type(expected, argument)
            self.ownership.validate_opaque_call_argument(
                declaration, param_index, expected, argument, name, bodyless_ffi=bodyless_ffi
            )
            self.storage.validate_volatile_reference_conversion(
                expected,
                argument,
                arg_label,
                getattr(argument, "line", line),
                getattr(argument, "col", col),
            )
            argument_line = getattr(argument, "line", line)
            argument_col = getattr(argument, "col", col)
            # Borrowed string parameters also convert class arguments before
            # the call, so their conversion method must be emitted.
            actual = self.types.canonical_type(self.type_of(argument))
            if self.types.requires_string_conversion(expected, actual):
                self.generics.record_class_method_use(actual, "toString")
            if params[param_index].keep or param_index in transferred:
                self.validate_managed_string_source(
                    expected,
                    argument,
                    arg_label,
                    argument_line,
                    argument_col,
                )
            self.contextualize_generic_constructor(expected, argument)
            self.apply_initializer_plan(
                self.aggregates.plan_aggregate_initializer(
                    expected,
                    argument,
                    arg_label,
                    argument_line,
                    argument_col,
                )
            )
            # No callable value is a class or interface handle, so the type
            # mismatch below is its diagnostic, whatever the callable captures.
            if not self._object_handle_parameter(expected) and self.ownership.validate_callable_value(
                expected, argument, argument_line, argument_col
            ):
                continue
            if self._contextualize_collection_argument(expected, argument, arg_label, argument_line, argument_col):
                continue
            actual = self.type_of(argument)
            compatible = actual and (
                self.types.types_compatible(expected, actual)
                or (native_c_declaration and self._c_callback_accepts_null(expected, actual))
            )
            if actual and (not compatible):
                self.session.error(
                    f"{arg_label} expects '{self.types.format_source_type(expected)}' but got '{self.types.format_source_type(actual)}'"
                    f"{self.types.function_object_pointer_hint(expected, actual)}",
                    argument_line,
                    argument_col,
                )
        for argument_index, argument in enumerate(args):
            if argument_index in bound_argument_indices:
                continue
            self.ownership.validate_callable_value(
                None, argument, getattr(argument, "line", line), getattr(argument, "col", col)
            )

    def _object_handle_parameter(self, expected) -> bool:
        """Whether a parameter takes exactly one class or interface handle."""
        canonical = self.types.canonical_type(expected)
        return (
            canonical is not None
            and canonical.pointer_depth == 1
            and not canonical.is_array
            and (canonical.base in self.index.class_table or canonical.base in self.index.interface_table)
        )

    def _validate_callable_target(self, call) -> None:
        callee = call.callee
        if isinstance(callee, (LambdaExpr, SuperExpr)):
            return
        if isinstance(callee, Identifier):
            self._validate_identifier_callable(callee)
            return
        if isinstance(callee, FieldAccessExpr):
            abstract_owner = self._abstract_method_owner(callee)
            if abstract_owner is not None:
                self.session.error(
                    f"Abstract method '{abstract_owner}.{callee.field}' cannot be called without runtime dispatch",
                    call.line,
                    call.col,
                )
                return
            if self._known_field_callable(callee):
                return
            inferred = self.type_of(callee)
            if inferred is not None and self.types.callable_signature(inferred) is None:
                self.session.error(
                    f"Expression of type '{self.types.format_type(inferred)}' is not callable", call.line, call.col
                )
            return
        inferred = self.type_of(callee)
        if inferred is not None and self.types.callable_signature(inferred) is None:
            self.session.error(
                f"Expression of type '{self.types.format_type(inferred)}' is not callable", call.line, call.col
            )

    def _validate_identifier_callable(self, identifier) -> None:
        name = identifier.name
        symbol = self.session.scope.lookup(name)
        if symbol is not None and symbol.kind != "function":
            if self.types.callable_signature(symbol.type) is not None:
                return
            rendered = self.types.format_type(symbol.type) if symbol.type else "unknown"
            self.session.error(
                f"Resolved value '{name}' of type '{rendered}' is not callable", identifier.line, identifier.col
            )
            return
        if name in self.index.function_table or name in self.index.class_table:
            return
        if symbol is not None:
            return
        if name in self.index.enum_table or name in self.index.rich_enum_table:
            self.session.error(f"Type '{name}' is not directly callable", identifier.line, identifier.col)
            return
        if name in self.index.enum_member_owners:
            self.session.error(f"Enum member '{name}' is not callable", identifier.line, identifier.col)

    def _known_field_callable(self, callee) -> bool:
        if isinstance(callee.obj, GenericTypeRef):
            cls = self.index.class_table.get(callee.obj.type.base)
            if cls and cls.generic_params and len(callee.obj.type.generic_args) == len(cls.generic_params):
                method = cls.methods.get(callee.field)
                if method is not None:
                    return True
                subs = dict(zip(cls.generic_params, callee.obj.type.generic_args))
                field = cls.static_fields.get(callee.field) or cls.static_properties.get(callee.field)
                return bool(
                    field and self.types.callable_signature(self.types.substitute_type(field.type, subs)) is not None
                )
            return False
        if isinstance(callee.obj, Identifier) and self.session.scope.lookup(callee.obj.name) is None:
            owner = callee.obj.name
            rich = self.index.rich_enum_table.get(owner)
            if rich and any(variant.name == callee.field for variant in rich.variants):
                return True
            cls = self.index.class_table.get(owner)
            if cls:
                method = cls.methods.get(callee.field)
                if method is not None:
                    return True
                field = cls.static_fields.get(callee.field) or cls.static_properties.get(callee.field)
                return bool(field and self.types.callable_signature(field.type) is not None)
        receiver = self.type_of(callee.obj)
        canonical_receiver = self.types.canonical_type(receiver)
        if canonical_receiver and self.types.is_scalar_string_value(canonical_receiver):
            return self.types.string_method_return_type(callee.field) is not None
        if canonical_receiver and canonical_receiver.base == "Span" and len(canonical_receiver.generic_args) == 1:
            return callee.field in {"length", "isEmpty", "isValid", "tryGet", "trySet"}
        if receiver and receiver.base in self.index.interface_table:
            return callee.field in self.index.interface_table[receiver.base].methods
        if (
            receiver
            and receiver.base not in self.index.class_table
            and (receiver.base in {"Array", "List", "Map", "Set", "Vector"})
        ):
            if callee.field in {"size", "length"}:
                return True
        if receiver and receiver.base in self.index.class_table:
            cls = self.index.class_table[receiver.base]
            if callee.field in cls.methods:
                return True
            field = cls.fields.get(callee.field)
            if field is None and callee.field in cls.properties:
                field = cls.properties[callee.field]
            return bool(field and self.types.callable_signature(field.type) is not None)
        return False

    def _abstract_method_owner(self, callee) -> str | None:
        receiver = self.type_of(callee.obj)
        if receiver is not None and receiver.base in self.index.class_table:
            cls = self.index.class_table[receiver.base]
        elif isinstance(callee.obj, GenericTypeRef) and callee.obj.type.base in self.index.class_table:
            cls = self.index.class_table[callee.obj.type.base]
        elif (
            isinstance(callee.obj, Identifier)
            and self.session.scope.lookup(callee.obj.name) is None
            and (callee.obj.name in self.index.class_table)
        ):
            cls = self.index.class_table[callee.obj.name]
        else:
            return None
        method = cls.methods.get(callee.field)
        return cls.name if method is not None and method.is_abstract else None

    def infer_call_type(self, expr):
        result = self._infer_unrefined_call_type(expr)
        if result is not None and result.base == GpuCallTypes.render_pipeline() and not result.generic_args:
            # GPURenderPipeline.create(device, vertexShader, pixelShader, ...) is refined (gpu-native.md 2.10).
            return self.gpu.typed_calls.refined_result(expr, result, [self.type_of(argument) for argument in expr.args])
        return result

    def _infer_unrefined_call_type(self, expr):
        if isinstance(expr.callee, SuperExpr):
            return TypeExpr(base="void")
        if isinstance(expr.callee, LambdaExpr):
            callable_type = self.type_of(expr.callee)
            if callable_type and callable_type.generic_args:
                return callable_type.generic_args[0]
        if isinstance(expr.callee, Identifier):
            name = expr.callee.name
            symbol = self.session.scope.lookup(name)
            signature = self.types.callable_signature(symbol.type if symbol else None)
            if signature is not None:
                return signature[0]
            if symbol is not None and symbol.kind != "function":
                return None
            gpu_form = self.gpu_call_form(expr)
            if gpu_form == "gpu-only":
                return TypeExpr(base="void")
            if gpu_form:
                operation = self.gpu_value_operation(expr, gpu_form)
                return self.gpu.values.type_expr(operation.returns) if operation is not None else None
            if self.ownership.hosted_call_uses_owned_symbol(expr):
                result = HOSTED_ABI.semantic_result(name)
                if result is not None:
                    return result
            if name in self.index.function_table:
                return self.index.function_table[name].return_type
            if name == "Mutex" and expr.args:
                argument_type = self.type_of(expr.args[0])
                return TypeExpr(base="Mutex", generic_args=[argument_type or TypeExpr(base="int")])
            if name == "Atomic" and expr.args:
                argument_type = self.type_of(expr.args[0])
                return TypeExpr(base="Atomic", generic_args=[argument_type or TypeExpr(base="int")])
            if name == "Span" and expr.args:
                argument_type = self.types.canonical_type(self.type_of(expr.args[0]))
                if self.types.array_object_element(argument_type) is not None:
                    element = self.types.array_object_element(argument_type)
                elif argument_type is not None and argument_type.is_array:
                    element = self.types.strip_outer_storage(argument_type, array=True)
                elif argument_type is not None and argument_type.pointer_depth > 0:
                    element = self.types.strip_outer_storage(argument_type)
                else:
                    element = TypeExpr(base="int")
                return TypeExpr(base="Span", generic_args=[element])
            constructor = self._constructor_target(expr)
            if constructor is not None:
                return constructor[1]
            if name == "len":
                return TypeExpr(base="int")
            if name == "print":
                return TypeExpr(base="void")
            if name in C_SCALAR_CALL_RESULTS:
                return TypeExpr(base=C_SCALAR_CALL_RESULTS[name])
            if name in C_POINTER_CALL_RESULTS:
                base, depth = C_POINTER_CALL_RESULTS[name]
                return TypeExpr(base=base, pointer_depth=depth)
            hosted_result = HOSTED_ABI.semantic_result(name)
            if hosted_result is not None:
                return hosted_result
            if name in GENERIC_COMPARISON_INTRINSICS:
                return TypeExpr(base="bool")
            if name == "__btrc_hash":
                return TypeExpr(base="uint")
        if isinstance(expr.callee, FieldAccessExpr):
            result = self._infer_method_call_type(expr)
            if (
                expr.callee.optional
                and result is not None
                and (result.pointer_depth > 0 or result.is_array or result.base == "string")
            ):
                return replace(result, is_nullable=True)
            return result
        signature = self.types.callable_signature(self.type_of(expr.callee))
        if signature is not None:
            return signature[0]
        return None

    def _infer_method_call_type(self, expr):
        callee = expr.callee
        if isinstance(callee.obj, Identifier) and callee.obj.name in self.index.rich_enum_table:
            enum_decl = self.index.rich_enum_table[callee.obj.name]
            if any(variant.name == callee.field for variant in enum_decl.variants):
                return TypeExpr(base=enum_decl.name)
        static_cls, static_owner_type = self._static_method_target(callee)
        if static_cls is not None and callee.field in static_cls.methods:
            method = static_cls.methods[callee.field]
            class_args = (
                tuple(static_owner_type.generic_args)
                if static_cls.generic_params and static_owner_type is not None and static_owner_type.generic_args
                else ()
            )
            definition_owner = static_cls.method_owners.get(callee.field, static_cls.name)
            definition_cls = self.index.class_table.get(definition_owner) or static_cls
            def_method = definition_cls.methods.get(callee.field) or method
            substitutions = self.types.ancestor_substitution(static_cls.name, class_args, definition_owner)
            if def_method.generic_params:
                inferred = self.generics.infer_method_type_args(
                    self._generic_method_plan(expr, def_method.params), def_method, substitutions
                )
                if inferred:
                    substitutions.update(inferred)
            if substitutions:
                return self.types.substitute_type(def_method.return_type, substitutions)
            return def_method.return_type
        signature = self.types.callable_signature(self.type_of(callee))
        if signature is not None:
            return signature[0]
        object_type = self.type_of(callee.obj)
        if object_type and object_type.base in self.index.interface_table:
            method = self.index.interface_table[object_type.base].methods.get(callee.field)
            return method.return_type if method is not None else None
        if (
            object_type
            and (
                object_type.base in self.types.NUMERIC_TYPES
                or object_type.base == "bool"
                or object_type.base in self.index.enum_table
                or (object_type.base in self.index.rich_enum_table)
            )
            and (object_type.pointer_depth == 0)
            and (not object_type.is_array)
            and (not object_type.generic_args)
            and (callee.field == "toString")
        ):
            return TypeExpr(base="string")
        if object_type and (
            object_type.base == "string" or (object_type.base == "char" and object_type.pointer_depth >= 1)
        ):
            return self.types.string_method_return_type(callee.field)
        if object_type and object_type.base == "Thread" and object_type.generic_args and (callee.field == "join"):
            return object_type.generic_args[0]
        if object_type and object_type.base == "Mutex" and object_type.generic_args:
            if callee.field == "get":
                return object_type.generic_args[0]
            if callee.field in ("set", "destroy"):
                return TypeExpr(base="void")
        if object_type and object_type.base == "Atomic" and object_type.generic_args:
            if callee.field in {"load", "exchange", "fetchAdd", "fetchSub", "fetchAnd", "fetchOr", "fetchXor"}:
                return object_type.generic_args[0]
            if callee.field == "compareExchangeStrong":
                return TypeExpr(base="bool")
            if callee.field in {"init", "store"}:
                return TypeExpr(base="void")
        if object_type and object_type.base == "Span" and object_type.generic_args:
            if callee.field == "length":
                return TypeExpr(base="size_t")
            if callee.field in {"isEmpty", "isValid", "tryGet", "trySet"}:
                return TypeExpr(base="bool")
        if (
            object_type
            and object_type.base in {"Array", "List", "Map", "Set", "Vector"}
            and (callee.field in {"size", "length"})
        ):
            return TypeExpr(base="int")
        if object_type and object_type.base in self.index.class_table:
            cls = self.index.class_table[object_type.base]
            method = cls.methods.get(callee.field)
            if method is not None:
                class_args = tuple(object_type.generic_args) if cls.generic_params and object_type.generic_args else ()
                definition_owner = cls.method_owners.get(callee.field, cls.name)
                definition_cls = self.index.class_table.get(definition_owner) or cls
                def_method = definition_cls.methods.get(callee.field) or method
                substitutions = self.types.ancestor_substitution(cls.name, class_args, definition_owner)
                if def_method.generic_params:
                    inferred = self.generics.infer_method_type_args(
                        self._generic_method_plan(expr, def_method.params), def_method, substitutions
                    )
                    if inferred:
                        substitutions.update(inferred)
                if substitutions:
                    return self.types.substitute_type(def_method.return_type, substitutions)
                return def_method.return_type
        if (
            isinstance(callee.obj, Identifier)
            and self.session.scope.lookup(callee.obj.name) is None
            and (callee.obj.name in self.index.class_table)
        ):
            method = self.index.class_table[callee.obj.name].methods.get(callee.field)
            if method is not None and method.generic_params:
                inferred = self.generics.infer_method_type_args(
                    self._generic_method_plan(expr, method.params), method, {}
                )
                if inferred:
                    return self.types.substitute_type(method.return_type, inferred)
            if method is not None:
                return method.return_type
        return None

    def _validate_fn_ptr_call(self, name, expected_types, args, line, col, arg_names=None):
        if any(arg_names or ()):
            self.session.error(f"'{name}()' function-pointer calls do not support named arguments", line, col)
        if len(args) != len(expected_types):
            self.session.error(f"'{name}()' expects {len(expected_types)} argument(s) but got {len(args)}", line, col)
            return
        for index, (expected, arg) in enumerate(zip(expected_types, args), 1):
            self.validate_managed_string_source(
                expected, arg, f"Argument {index} to '{name}()'", getattr(arg, "line", line), getattr(arg, "col", col)
            )
            self.ownership.validate_opaque_call_argument(None, index - 1, expected, arg, name)
            self.storage.validate_volatile_reference_conversion(
                expected, arg, f"Argument {index} to '{name}()'", getattr(arg, "line", line), getattr(arg, "col", col)
            )
            self.apply_initializer_plan(
                self.aggregates.plan_aggregate_initializer(
                    expected,
                    arg,
                    f"Argument {index} to '{name}()'",
                    getattr(arg, "line", line),
                    getattr(arg, "col", col),
                )
            )
            if self._contextualize_collection_argument(
                expected, arg, f"Argument {index} to '{name}()'", getattr(arg, "line", line), getattr(arg, "col", col)
            ):
                continue
            actual = self.type_of(arg)
            if actual and (not self.types.types_compatible(expected, actual)):
                self.session.error(
                    f"Argument {index} to '{name}()' expects '{self.types.format_source_type(expected)}' but got '{self.types.format_source_type(actual)}'",
                    getattr(arg, "line", line),
                    getattr(arg, "col", col),
                )

    def analyze_call(self, expr):
        raw_lifetime = self.ownership.is_raw_lifetime_call(expr)
        for index, arg in enumerate(expr.args):
            if not raw_lifetime or index != 0:
                self.aggregates.reject_thread_value_escape(arg, "passed as arguments")
        self.ownership.validate_conditional_raw_projection_call(expr)
        if (
            isinstance(expr.callee, Identifier)
            and expr.callee.name == "print"
            and expr.callee.name not in self.index.function_table
        ):
            for arg in expr.args:
                self.types.validate_formatted_value(self.type_of(arg), arg.line, arg.col)
        if isinstance(expr.callee, Identifier):
            self._validate_source_macro_call(expr)
            self._validate_identifier_call(expr)
        elif isinstance(expr.callee, SuperExpr):
            self._validate_super_constructor_call(expr)
        elif isinstance(expr.callee, FieldAccessExpr):
            self._validate_method_call(expr)
        elif isinstance(expr.callee, LambdaExpr):
            self._validate_call_signature(
                "lambda", expr.callee.params, expr.args, expr.arg_names, expr.line, expr.col, declaration=expr.callee
            )
        self._validate_callable_target(expr)

    def _validate_super_constructor_call(self, expr) -> None:
        current_class = self.session.current_class
        if current_class is None or not current_class.parent:
            return
        if self.session.current_method is None or not self.session.current_method.is_constructor:
            self.session.error(
                "'super(...)' constructor call can only be used inside a constructor", expr.line, expr.col
            )
            return
        parent = self.index.class_table.get(current_class.parent)
        if parent is None:
            return
        substitutions = (
            dict(zip(parent.generic_params, current_class.parent_generic_args))
            if parent.generic_params and len(parent.generic_params) == len(current_class.parent_generic_args)
            else None
        )
        self.validate_constructor_args(parent, expr.args, expr.arg_names, expr.line, expr.col, substitutions)

    def _validate_unmanaged_release_call(self, expr):
        """A reserved lifetime operation releases only a declared unmanaged handle passed directly.

        The argument has one positional value, no cast, and a type that
        resolves to the same record pointer as one of the operation's handle
        typedefs.
        """
        name = expr.callee.name
        argument = expr.args[0] if len(expr.args) == 1 and not any(expr.arg_names or []) else None
        value_type = self.type_of(argument) if argument is not None and not isinstance(argument, CastExpr) else None
        admitted = False
        if value_type is not None and not value_type.generic_args and not value_type.is_array:
            resolved = self._resolved_handle_type(value_type)
            admitted = any(
                (resolved.base, resolved.pointer_depth) == (declared.base, declared.pointer_depth)
                for declared in (
                    self._resolved_handle_type(TypeExpr(base=handle))
                    for handle in self.index.native_unmanaged_releases[name]
                )
            )
        if not admitted:
            self.session.error(
                f"'{name}()' may release only a declared unmanaged handle passed directly", expr.line, expr.col
            )

    def _resolved_handle_type(self, value_type):
        """Follow typedef aliases to the spelled record pointer."""
        seen = set()
        while (
            not value_type.pointer_depth and value_type.base in self.index.typedef_table and value_type.base not in seen
        ):
            seen.add(value_type.base)
            value_type = self.index.typedef_table[value_type.base]
        return value_type

    def gpu_call_form(self, expr) -> str:
        """What a bare call is under section 2.4's resolution rule (GpuValueSemantics.call_form)."""
        name = expr.callee.name
        declared = self.session.scope.lookup(name) is not None or name in self.index.function_table
        if not self.gpu.values.may_be_value_call(name, declared=declared):
            return ""
        return self.gpu.values.call_form(
            name,
            [self.type_of(argument) for argument in expr.args],
            declared=declared,
            hosted=HOSTED_ABI.function(name) is not None,
        )

    def gpu_value_operation(self, expr, form: str):
        """The constructor or built-in function a GPU value call resolves to, or None."""
        argument_types = [self.type_of(argument) for argument in expr.args]
        if form == "construct":
            return self.gpu.values.construct(expr.callee.name, argument_types, expr.args)
        return self.gpu.values.builtin(expr.callee.name, argument_types, expr.args)

    # The methods a typed GPU call invokes on its binding arguments (gpu-native.md 2.10).
    GPU_HANDLE_METHODS = ("driverBuffer", "driverTexture", "driverSampler", "elementSize")

    def _validate_typed_gpu_call(
        self, expr, name: str, params, substitutions=None, unresolved=(), declaration=None
    ) -> bool:
        """A typed GPU call: the declared arguments are checked here, the binding ones after GPU analysis.

        The arguments after the declared ones bind the named entry's
        parameters; GpuTypedCalls checks them once every entry is classified.
        A call that passes a GPUArguments value on is an ordinary call.
        """
        if not GpuTypedCalls.is_typed_callee(params):
            return False
        argument_types = [self.type_of(argument) for argument in expr.args]
        if len(expr.args) == len(params) and GpuCallTypes.is_arguments(argument_types[-1]):
            return False
        declared = list(params[:-1])
        position, _ = self.gpu.typed_calls.shader_parameter(params)
        if 0 <= position < len(expr.args) and GpuCallTypes.shader_stage(argument_types[position]):
            # Which entry a shader argument must name is D25's to say.
            declared[position] = replace(declared[position], type=argument_types[position])
        names = list(expr.arg_names or [])[: len(declared)] or None
        self._validate_call_signature(
            name,
            declared,
            expr.args[: len(declared)],
            names,
            expr.line,
            expr.col,
            substitutions,
            unresolved,
            declaration=declaration,
        )
        if len(expr.args) < len(declared):
            return True
        self.gpu.typed_calls.record_call(expr, name, params, argument_types)
        for argument_type in argument_types[len(declared) :]:
            canonical = self.types.canonical_type(argument_type)
            cls = self.index.class_table.get(canonical.base) if canonical is not None else None
            for method in self.GPU_HANDLE_METHODS if cls is not None else ():
                if method in cls.methods:
                    self.generics.record_class_method_use(canonical, method)
        return True

    def _validate_gpu_entry_call(self, expr, name: str, declaration) -> bool:
        """D07: an entry point is named in a typed GPU call and never called."""
        if declaration is None or declaration.gpu is None:
            return False
        self.session.error(
            f"@gpu function '{name}' cannot be called; dispatch it through GPUCommandBatch or draw it through "
            "GPURenderPass",
            expr.line,
            expr.col,
        )
        return True

    def _validate_gpu_value_call(self, expr, form: str) -> None:
        name = expr.callee.name
        if any(expr.arg_names or []):
            self.session.error(f"'{name}()' does not accept named arguments", expr.line, expr.col)
            return
        if form == "gpu-only":
            self.session.error(f"'{name}' is only available in GPU code", expr.line, expr.col)
            return
        argument_types = [self.type_of(argument) for argument in expr.args]
        if self.gpu_value_operation(expr, form) is not None:
            self.session.record_gpu_value_call(expr)
            return
        if form == "builtin" and not any(
            self.gpu.values.value_type(argument) is not None or self.gpu.values.is_storage(argument)
            for argument in argument_types
        ):
            # No row matches scalar arguments: the call keeps its C meaning.
            return
        kind = "constructor" if form == "construct" else "built-in"
        self.session.error(
            f"No {kind} '{name}' takes ({self.gpu.values.type_list(argument_types)})", expr.line, expr.col
        )

    def _validate_identifier_call(self, expr):
        name = expr.callee.name
        symbol = self.session.scope.lookup(name)
        if symbol is None and name == GpuCallTypes.ARGUMENTS and name not in self.index.function_table:
            self.session.error(GpuTypedCalls.CONSTRUCTION, expr.line, expr.col)
            return
        if (symbol is None or symbol.kind == "function") and self._validate_gpu_entry_call(
            expr, name, self.index.function_table.get(name)
        ):
            return
        gpu_form = self.gpu_call_form(expr)
        if gpu_form:
            self._validate_gpu_value_call(expr, gpu_form)
            return
        if name in self.index.native_unmanaged_releases:
            self._validate_unmanaged_release_call(expr)
            return
        if name in self.index.native_lifetime_operations:
            self.session.error(
                "Native resource lifetime operations are reserved for managed cleanup", expr.line, expr.col
            )
            return
        if self.ownership.is_raw_lifetime_call(expr):
            self.ownership.validate_raw_lifetime_call(expr)
        hosted_call_validated = self._validate_hosted_abi_call(expr)
        if self.ownership.hosted_call_bypasses_source_definition(expr):
            return
        if hosted_call_validated:
            return
        symbol = self.session.scope.lookup(name)
        if symbol is not None and symbol.kind != "function":
            signature = self.types.callable_signature(symbol.type)
            if signature is not None:
                self._validate_fn_ptr_call(name, signature[1:], expr.args, expr.line, expr.col, expr.arg_names)
            return
        if name in self.index.function_table:
            function = self.index.function_table[name]
            if self._validate_typed_gpu_call(expr, function.name, function.params, declaration=function):
                return
            self._validate_call_signature(
                function.name,
                function.params,
                expr.args,
                expr.arg_names,
                expr.line,
                expr.col,
                declaration=function,
                bodyless_ffi=function.body is None,
            )
            self.ownership.validate_consuming_arguments(
                function,
                self._consumption_argument_plan(function.params, expr.args, expr.arg_names),
                function.name,
            )
            return
        if name == "Mutex":
            if any(expr.arg_names or []):
                self.session.error("'Mutex()' does not accept named arguments", expr.line, expr.col)
            if len(expr.args) != 1:
                self.session.error(f"'Mutex()' expects 1 argument but got {len(expr.args)}", expr.line, expr.col)
            return
        if name in {"Atomic", "Span"}:
            self._validate_realtime_constructor(expr, name)
            return
        if name in GENERIC_INTRINSICS:
            self._validate_generic_intrinsic_call(expr)
            return
        constructor = self._constructor_target(expr)
        if constructor is not None:
            cls, inferred = constructor
            if cls.is_abstract:
                self.session.error(f"Cannot instantiate abstract class '{cls.name}'", expr.line, expr.col)
            if cls.is_aspect:
                self.session.error(f"@aspect class '{cls.name}' cannot be instantiated at runtime", expr.line, expr.col)
            if len(inferred.generic_args) == len(cls.generic_params):
                self.generics.collect_type_instances(inferred)
            substitutions = None
            if len(inferred.generic_args) == len(cls.generic_params):
                substitutions = dict(zip(cls.generic_params, inferred.generic_args))
            self.validate_constructor_args(cls, expr.args, expr.arg_names, expr.line, expr.col, substitutions)
            if cls.name == "CallbackRegistration":
                self.validate_direct_realtime_callback(cls, expr, "invoke")
            return

    def validate_direct_realtime_callback(self, cls, expression, parameter_name: str) -> None:
        """Require the stored callback path to start at a proven realtime root."""

        constructor = cls.constructor
        if constructor is None:
            return
        names = self._arg_names(expression.args, expression.arg_names)
        invoke = None
        for parameter_index, argument_index in self._bound_arguments(constructor.params, names):
            if constructor.params[parameter_index].name == parameter_name and argument_index < len(expression.args):
                invoke = expression.args[argument_index]
                break
        declaration = self.index.function_table.get(invoke.name) if isinstance(invoke, Identifier) else None
        symbol = self.session.scope.lookup(invoke.name) if isinstance(invoke, Identifier) else None
        if declaration is None or (symbol is not None and symbol.kind != "function") or not declaration.is_realtime:
            site = invoke or expression
            self.session.error(
                f"{cls.name} {parameter_name} must be a direct named @realtime function",
                site.line,
                site.col,
            )

    def _validate_realtime_constructor(self, expression, name: str) -> None:
        if any(expression.arg_names or []):
            self.session.error(f"'{name}()' does not accept named arguments", expression.line, expression.col)
        if name == "Atomic":
            if len(expression.args) != 1:
                self.session.error(
                    f"'Atomic()' expects 1 argument but got {len(expression.args)}", expression.line, expression.col
                )
                return
            argument_type = self.types.canonical_type(self.type_of(expression.args[0]))
            if argument_type is not None and not self.types.is_atomic_payload(argument_type):
                self.session.error(
                    "Atomic<T> payload must be bool, int, uint, or a raw pointer",
                    expression.line,
                    expression.col,
                )
            return
        if len(expression.args) not in {1, 2}:
            self.session.error(
                f"'Span()' expects 1 or 2 arguments but got {len(expression.args)}", expression.line, expression.col
            )
            return
        source = self.types.canonical_type(self.type_of(expression.args[0]))
        if self.types.array_object_element(source) is not None:
            self._validate_array_span(expression)
            return
        if source is None or (not source.is_array and source.pointer_depth == 0) or self._is_class_object(source):
            self.session.error(
                "Span() backing must be a fixed array, a raw pointer, or an Array<T>", expression.line, expression.col
            )
            return
        if len(expression.args) == 1 and (source is None or not source.is_array):
            self.session.error("Span(pointer) requires an explicit element count", expression.line, expression.col)
        if (
            len(expression.args) == 1
            and source is not None
            and source.is_array
            and (source.array_size is None or id(source.array_size) not in self.session.constant_array_bound_ids)
        ):
            self.session.error(
                "Span(array) requires a fixed constant extent",
                expression.line,
                expression.col,
            )
        if len(expression.args) == 2:
            count_type = self.types.canonical_type(self.type_of(expression.args[1]))
            if count_type is not None and not self.types.is_integral_value(count_type):
                self.session.error("Span() element count must be integral", expression.line, expression.col)

    def _validate_array_span(self, expression) -> None:
        """An Array<T> backing is a named local or parameter, so lexical borrow rules can see its owner."""
        if len(expression.args) == 2:
            self.session.error("Span(Array<T>) takes its length from the array", expression.line, expression.col)
            return
        if self.types.canonical_type(self.type_of(expression.args[0])).is_nullable:
            self.session.error("Span(Array<T>) backing cannot be nullable", expression.line, expression.col)
            return
        backing = expression.args[0]
        symbol = self.session.scope.lookup(backing.name) if isinstance(backing, Identifier) else None
        if symbol is None or symbol.kind == "function" or symbol is self.session.global_scope.lookup(backing.name):
            self.session.error(
                "Span(Array<T>) backing must be a local or parameter name", expression.line, expression.col
            )
            return
        element = self.types.array_object_element(self.types.canonical_type(self.type_of(backing)))
        if element.base not in self.storage.active_type_parameters() and not self.types.is_realtime_pod(element):
            self.session.error(
                "Span<T> element type must be realtime POD without managed ownership", expression.line, expression.col
            )

    def _is_class_object(self, type_expr) -> bool:
        """A reference to a class object, which is not a pointer to its elements."""
        return type_expr.pointer_depth <= 1 and not type_expr.is_array and type_expr.base in self.index.class_table

    def _validate_method_call(self, expr):
        callee = expr.callee
        static_cls, static_owner_type = self._static_method_target(callee)
        if (
            static_cls is not None
            and callee.field not in static_cls.static_fields
            and callee.field not in static_cls.static_properties
        ):
            method = static_cls.methods.get(callee.field)
            if method is None:
                self.session.error(
                    f"Class '{static_cls.name}' has no class method '{callee.field}'", expr.line, expr.col
                )
                return
            if method.access != "class":
                return
            if self._validate_gpu_entry_call(expr, callee.field, method):
                return
            def_owner = static_cls.method_owners.get(callee.field, static_cls.name)
            def_cls = self.index.class_table.get(def_owner) or static_cls
            def_method = def_cls.methods.get(callee.field) or method
            substitutions = self._method_substitutions(expr, static_cls, def_method, receiver_type=static_owner_type)
            active_method_params = (*def_cls.generic_params, *def_method.generic_params)
            if self._validate_typed_gpu_call(
                expr,
                f"{static_cls.name}.{callee.field}",
                def_method.params,
                substitutions,
                active_method_params,
                declaration=def_method,
            ):
                owner = static_owner_type if (static_cls.generic_params or def_method.generic_params) else None
                self._collect_method_instance(expr, static_cls, def_method, owner, substitutions)
                return
            self._validate_call_signature(
                f"{static_cls.name}.{callee.field}",
                def_method.params,
                expr.args,
                expr.arg_names,
                expr.line,
                expr.col,
                substitutions,
                active_method_params,
                declaration=def_method,
            )
            self.ownership.validate_consuming_arguments(
                def_method,
                self._consumption_argument_plan(def_method.params, expr.args, expr.arg_names),
                f"{static_cls.name}.{callee.field}",
            )
            owner = static_owner_type if (static_cls.generic_params or def_method.generic_params) else None
            self._collect_method_instance(expr, static_cls, def_method, owner, substitutions)
            return
        signature = self.types.callable_signature(self.type_of(callee))
        if signature is not None:
            self._validate_fn_ptr_call(callee.field, signature[1:], expr.args, expr.line, expr.col, expr.arg_names)
            return
        receiver_type = self.type_of(callee.obj)
        if self._validate_builtin_method_call(expr, receiver_type):
            return
        if not receiver_type:
            return
        if receiver_type.base in self.index.interface_table:
            interface = self.index.interface_table[receiver_type.base]
            method = interface.methods.get(callee.field)
            if method is None:
                self.session.error(f"Interface '{interface.name}' has no method '{callee.field}'", expr.line, expr.col)
                return
            self._validate_call_signature(
                f"{interface.name}.{method.name}",
                method.params,
                expr.args,
                expr.arg_names,
                expr.line,
                expr.col,
                declaration=method,
            )
            self.ownership.validate_consuming_arguments(
                method,
                self._consumption_argument_plan(method.params, expr.args, expr.arg_names),
                f"{interface.name}.{method.name}",
            )
            return
        if receiver_type.base not in self.index.class_table:
            self.generics.record_class_method_use(receiver_type, callee.field)
            return
        cls = self.index.class_table[receiver_type.base]
        method = cls.methods.get(callee.field)
        if method is None:
            return
        if method.access == "class":
            self.session.error(
                f"Class method '{callee.field}' must be called on '{cls.name}', not on an instance", expr.line, expr.col
            )
            return
        def_owner = cls.method_owners.get(callee.field, cls.name)
        def_cls = self.index.class_table.get(def_owner) or cls
        def_method = def_cls.methods.get(callee.field) or method
        substitutions = self._method_substitutions(expr, cls, def_method, receiver_type)
        active_method_params = (*def_cls.generic_params, *def_method.generic_params)
        if self._validate_typed_gpu_call(
            expr,
            f"{cls.name}.{callee.field}",
            def_method.params,
            substitutions,
            active_method_params,
            declaration=def_method,
        ):
            self._collect_method_instance(expr, cls, def_method, receiver_type, substitutions)
            return
        self._validate_call_signature(
            f"{cls.name}.{callee.field}",
            def_method.params,
            expr.args,
            expr.arg_names,
            expr.line,
            expr.col,
            substitutions,
            active_method_params,
            declaration=def_method,
        )
        self.ownership.validate_consuming_arguments(
            def_method,
            self._consumption_argument_plan(def_method.params, expr.args, expr.arg_names),
            f"{cls.name}.{callee.field}",
        )
        self._collect_method_instance(expr, cls, def_method, receiver_type, substitutions)

    def reject_inferred_flexible_arguments(self, expr) -> None:
        """r13: before any argument or signature check, as btrcc's call
        validation orders it, refuse a generic method call whose inferred type
        arguments hold a struct with a flexible array member by value."""
        callee = expr.callee
        if not isinstance(callee, FieldAccessExpr):
            return
        static_cls, static_owner_type = self._static_method_target(callee)
        if static_cls is not None:
            method = static_cls.methods.get(callee.field)
            if method is None or method.access != "class" or not method.generic_params:
                return
            class_substitutions = (
                dict(zip(static_cls.generic_params, static_owner_type.generic_args))
                if static_cls.generic_params and static_owner_type is not None and static_owner_type.generic_args
                else {}
            )
            inferred = self.generics.infer_method_type_args(
                self._generic_method_plan(expr, method.params), method, class_substitutions
            )
            if not inferred:
                return
            self.generics.reject_flexible_array_method_arguments(
                f"{static_cls.name}.{method.name}",
                [inferred.get(parameter) for parameter in method.generic_params],
                expr.line,
                expr.col,
            )
            return
        if self.types.callable_signature(self.type_of(callee)) is not None:
            return
        receiver_type = self.type_of(callee.obj)
        cls = self.index.class_table.get(receiver_type.base) if receiver_type is not None else None
        method = cls.methods.get(callee.field) if cls is not None else None
        if method is None or not method.generic_params:
            return
        class_args = tuple(receiver_type.generic_args) if cls.generic_params and receiver_type.generic_args else ()
        definition_owner = cls.method_owners.get(method.name, cls.name)
        definition_cls = self.index.class_table.get(definition_owner) or cls
        def_method = definition_cls.methods.get(method.name) or method
        class_substitutions = self.types.ancestor_substitution(cls.name, class_args, definition_owner)
        inferred = self.generics.infer_method_type_args(
            self._generic_method_plan(expr, def_method.params), def_method, class_substitutions
        )
        if not inferred:
            return
        self.generics.reject_flexible_array_method_arguments(
            f"{receiver_type.base}.{def_method.name}",
            [inferred.get(parameter) for parameter in def_method.generic_params],
            expr.line,
            expr.col,
        )

    def _method_substitutions(self, expr, cls, method, receiver_type):
        class_args = (
            tuple(receiver_type.generic_args)
            if receiver_type and cls.generic_params and receiver_type.generic_args
            else ()
        )
        definition_owner = cls.method_owners.get(method.name, cls.name)
        substitutions = self.types.ancestor_substitution(cls.name, class_args, definition_owner)
        if method.generic_params:
            inferred = self.generics.infer_method_type_args(
                self._generic_method_plan(expr, method.params), method, substitutions
            )
            if inferred:
                substitutions.update(inferred)
            else:
                self.session.error(
                    f"Cannot infer consistent type arguments for generic method '{method.name}()'", expr.line, expr.col
                )
        return substitutions

    def _collect_method_instance(self, expr, cls, method, receiver_type, substitutions):
        ret = method.return_type
        if ret and ret.generic_args and substitutions:
            resolved = self.types.substitute_type(ret, substitutions)
            if resolved and resolved.generic_args:
                self.generics.collect_type_instances(resolved)
        if method.generic_params and receiver_type is not None:
            self.generics.record_method_instance(
                expr, cls, method, receiver_type, self._generic_method_plan(expr, method.params)
            )
        elif receiver_type is not None:
            self.generics.record_class_method_use(receiver_type, method.name)

    def validate_constructor_args(self, cls, args, arg_names, line, col, substitutions=None):
        if (
            cls.constructor is not None
            and cls.constructor.access == "private"
            and not self.index.can_access_private(
                self.session.current_class.name if self.session.current_class is not None else None,
                cls.name,
            )
        ):
            self.session.error(f"Cannot call private constructor of class '{cls.name}'", line, col)
        if cls.constructor is None:
            if args:
                self.session.error(
                    f"Class '{cls.name}' has no constructor but was called with {len(args)} argument(s)", line, col
                )
            return
        self._validate_call_signature(
            cls.name,
            cls.constructor.params,
            args,
            arg_names,
            line,
            col,
            substitutions,
            cls.generic_params,
            declaration=cls.constructor,
        )
        self.ownership.validate_consuming_arguments(
            cls.constructor,
            self._consumption_argument_plan(cls.constructor.params, args, arg_names),
            cls.name,
        )

    def _ternary_has_collection_literal(self, expression, collection: str) -> bool:
        if isinstance(expression, ListLiteral):
            return collection == "Vector"
        if isinstance(expression, MapLiteral):
            return collection == "Map"
        if isinstance(expression, BraceInitializer):
            return not expression.elements and collection in {"Vector", "Map"}
        if isinstance(expression, TernaryExpr):
            return self._ternary_has_collection_literal(
                expression.true_expr, collection
            ) or self._ternary_has_collection_literal(expression.false_expr, collection)
        return False

    def call_argument_expected_types(self, expr) -> list[tuple[object, object]]:
        """Collect `(argument, expected_type)` pairs for ternary/literal call arguments."""
        if not any(isinstance(arg, (TernaryExpr, ListLiteral, MapLiteral)) for arg in expr.args):
            return []
        callee = expr.callee
        params = None
        expected_list = None
        substitutions: dict[str, TypeExpr] = {}
        if isinstance(callee, Identifier):
            symbol = self.session.scope.lookup(callee.name)
            if symbol is not None and symbol.kind != "function":
                signature = self.types.callable_signature(symbol.type)
                if signature is not None:
                    expected_list = signature[1:]
            elif callee.name in self.index.function_table:
                params = self.index.function_table[callee.name].params
            else:
                constructor = self._constructor_target(expr)
                if constructor is not None:
                    cls, instance = constructor
                    if cls.constructor is not None:
                        params = cls.constructor.params
                        if cls.generic_params and len(instance.generic_args) == len(cls.generic_params):
                            substitutions = dict(zip(cls.generic_params, instance.generic_args))
        elif isinstance(callee, SuperExpr):
            current_class = self.session.current_class
            parent = (
                self.index.class_table.get(current_class.parent) if current_class and current_class.parent else None
            )
            if parent is not None and parent.constructor is not None:
                params = parent.constructor.params
                if parent.generic_params and len(current_class.parent_generic_args) == len(parent.generic_params):
                    substitutions = dict(zip(parent.generic_params, current_class.parent_generic_args))
        elif isinstance(callee, FieldAccessExpr):
            static_cls, static_owner_type = self._static_method_target(callee)
            obj_type = self.types.canonical_type(self.type_of(callee.obj))
            if static_cls is not None and callee.field in static_cls.methods:
                method = static_cls.methods[callee.field]
                params = method.params
                if (
                    static_cls.generic_params
                    and static_owner_type is not None
                    and len(static_owner_type.generic_args) == len(static_cls.generic_params)
                ):
                    substitutions = dict(zip(static_cls.generic_params, static_owner_type.generic_args))
            elif obj_type is not None and not obj_type.is_array and obj_type.base in self.index.class_table:
                cls = self.index.class_table[obj_type.base]
                method = cls.methods.get(callee.field)
                if method is not None:
                    params = method.params
                    if cls.generic_params and len(obj_type.generic_args) == len(cls.generic_params):
                        substitutions = dict(zip(cls.generic_params, obj_type.generic_args))
            elif obj_type is not None and not obj_type.is_array and obj_type.base in self.index.interface_table:
                iface = self.index.interface_table[obj_type.base]
                method = iface.methods.get(callee.field)
                if method is not None:
                    params = method.params
        elif isinstance(callee, LambdaExpr):
            params = callee.params
        pairs: list[tuple[object, object]] = []
        if expected_list is not None:
            for expected, argument in zip(expected_list, expr.args):
                pairs.append((argument, self.aggregates.array_parameter_value_type(expected)))
            return pairs
        if params is None:
            return pairs
        names = self._arg_names(expr.args, expr.arg_names)
        for param_index, arg_index in self._bound_arguments(params, names):
            if arg_index >= len(expr.args):
                continue
            expected = params[param_index].type
            if substitutions:
                expected = self.types.substitute_type(expected, substitutions)
            pairs.append((expr.args[arg_index], self.aggregates.array_parameter_value_type(expected)))
        return pairs

    def _contextualize_collection_argument(self, expected, argument, subject, line, col) -> bool:
        """Give a list or map literal argument the collection its parameter names.

        The literal fills that storage as a declared initializer does: each
        element is checked against the parameter's element types, and the
        literal lowers as the parameter's collection.
        """
        canonical = self.types.canonical_type(expected)
        if canonical is None or canonical.is_array or not canonical.generic_args:
            return False
        if isinstance(argument, ListLiteral) and argument.elements:
            collection = "Vector"
        elif isinstance(argument, MapLiteral) and argument.entries:
            collection = "Map"
        elif isinstance(argument, TernaryExpr) and canonical.base in {"Vector", "Map"}:
            if not self._ternary_has_collection_literal(argument, canonical.base):
                return False
            collection = canonical.base
        else:
            return False
        if canonical.base != collection:
            return False
        # An unresolved element is the cause of any mismatch it makes, so it is
        # reported instead, first, as the self-hosted validator does.
        if self.generated_symbols.report_unresolved_value(argument):
            return True
        self.apply_initializer_plan(self.aggregates.plan_collection_initializer(expected, argument, subject, line, col))
        literal_type = self.types.collection_literal_type(collection, list(canonical.generic_args))
        self.session.record_node_type(argument, literal_type)
        self.generics.collect_type_instances(literal_type)
        return True

    def _mark_contextual_literals(self, expected, expression) -> None:
        """Mark the collection literals a typed position gives its type.

        Such a literal is checked against that type, not against its own
        first element (ExpressionAnalyzer._record_inferred_literal); the
        position's element and entry types reach nested literals the same way.
        """
        canonical = self.types.canonical_type(expected)
        if canonical is None:
            return
        if isinstance(expression, TernaryExpr):
            self._mark_contextual_literals(expected, expression.true_expr)
            self._mark_contextual_literals(expected, expression.false_expr)
            return
        if isinstance(expression, MapLiteral):
            if canonical.base != "Map" or len(canonical.generic_args) != 2:
                return
            self.session.contextual_literal_ids.add(id(expression))
            for entry in expression.entries:
                self._mark_contextual_literals(canonical.generic_args[0], entry.key)
                self._mark_contextual_literals(canonical.generic_args[1], entry.value)
        elif isinstance(expression, ListLiteral):
            if canonical.is_array:
                element = TypeSystem.strip_outer_storage(canonical, array=True)
            elif canonical.base in {"Array", "List", "Set", "Vector"} and len(canonical.generic_args) == 1:
                element = canonical.generic_args[0]
            else:
                return
            self.session.contextual_literal_ids.add(id(expression))
            for value in expression.elements:
                self._mark_contextual_literals(element, value)

    def contextualize_empty_collection(self, expected, expression) -> bool:
        """Give an empty ``[]`` or ``{}`` the collection type its target names.

        An empty literal carries no element type of its own; wherever a target
        type exists (declaration, field default, assignment, return, argument,
        either ternary branch) it takes that type instead of the default.
        """
        if isinstance(expression, ListLiteral) and not expression.elements:
            collection = "Vector"
        elif isinstance(expression, MapLiteral) and not expression.entries:
            collection = "Map"
        elif isinstance(expression, BraceInitializer) and not expression.elements:
            collection = ""
        else:
            return False
        canonical = self.types.canonical_type(expected)
        if canonical is None or not canonical.generic_args or canonical.is_array:
            return False
        if canonical.base != collection and not (collection == "" and canonical.base in ("Vector", "Map")):
            return False
        collection = canonical.base
        literal_type = self.types.collection_literal_type(collection, list(canonical.generic_args))
        self.session.record_node_type(expression, literal_type)
        self.generics.collect_type_instances(literal_type)
        return True

    def contextualize_generic_constructor(self, expected, expression) -> bool:
        """Stamp generic constructor calls with an exact expected type."""
        if expected is None:
            return False
        self._mark_contextual_literals(expected, expression)
        if isinstance(expression, TernaryExpr):
            left = self.contextualize_generic_constructor(expected, expression.true_expr)
            right = self.contextualize_generic_constructor(expected, expression.false_expr)
            if left and right and self.types.is_empty_contextual_literal(expression.true_expr):
                # Both branches took the target's type, so the ternary has it too.
                self.session.record_node_type(expression, self.session.node_types[id(expression.true_expr)])
            return left or right
        if self.contextualize_empty_collection(expected, expression):
            return True
        if not (isinstance(expression, CallExpr) and isinstance(expression.callee, Identifier)):
            return False
        if expression.callee.name in {"Atomic", "Span"} and expected.base == expression.callee.name:
            self.session.record_node_type(expression, expected)
            return True
        constructor = self._constructor_target(expression)
        if constructor is None:
            return False
        cls, instance = constructor
        canonical_expected = self.types.canonical_type(expected)
        alias_constructor = expression.callee.name not in self.index.class_table
        if not (
            cls.generic_params
            and canonical_expected is not None
            and canonical_expected.base == cls.name
            and len(canonical_expected.generic_args) == len(cls.generic_params)
            and (not alias_constructor or self.types.types_equal(canonical_expected, instance))
        ):
            return False
        if not alias_constructor:
            instance = canonical_expected
        self.session.record_node_type(expression, instance)
        self.generics.collect_type_instances(instance)
        if cls.constructor:
            substitutions = dict(zip(cls.generic_params, instance.generic_args))
            names = self._arg_names(expression.args, expression.arg_names)
            for param_index, arg_index in self._bound_arguments(cls.constructor.params, names):
                if arg_index >= len(expression.args):
                    continue
                argument_type = self.types.substitute_type(cls.constructor.params[param_index].type, substitutions)
                self.contextualize_generic_constructor(argument_type, expression.args[arg_index])
        return True

    def _infer_constructor_call_type(self, expression, cls):
        """Infer ``Box<T>`` from constructor arguments to ``Box(...)``."""
        if not cls.generic_params:
            return TypeExpr(base=cls.name, pointer_depth=1)
        substitutions = self._infer_constructor_type_args(expression, cls)
        if substitutions is not None:
            return TypeExpr(
                base=cls.name, generic_args=[substitutions[name] for name in cls.generic_params], pointer_depth=1
            )
        if self.session.current_class is cls:
            return self.types.current_self_type()
        return TypeExpr(base=cls.name, pointer_depth=1)

    def _infer_constructor_type_args(self, expression, cls):
        constructor = cls.constructor
        if constructor is None:
            return None
        type_params = set(cls.generic_params)
        substitutions = {}
        names = self._arg_names(expression.args, expression.arg_names)
        for param_index, arg_index in self._bound_arguments(constructor.params, names):
            if arg_index >= len(expression.args):
                continue
            declared = constructor.params[param_index].type
            actual = self.generics.argument_type_for_inference(expression.args[arg_index])
            if (
                declared is not None
                and actual is not None
                and (not self.generics.unify_type_parameter(declared, actual, type_params, substitutions))
            ):
                return None
        if any(name not in substitutions for name in cls.generic_params):
            return None
        return substitutions

    def validate_default_macro_context(self, identifier) -> None:
        """Reject macros whose expansion context cannot survive helper lifting."""
        if not self.session.analyzing_parameter_default:
            return
        if not self.index.source_macros.expands_to_any(identifier.name, _CONTEXT_SENSITIVE_PREDEFINED):
            return
        self.session.error(
            f"Source macro '{identifier.name}' cannot be used in a default argument because it expands to a context-sensitive predefined identifier",
            identifier.line,
            identifier.col,
        )

    def validate_constructor_default_member(self, identifier, *, direct_callee=False) -> bool:
        """Reject implicit instance dependencies before a constructor allocates self."""
        if not self.session.analyzing_constructor_default or self.session.current_class is None:
            return False
        name = identifier.name
        owner = self.session.current_class
        if direct_callee:
            member = owner.methods.get(name)
            if member is None:
                member = owner.properties.get(name) or owner.fields.get(name)
        else:
            member = owner.properties.get(name) or owner.fields.get(name) or owner.methods.get(name)
        if member is None or member.access == "class" or getattr(member, "is_constructor", False):
            return False
        self.session.error(
            f"Constructor defaults cannot reference instance member '{name}' before allocation",
            identifier.line,
            identifier.col,
        )
        return True

    def _validate_generic_intrinsic_call(self, expr):
        name = expr.callee.name
        expected = 1 if name == "__btrc_hash" else 2
        if len(expr.args) != expected:
            self.session.error(f"{name} expects {expected} operand(s), got {len(expr.args)}", expr.line, expr.col)
            return
        if any(expr.arg_names or []):
            self.session.error(f"{name} accepts positional operands only", expr.line, expr.col)
            return
        operand_types = [self.types.canonical_type(self.type_of(argument)) for argument in expr.args]
        if any(item is None for item in operand_types):
            self.session.error(f"cannot resolve all operand types for {name}", expr.line, expr.col)
            return
        if any(self.types.is_active_type_parameter(item) for item in operand_types):
            return
        try:
            self._validate_generic_intrinsic_types(name, operand_types)
        except OperatorTypeError as error:
            self.session.error(str(error), expr.line, expr.col)

    def _validate_generic_intrinsic_types(self, name, operand_types):
        if name in GENERIC_COMPARISON_INTRINSICS:
            self.types.comparison_domain(GENERIC_COMPARISON_INTRINSICS[name], operand_types[0], operand_types[1])
            return
        self.types.hash_domain(operand_types[0])

    def _validate_hosted_abi_call(self, call) -> bool:
        """Validate direct calls whose declaration comes from a hosted header."""
        if not self.ownership.hosted_call_uses_owned_symbol(call):
            return False
        name = call.callee.name
        self.session.record_hosted_call(call)
        if name == "assert":
            if any(call.arg_names or ()) or len(call.args) != 1:
                self.session.error("'assert()' expects exactly 1 positional argument", call.line, call.col)
            return True
        spec = HOSTED_ABI.function(name)
        if spec is None or spec.parameters is None:
            for argument in call.args:
                self.ownership.validate_callable_value(
                    None, argument, getattr(argument, "line", call.line), getattr(argument, "col", call.col)
                )
                if self.ownership.expression_is_opaque_borrow(argument):
                    self.session.error(
                        f"Argument to hosted function '{name}()' cannot forward a managed value as a raw representation because its ABI effect is not proven read-only",
                        getattr(argument, "line", call.line),
                        getattr(argument, "col", call.col),
                    )
            return self.index.function_table.get(name) is None
        if any(call.arg_names or ()):
            self.session.error(f"Hosted function '{name}()' does not accept named arguments", call.line, call.col)
            return True
        expected_count = len(spec.parameters)
        valid_arity = len(call.args) >= expected_count if spec.variadic else len(call.args) == expected_count
        if not valid_arity:
            qualifier = "at least " if spec.variadic else ""
            self.session.error(
                f"'{name}()' expects {qualifier}{expected_count} argument(s) but got {len(call.args)}",
                call.line,
                call.col,
            )
            return True
        for index, (argument, expected_shape) in enumerate(zip(call.args, spec.parameters)):
            expected = expected_shape.as_type_expr()
            self.ownership.validate_opaque_call_argument(None, index, expected, argument, name, bodyless_ffi=True)
            if self.ownership.validate_callable_value(
                expected,
                argument,
                getattr(argument, "line", call.line),
                getattr(argument, "col", call.col),
            ):
                continue
            self.storage.validate_volatile_reference_conversion(
                expected,
                argument,
                f"Argument {index + 1} to hosted function '{name}()'",
                getattr(argument, "line", call.line),
                getattr(argument, "col", call.col),
            )
            actual = self.type_of(argument)
            if (
                actual is not None
                and (not self._hosted_argument_type_is_deferred(expected, actual))
                and (not self._c_callback_accepts_null(expected, actual))
                and (not self.types.types_compatible(expected, actual))
            ):
                self.session.error(
                    f"Argument {index + 1} to hosted function '{name}()' expects '{self.types.format_source_type(expected)}' but got '{self.types.format_source_type(actual)}'"
                    f"{self.types.function_object_pointer_hint(expected, actual)}",
                    getattr(argument, "line", call.line),
                    getattr(argument, "col", call.col),
                )
            self._validate_source_helper_consumer(call, index, argument)
        for argument in call.args[len(spec.parameters) :]:
            self.ownership.validate_callable_value(
                None, argument, getattr(argument, "line", call.line), getattr(argument, "col", call.col)
            )
        return True

    def _hosted_argument_type_is_deferred(self, expected, actual) -> bool:
        canonical = self.types.canonical_type(actual)
        if canonical is None:
            return True
        if canonical.base in self.storage.active_type_parameters():
            return True
        return bool(
            expected.base == "void"
            and expected.pointer_depth == 1
            and (canonical.base == "string" or canonical.pointer_depth > 0 or canonical.is_array)
        )

    def _c_callback_accepts_null(self, expected, actual) -> bool:
        """A C function-pointer parameter is nullable, as C declares it.

        That holds for a hosted function and for one a native binding imports
        from a header. Neither records a compile-time non-null contract (a
        native binding's non-null parameter is checked when called), and C
        APIs take NULL for an optional callback (glob's errfunc): the
        parameter is the nullable function pointer a source declaration
        spells ``CFunction<...>?``.
        """
        canonical = self.types.canonical_type(expected)
        return bool(
            actual.base == "null"
            and canonical is not None
            and canonical.base == "__fn_ptr"
            and canonical.pointer_depth == 0
            and not canonical.is_array
        )

    def _validate_source_helper_consumer(self, call, index, argument) -> None:
        name = call.callee.name
        if not HOSTED_ABI.source_helper_adopts_raw_string(name, index):
            return
        if self.ownership.raw_lifetime_uses_static_string(argument):
            self.session.error(
                f"{name}() cannot adopt static string storage; pass fresh raw heap storage",
                getattr(argument, "line", call.line),
                getattr(argument, "col", call.col),
            )
            return
        managed = self.ownership.opaque_managed_origin_type(argument)
        if managed is not None:
            self.session.error(
                f"{name}() cannot adopt an already-managed value of type '{self.types.format_type(managed)}'; pass fresh raw heap storage",
                getattr(argument, "line", call.line),
                getattr(argument, "col", call.col),
            )
            return
        producer = argument
        while isinstance(producer, CastExpr):
            producer = producer.expr
        if not isinstance(producer, CallExpr) or not isinstance(producer.callee, Identifier):
            return
        if not self.ownership.hosted_call_uses_owned_symbol(producer):
            return
        producer_name = producer.callee.name
        alias_is_null = HOSTED_ABI.alias_argument_is_provably_null(producer_name, producer.args)
        effect = HOSTED_ABI.return_effect(producer_name, alias_argument_is_null=alias_is_null)
        deallocator = HOSTED_ABI.return_deallocator(producer_name, alias_argument_is_null=alias_is_null)
        if effect == RETURN_FRESH and deallocator == DEALLOC_FREE:
            return
        self.session.error(
            f"{name}() cannot adopt storage returned by {producer_name}() because it is not proven fresh free-compatible allocation",
            getattr(argument, "line", call.line),
            getattr(argument, "col", call.col),
        )

    def _direct_hosted_return_contract(self, expression) -> tuple[str, str | None] | None:
        if not isinstance(expression, CallExpr) or not isinstance(expression.callee, Identifier):
            return None
        if not self.ownership.hosted_call_uses_owned_symbol(expression):
            return None
        name = expression.callee.name
        spec = HOSTED_ABI.function(name)
        if spec is None:
            return None
        alias_is_null = HOSTED_ABI.alias_argument_is_provably_null(name, expression.args)
        return (
            HOSTED_ABI.return_effect(name, alias_argument_is_null=alias_is_null),
            HOSTED_ABI.return_deallocator(name, alias_argument_is_null=alias_is_null),
        )

    def managed_string_source_error(self, expected, value, subject) -> str | None:
        target = self.types.canonical_type(expected)
        actual = self.types.canonical_type(self.type_of(value))
        if self.types.requires_string_conversion(target, actual):
            self.generics.record_class_method_use(actual, "toString")
        if not self._managed_string_target(target) or not self._raw_c_string(actual):
            return None
        contract = self._direct_hosted_return_contract(value)
        if contract is not None and (
            contract[0] in {RETURN_ALIAS, RETURN_INDEPENDENT}
            or (contract[0] == RETURN_FRESH and contract[1] == DEALLOC_FREE)
        ):
            return None
        return (
            f"{subject} cannot implicitly convert raw 'char*' storage to managed 'string' because its ownership "
            "is not proven; transfer fresh storage with __btrc_string_adopt() or make an explicit copy"
        )

    def validate_managed_string_source(self, expected, value, subject, line=0, col=0) -> None:
        message = self.managed_string_source_error(expected, value, subject)
        if message is not None:
            self.session.error(message, getattr(value, "line", line), getattr(value, "col", col))

    @staticmethod
    def _managed_string_target(type_expr) -> bool:
        return bool(
            type_expr and type_expr.base == "string" and (type_expr.pointer_depth == 0) and (not type_expr.is_array)
        )

    @staticmethod
    def _raw_c_string(type_expr) -> bool:
        return bool(
            type_expr and type_expr.base == "char" and (type_expr.pointer_depth == 1) and (not type_expr.is_array)
        )


__all__ = ["CallAnalyzer"]
