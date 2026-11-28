"""Value types the native import owners produce and the compiler stages consume."""

from __future__ import annotations

from dataclasses import dataclass

from ...abi.native_generated import (
    NativeCxxMethod,
    NativeFunction,
    NativeObjectiveCMethod,
)
from ...syntax.ast import generated as ast


class NativeImportError(ValueError):
    """The native reader returned unsupported or inconsistent semantics."""


@dataclass(frozen=True)
class NativeRecordInputField:
    name: str
    value_type: ast.TypeExpr
    record: str = ""
    prefix: str = ""
    object_type: str = ""
    callback: bool = False
    resource_type: str = ""
    by_value: bool = False

    @property
    def managed(self):
        return bool(self.object_type or self.resource_type)


@dataclass(frozen=True)
class NativeRecordInput:
    name: str
    native_spelling: str
    fields: tuple[NativeRecordInputField, ...]
    by_value: bool = False

    @property
    def input_name(self):
        return f"{self.name}Input"


@dataclass(frozen=True)
class NativeStringViewProjection:
    native_spelling: str
    data: str
    length: str
    length_spelling: str
    null_maximum: bool


@dataclass(frozen=True)
class NativeRecordOutput:
    parameter_index: int
    record: NativeRecordInput
    null_fields: tuple[str, ...]

    @property
    def output_name(self):
        return f"{self.record.name}Output"


@dataclass(frozen=True)
class NativeRealtimeOperation:
    name: str
    function: str
    owner_index: int
    parameters: tuple[ast.Param, ...]
    return_type: ast.TypeExpr


@dataclass(frozen=True)
class NativeCallbackTableMethod:
    name: str
    field: str
    parameters: tuple[ast.TypeExpr, ...]
    return_type: ast.TypeExpr
    native_parameters: tuple[str, ...]
    native_return: str


@dataclass(frozen=True)
class NativeCallbackTableProjection:
    """A generated SDK callback table whose one receiver claim lives per native table."""

    resource: str
    interface: str
    native_type: str
    context: str
    context_index: int
    methods: tuple[NativeCallbackTableMethod, ...]
    label: str = ""
    reopen: str = ""
    release: str = ""


@dataclass(frozen=True)
class NativeRealtimeRegistration:
    name: str
    invocation: str
    resource: str
    function: str
    owner_index: int
    size_index: int
    native_parameters: tuple[str, ...]
    operations: tuple[NativeRealtimeOperation, ...]
    status_type: ast.TypeExpr


@dataclass(frozen=True)
class NativeCallbackProjection:
    interface: str
    parameter_index: int
    context_index: int
    callback_context_index: int
    parameters: tuple[ast.TypeExpr, ...]
    return_type: ast.TypeExpr
    native_parameters: tuple[str, ...] = ()
    native_return: str = ""
    unregister: NativeObjectiveCMethod | NativeFunction | None = None
    activation_failure: str = ""
    method_name: str = "invoke"
    native_method: NativeObjectiveCMethod | None = None
    one_shot: bool = False
    owned_arguments: tuple[int, ...] = ()
    field: str = ""
    record: str = ""
    context_fields: tuple[str, ...] = ()
    callback_context_indices: tuple[int, ...] = ()
    string_arguments: tuple[tuple[int, NativeStringViewProjection], ...] = ()
    realtime: NativeRealtimeRegistration | None = None
    # Stored C registrations: every registration parameter that carries the
    # context, the slots' representation ("pointer" or a pointer-width
    # integer's C spelling), the success statuses, and how each unregister
    # argument is supplied: ("callback",), ("context",) or ("captured", index).
    registration_contexts: tuple[int, ...] = ()
    context_spelling: str = ""
    registration_status: str = ""
    unregister_status: str = ""
    unregister_arguments: tuple[tuple, ...] = ()
    registration_result: ast.TypeExpr | None = None
    unregister_result: ast.TypeExpr | None = None
    # A stored Objective-C block bound to the main thread (executor = "main"):
    # it registers there, and its holder posts a final release made elsewhere.
    main_executor: bool = False
    super_after: str = ""
    super_refused_result: bool = False
    super_before_arguments: bool = True

    def is_context(self, index):
        return index == self.callback_context_index or index in self.callback_context_indices


@dataclass(frozen=True)
class NativeDelegateProjection:
    interface: str
    parameter_index: int
    unregister: NativeObjectiveCMethod
    activation_failure: str
    getter: NativeObjectiveCMethod
    protocol: str
    methods: tuple[NativeCallbackProjection, ...]
    one_shot: bool = False

    @property
    def context_index(self):
        return -1


@dataclass(frozen=True)
class NativeActionProjection:
    interface: str
    parameter_index: int
    unregister: NativeObjectiveCMethod
    activation_failure: str
    getter: NativeObjectiveCMethod
    action_setter: NativeObjectiveCMethod
    action_getter: NativeObjectiveCMethod
    methods: tuple[NativeCallbackProjection, ...]
    one_shot: bool = False

    @property
    def context_index(self):
        return -1


@dataclass(frozen=True)
class NativeControlActionProjection:
    """A control that keeps any number of target/action pairs (UIKit's addTarget:action:forControlEvents:)."""

    interface: str
    parameter_index: int
    unregister: NativeObjectiveCMethod
    activation_failure: str
    action_index: int
    captured: tuple[int, ...]
    methods: tuple[NativeCallbackProjection, ...]
    one_shot: bool = False

    @property
    def context_index(self):
        return -1


@dataclass(frozen=True)
class NativeInstantiatedProjection:
    """An adapter class the SDK instantiates itself, answering protocol methods for one receiver.

    With `scope = "process"` an entry function's class-name parameter becomes
    the receiver, and the generated class is a permanent root: its first
    `-init` claims the receiver for the rest of the process, and a second
    instantiation aborts. With `scope = "instance"` an Objective-C method's
    Class parameter becomes `factory`, a generated interface whose create()
    gives each instance its own receiver, released after the terminal method
    (methods[terminal_index]) or at dealloc (native-interop-ownership.md
    section 2.2).

    A subclass adapter (`initializer` set) extends `superclass`: BTRC calls the
    superclass's designated initializer with a factory, `methods` also holds
    the instance overrides, and `class_methods` the class overrides, which the
    factory answers.
    """

    interface: str
    parameter_index: int
    protocol: str
    scope: str
    methods: tuple[NativeCallbackProjection, ...]
    one_shot: bool = False
    unregister: None = None
    field: str = ""
    terminal_index: int = -1
    factory: str = ""
    superclass: str = ""
    initializer: NativeObjectiveCMethod | None = None
    initializer_parameters: tuple[str, ...] = ()
    class_methods: tuple[NativeCallbackProjection, ...] = ()
    scoped_super: bool = False

    @property
    def parameter_interface(self):
        """The BTRC type of the projected parameter: the receiver, or for instances its factory."""
        return self.factory or self.interface

    @property
    def context_index(self):
        return -1


@dataclass(frozen=True)
class NativeOutputOffset:
    parameter_index: int
    input_index: int
    length_index: int
    field: str


@dataclass(frozen=True)
class NativeSizedResourceOutput:
    size_index: int
    size_type: ast.TypeExpr
    native_function: str


@dataclass(frozen=True)
class NativeInitializer:
    success: str
    copied_input: int = -1
    length: int = -1


@dataclass(frozen=True)
class NativeCopiedInput:
    owner_index: int
    input_index: int
    length_index: int
    resource: str


@dataclass(frozen=True)
class NativeOwnedOutput:
    parameter_index: int
    result_name: str
    resource: str
    status_type: ast.TypeExpr
    offset: NativeOutputOffset | None = None
    sized_resource: NativeSizedResourceOutput | None = None
    initializer: NativeInitializer | None = None

    def hides(self, index):
        return (
            index == self.parameter_index
            or bool(self.offset and index == self.offset.parameter_index)
            or bool(self.sized_resource and index == self.sized_resource.size_index)
        )


@dataclass(frozen=True)
class NativeCopiedResult:
    kind: str
    owner_index: int
    length_function: str = ""
    length_arguments: tuple[int, ...] = ()


@dataclass(frozen=True)
class NativeRecordPath:
    steps: tuple[tuple[str, bool], ...]
    value_type: ast.TypeExpr
    enum_identity: str = ""


@dataclass(frozen=True)
class NativeRecordSnapshot:
    result_name: str
    fields: tuple[NativeRecordInputField, ...]
    paths: tuple[NativeRecordPath, ...]
    byte_field: str = ""
    byte_paths: tuple[NativeRecordPath, ...] = ()
    guard_path: NativeRecordPath | None = None
    guard_constant: str = ""
    strings: tuple[tuple[str, NativeRecordPath], ...] = ()
    byte_span: bool = False


@dataclass(frozen=True)
class NativeCxxProjection:
    method: NativeCxxMethod
    receiver: str
    root_owner: str
    result_record: NativeRecordInput | None = None
    factory_result: str = ""
    success: str = ""
    status_field: str = ""


@dataclass(frozen=True)
class NativeDispatchMethod:
    """One mapped slot of an SDK-owned function table, called through its object's owner.

    `names`, `parameters` and `native_parameters` cover the slot's arguments
    other than the one at the dispatch context index; `native_parameters`
    spells them in C for the adapter.
    """

    name: str
    slot: str
    names: tuple[str, ...]
    parameters: tuple[ast.TypeExpr, ...]
    return_type: ast.TypeExpr
    native_parameters: tuple[str, ...]
    native_return: str
    table_type: str
    # A COM method (native-interop-ownership.md section 2.4) borrows each [in]
    # interface in `resources` for the call. Its one hidden [out] interface
    # sits at `output_position` among the slot's arguments; `status` says how
    # its HRESULT reaches BTRC: "throw" (status-results) or "result" (an
    # owned-outputs result class).
    resources: tuple[str, ...] = ()
    output_position: int = -1
    output_resource: str = ""
    output_spelling: str = ""
    status: str = ""
    result_class: str = ""
    # A copied [out] UTF-16 string (copied-outputs) names the function that
    # frees it instead of an output resource: SysFreeString or CoTaskMemFree.
    output_free: str = ""


@dataclass(frozen=True)
class NativeComSinkMethod:
    """One event slot of a COM sink's table, answered by the BTRC handler's method `name`.

    `native_parameters` spells every slot parameter, This first.
    """

    name: str
    slot: str
    native_parameters: tuple[str, ...]
    native_return: str


@dataclass(frozen=True)
class NativeComSink:
    """A generated COM sink: an M2 holder implementing a `com` resource's table.

    The holder is `{ lpVtbl, comCount, state, context, thread, registered }`
    with one static const table (`table_record`). While its COM count is
    positive it holds one external claim on its CallbackContext; QueryInterface
    answers `iids`. The factory Advises the holder on `source` through
    `register_slot`, storing the cookie (`cookie_type`) that `unregister_slot`
    later passes back (native-interop-ownership.md section 2.4).
    """

    resource: str
    interface: str
    native_type: str
    table_type: str
    table_record: str
    query_parameters: tuple[str, ...]
    count_parameter: str
    count_type: str
    status_type: str
    iids: tuple[str, ...]
    methods: tuple[NativeComSinkMethod, ...]
    source: str
    source_type: str
    source_table: str
    register: str
    register_slot: str
    register_status: str
    sink_position: int
    sink_spelling: str
    cookie_type: str
    unregister: str
    unregister_slot: str
    unregister_status: str
    activation_failure: str


@dataclass(frozen=True)
class NativeComInterface:
    """The IUnknown slots of one COM interface, checked against its lpVtbl table.

    `table_type` spells the lpVtbl field, `status_type` QueryInterface's
    HRESULT and `iid_type` its REFIID parameter. `unknown_iid` is IID_IUnknown
    when the binding selects it, which sameObject's identity query needs.
    """

    resource: str
    native_type: str
    table_type: str
    status_type: str
    iid_type: str
    iid: str
    unknown_iid: str = ""


@dataclass(frozen=True)
class NativeJavaMember:
    """One selected Java member, reached through a checked JNI adapter (native-interop-ownership.md 2.3).

    `kind` is constructor, method, getter or setter; a generated resource's
    members are weak-create and weak-get (JavaWeak<Class>), or array-create,
    array-length, array-read and array-write (a primitive array owner).
    `parameters` and `result` are value kinds: a primitive descriptor letter
    (Z, B, C, S, I, J, F or D; V for no result), "string" for
    java.lang.String, "object" for a selected class or a primitive array,
    whose BTRC owner the projected type names, or "span" for a generated
    array member's Span. `executor` is "main" when the class's calls must run
    on the main Looper's thread.
    """

    kind: str
    owner: str
    binary_name: str
    member_name: str
    descriptor: str
    identity: str
    static_member: bool
    parameters: tuple[str, ...]
    result: str
    executor: str = ""


@dataclass(frozen=True)
class NativeJavaNative:
    """One Java native method, answered by the receiver interface's method `name`.

    `parameters` and `result` are value kinds as for NativeJavaMember, and a
    primitive array parameter's kind is its descriptor ("[I"): a borrowed
    Span, writable when its index is in `writable`. An instance method's own
    object reaches the receiver first, as an owner of its class.
    """

    name: str
    descriptor: str
    identity: str
    static_member: bool
    parameters: tuple[str, ...]
    result: str
    writable: tuple[int, ...] = ()


@dataclass(frozen=True)
class NativeJavaNatives:
    """A Java class's natives, bound by RegisterNatives to generated thunks over an M2 holder.

    The factory registers every method of `methods` on the class (`owner`
    names its BTRC owner, `binary_name` its slash-separated name and
    `class_name` its dotted one). Each thunk pins the holder on the
    registering thread, makes its JNIEnv the thread's for the call and enters
    the receiver through its CallbackContext; a BTRC exception escaping it
    follows `failure` (native-interop-ownership.md section 2.3). With
    `executor = "main"` the factory runs only on the main Looper's thread,
    which is then the registering one.
    """

    owner: str
    binary_name: str
    class_name: str
    interface: str
    failure: str
    methods: tuple[NativeJavaNative, ...]
    executor: str = "caller"


@dataclass(frozen=True)
class NativeCallContract:
    """Checks at a native call boundary, including calls through function values."""

    nonnull_parameters: tuple[bool, ...] = ()
    nonnull_return: bool = False
    read_only_borrows: tuple[bool, ...] = ()
    realtime_safe: bool = False
    record_inputs: tuple[NativeRecordInput | None, ...] = ()
    record_types: tuple[NativeRecordInput, ...] = ()
    resource_parameters: tuple[str, ...] = ()
    resource_result: str = ""
    callbacks: tuple[
        NativeCallbackProjection | NativeDelegateProjection | NativeActionProjection | NativeControlActionProjection,
        ...,
    ] = ()
    objective_c_method: NativeObjectiveCMethod | None = None
    executor: str = ""
    record_output: NativeRecordOutput | None = None
    borrowed_result_owner: int = -1
    owned_output: NativeOwnedOutput | None = None
    bound_parameter: int = -1
    bound_constant: str = ""
    variadic_arguments: tuple[str, ...] = ()
    copied_result: NativeCopiedResult | None = None
    record_snapshot: NativeRecordSnapshot | None = None
    copied_input: NativeCopiedInput | None = None
    cxx_method: NativeCxxProjection | None = None
    callback_table: NativeCallbackTableProjection | None = None
    transparent_parameters: tuple[bool, ...] = ()
    dispatch_method: NativeDispatchMethod | None = None
    java_member: NativeJavaMember | None = None
    com_interface: NativeComInterface | None = None
    com_sink: NativeComSink | None = None
    java_natives: NativeJavaNatives | None = None
    # Native parameter positions of an Objective-C method's NSError**
    # error-outputs; the BTRC method omits them (F1).
    error_outputs: tuple[int, ...] = ()

    @property
    def returns_owned(self):
        return bool(
            self.resource_result
            or self.com_sink
            or self.java_natives
            or self.record_output
            or self.owned_output
            or self.copied_result
            or self.record_snapshot
            or (self.cxx_method and self.cxx_method.factory_result)
            or any(callback.one_shot for callback in self.callbacks)
            or any(getattr(callback, "realtime", None) is not None for callback in self.callbacks)
            or any(getattr(callback, "registration_contexts", ()) for callback in self.callbacks)
        )

    def adapter_symbol(self, name):
        return (
            f"__btrc_native_{name}"
            if self.nonnull_return
            or any(self.nonnull_parameters)
            or any(self.record_inputs)
            or any(self.resource_parameters)
            or self.resource_result
            or self.callbacks
            or self.record_output
            or self.owned_output
            or self.bound_parameter >= 0
            or self.variadic_arguments
            or self.copied_result
            or self.record_snapshot
            or self.copied_input
            # The SDK prototype takes a GNU transparent union, so only an
            # adapter gives a function value the projected member signature.
            or any(self.transparent_parameters)
            else name
        )


class NativeGeneratedSource(str):
    """The binding module of a class the native importer writes for it.

    Record inputs and outputs, snapshots, initializer outcomes and copied
    results are ordinary btrc classes: they are visible as part of the binding
    module and lowered like any other class. No line of that module declares
    them, so module-unit lowering gives them to the program unit, as btrcc
    does for every declaration without a source line.
    """


class NativeHeaderSource(str):
    """Module provenance plus the SDK header that owns the native declaration."""

    def __new__(
        cls,
        module: str,
        header: str,
        type_spelling: str = "",
        read_only: bool = False,
        call_contract=None,
        field_contracts=None,
        coalesced=False,
        language="c",
        methods=None,
        native_ancestors=(),
        headers=None,
        resource=None,
        resource_query_type="",
        private_fields=False,
        invocation="",
        value_only=False,
        unmanaged_release="",
        objective_c_protocol=False,
        resource_discriminator_type="",
    ):
        value = super().__new__(cls, module)
        value.header = header
        value.type_spelling = type_spelling
        value.read_only = read_only
        value.call_contract = call_contract
        value.field_contracts = {} if field_contracts is None else field_contracts
        value.coalesced = coalesced
        value.language = language
        value.methods = {} if methods is None else methods
        value.native_ancestors = native_ancestors
        value.headers = (header,) if headers is None else headers
        value.resource = resource
        value.resource_query_type = resource_query_type
        value.private_fields = private_fields
        value.invocation = invocation
        value.value_only = value_only
        value.unmanaged_release = unmanaged_release
        # An Objective-C protocol handle (id<P> in the generated unit), not a class.
        value.objective_c_protocol = objective_c_protocol
        value.resource_discriminator_type = resource_discriminator_type
        return value

    def __getnewargs__(self):
        return (
            str(self),
            self.header,
            self.type_spelling,
            self.read_only,
            self.call_contract,
            self.field_contracts,
            self.coalesced,
            self.language,
            self.methods,
            self.native_ancestors,
            self.headers,
            self.resource,
            self.resource_query_type,
            self.private_fields,
            self.invocation,
            self.value_only,
            self.unmanaged_release,
            self.objective_c_protocol,
            self.resource_discriminator_type,
        )
