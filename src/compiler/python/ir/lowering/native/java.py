"""Java adapter lowering owner."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, ClassVar

from src.compiler.python.ir.nodes import (
    CType,
    IRAddressOf,
    IRAssign,
    IRBinOp,
    IRBlock,
    IRCall,
    IRCommaExpr,
    IRCast,
    IRDeref,
    IRExprStmt,
    IRFieldAccess,
    IRFunctionDecl,
    IRFunctionDef,
    IRFunctionRef,
    IRGlobalDecl,
    IRIf,
    IRInclude,
    IRIndex,
    IRLiteral,
    IRParam,
    IRReturn,
    IRSizeof,
    IRStructDef,
    IRStructField,
    IRStructForward,
    IRTernary,
    IRUnaryOp,
    IRVar,
    IRVarDecl,
)
from src.compiler.python.syntax.ast.generated import (
    TypeExpr,
)

if TYPE_CHECKING:
    from src.compiler.python.analyzer.program import AnalyzedProgram

    from ..calls import CallableSignatureLowerer
    from ..exceptions import ExceptionLowerer
    from ..ownership import ManagedLifetimeLowerer
    from ..session import LoweringSession
    from ..types import CTypeLowerer
    from .boundary import NativeBoundaryLowerer


class JavaNativeLowerer:
    """Own JNI class, member and native-method adapter lowering for one run."""

    def __init__(
        self,
        session: LoweringSession,
        analyzed: AnalyzedProgram,
        types: CTypeLowerer,
        signatures: CallableSignatureLowerer,
        exceptions: ExceptionLowerer,
        lifetime: ManagedLifetimeLowerer,
        boundary: NativeBoundaryLowerer,
    ) -> None:
        self._session = session
        self._analyzed = analyzed
        self._types = types
        self._signatures = signatures
        self._exceptions = exceptions
        self._lifetime = lifetime
        self._boundary = boundary

    # Per Java value kind: the JNI call-family suffix, its C type and its jvalue member.
    _JAVA_VALUES: ClassVar[dict[str, tuple[str, str, str]]] = {
        "Z": ("Boolean", "jboolean", "z"),
        "B": ("Byte", "jbyte", "b"),
        "C": ("Char", "jchar", "c"),
        "S": ("Short", "jshort", "s"),
        "I": ("Int", "jint", "i"),
        "J": ("Long", "jlong", "j"),
        "F": ("Float", "jfloat", "f"),
        "D": ("Double", "jdouble", "d"),
        "string": ("Object", "jstring", "l"),
        "object": ("Object", "jobject", "l"),
        "V": ("Void", "void", ""),
    }

    _JAVA_ENVIRONMENT = "__btrc_java_env"

    def _java_env_call(self, slot, *arguments):
        """A call through the current thread's JNI function table."""
        environment = IRVar(self._JAVA_ENVIRONMENT)
        call = IRCall(IRFieldAccess(IRDeref(environment), slot, arrow=True), [environment, *arguments])
        if not self._session.module.error_return:
            return call
        # These three JNI operations inspect the environment or manage local
        # handles. They never execute Java code or invoke a native user hook.
        if slot in {"ExceptionCheck", "PushLocalFrame", "PopLocalFrame"}:
            self._exceptions.native_leaf(call)
        if slot == "PopLocalFrame":
            return IRCommaExpr([IRBinOp(IRVar("__btrc_java_frame"), "=", IRLiteral("NULL")), call])
        return call

    def _java_frame_slot(self):
        if not self._session.module.error_return:
            return []
        frame = IRVarDecl(CType("JNIEnv*"), "__btrc_java_frame", init=IRVar(self._JAVA_ENVIRONMENT))
        return [frame, self._exceptions.native_slot(frame, None, "btrcJavaDiscardLocalFrame")]

    def _java_translate(self, pop, before=()):
        """F1: clear the pending Java exception, pop the frame when `pop`, and throw its message."""
        message = IRVar("__btrc_java_message")
        return IRBlock(
            [
                *before,
                *(
                    [IRAssign(IRVar("__btrc_java_frame"), IRLiteral("NULL"))]
                    if pop and self._session.module.error_return
                    else []
                ),
                IRVarDecl(CType("char"), message.name, array_size=IRLiteral("1024")),
                IRExprStmt(
                    IRCall(
                        "btrcJavaTakeException",
                        [IRVar(self._JAVA_ENVIRONMENT), IRLiteral("1" if pop else "0"), message, IRSizeof(message)],
                    )
                ),
                IRExprStmt(self._boundary.throw_call(message)),
            ]
        )

    def _java_check(self, before=()):
        """The exception check that follows every throwing JNI call in an adapter."""
        return IRIf(self._java_env_call("ExceptionCheck"), self._java_translate(True, before))

    def emit_java_class(self, declaration):
        """A Java owner: one global reference (a selected class or a primitive array) or one weak
        global reference (JavaWeak<Class>), and one checked adapter per member."""
        symbol = declaration.name
        release = f"__btrc_java_{symbol}_release"
        native = IRVar("native")
        weak = declaration.source_file.type_spelling == "jweak"
        self._boundary.native_unique_function(
            release,
            "void",
            [IRParam(CType("jobject"), "native")],
            [
                IRVarDecl(CType("JNIEnv*"), self._JAVA_ENVIRONMENT, init=IRCall("btrcJavaEnvironment", [])),
                IRExprStmt(self._java_env_call("DeleteWeakGlobalRef" if weak else "DeleteGlobalRef", native)),
                IRExprStmt(IRCall("btrcJavaWeakUnclaim" if weak else "btrcJavaUnclaim", [])),
            ],
        )
        self._boundary.emit_unique_resource(declaration, symbol=symbol, release_symbol=release)
        for member in declaration.members:
            if member.name in {"close", "isOpen"}:
                continue
            java = declaration.source_file.methods[member.name].java_member
            if java.kind in self._JAVA_GENERATED_MEMBERS:
                self._emit_java_generated_member(declaration, member, java)
            else:
                self._emit_java_member(declaration, member, java)

    def _emit_java_member(self, declaration, member, java):
        """One member's adapter: borrow owners, frame the local references, call, check, convert, unwind.

        Every throwing JNI call is followed by its exception check; a failure
        translates through btrcJavaTakeException, which pops the frame on
        every path a successful PushLocalFrame dominates, before the BTRC
        exception starts (F1). Leased owners end their borrows through the
        adapter's cleanup scope on both paths.
        """
        symbol = declaration.name
        what = f"Java call {symbol}.{member.name}"
        field = java.kind in ("getter", "setter")
        environment = IRVar(self._JAVA_ENVIRONMENT)
        parameters = [self._signatures.lower_source_param(parameter) for parameter in member.params]
        result_type = CType(self._types.render(member.return_type))
        instance = not java.static_member and java.kind != "constructor"
        c_parameters = list(parameters)
        statements = [
            IRVarDecl(CType("jclass"), "__btrc_java_class", init=IRLiteral("NULL"), is_static=True),
            IRVarDecl(
                CType("jfieldID" if field else "jmethodID"),
                "__btrc_java_member",
                init=IRLiteral("NULL"),
                is_static=True,
            ),
        ]
        releases = []
        if instance:
            c_parameters.insert(0, IRParam(CType(f"struct __btrc_native_{symbol}*"), "self"))
            statements.append(self._boundary.native_null_guard(IRVar("self"), f"{what}: null receiver"))
        cleanup = self._boundary.native_cleanup_scope(c_parameters, statements)
        receiver = (
            self._boundary.native_lease(
                0,
                TypeExpr(base=symbol, is_nullable=True, pointer_depth=1),
                IRVar("self"),
                c_parameters,
                statements,
                releases,
            )
            if instance
            else None
        )
        leases = {
            index: self._boundary.native_lease(
                index + 1, parameter.type, IRVar(parameter.name), c_parameters, statements, releases
            )
            for index, (parameter, kind) in enumerate(zip(member.params, java.parameters, strict=True))
            if kind == "object"
        }
        strings = sum(kind == "string" for kind in java.parameters)
        capacity = 2 + strings + int(java.result in ("string", "object"))
        statements.extend(
            [
                IRVarDecl(CType("JNIEnv*"), self._JAVA_ENVIRONMENT, init=IRCall("btrcJavaEnvironment", [])),
                *self._java_executor_check(java.executor, what),
                IRIf(
                    IRBinOp(self._java_env_call("PushLocalFrame", IRLiteral(str(capacity))), "!=", IRLiteral("0")),
                    self._java_translate(False),
                ),
                *self._java_frame_slot(),
                IRVarDecl(
                    CType("jclass"),
                    "__btrc_java_owner",
                    init=IRCall(
                        "btrcJavaClass",
                        [environment, IRAddressOf(IRVar("__btrc_java_class")), IRLiteral(json.dumps(java.binary_name))],
                    ),
                ),
                self._java_check(),
                IRVarDecl(
                    CType("jfieldID" if field else "jmethodID"),
                    "__btrc_java_id",
                    init=IRCall(
                        "btrcJavaField" if field else "btrcJavaMethod",
                        [
                            environment,
                            IRVar("__btrc_java_owner"),
                            IRAddressOf(IRVar("__btrc_java_member")),
                            IRLiteral(json.dumps(java.member_name)),
                            IRLiteral(json.dumps(java.descriptor)),
                            IRLiteral("1" if java.static_member else "0"),
                        ],
                    ),
                ),
                self._java_check(),
            ]
        )
        arguments = IRVar("__btrc_java_arguments")
        if java.kind != "getter":
            statements.append(
                IRVarDecl(CType("jvalue"), arguments.name, array_size=IRLiteral(str(max(1, len(member.params)))))
            )
        if not member.params and java.kind != "getter":
            statements.append(IRAssign(IRFieldAccess(IRIndex(arguments, IRLiteral("0")), "j"), IRLiteral("0")))
        for index, (parameter, kind) in enumerate(zip(member.params, java.parameters, strict=True)):
            slot = IRFieldAccess(IRIndex(arguments, IRLiteral(str(index))), self._JAVA_VALUES[kind][2])
            value = IRVar(parameter.name)
            if kind == "string":
                call = IRCall("btrcJavaNewString", [environment, value])
                if self._session.module.error_return:
                    text = IRVar(f"__btrc_java_argument_{index}")
                    statements.extend(
                        [IRVarDecl(CType("jstring"), text.name, init=call), self._java_check(), IRAssign(slot, text)]
                    )
                else:
                    statements.extend([IRAssign(slot, call), self._java_check()])
            elif kind == "object":
                lease = leases[index]
                statements.append(
                    IRAssign(
                        slot,
                        IRTernary(
                            IRBinOp(lease, "!=", IRLiteral("NULL")),
                            IRFieldAccess(lease, "value", arrow=True),
                            IRLiteral("NULL"),
                        ),
                    )
                )
            else:
                statements.append(IRAssign(slot, IRCast(CType(self._JAVA_VALUES[kind][1]), value)))
        target = IRFieldAccess(receiver, "value", arrow=True) if instance else IRVar("__btrc_java_owner")
        identifier = IRVar("__btrc_java_id")
        family = self._JAVA_VALUES[java.result][0]
        static = "Static" if java.static_member else ""
        if java.kind == "constructor":
            call = self._java_env_call("NewObjectA", target, identifier, arguments)
        elif java.kind == "method":
            call = self._java_env_call(f"Call{static}{family}MethodA", target, identifier, arguments)
        elif java.kind == "getter":
            call = self._java_env_call(f"Get{static}{family}Field", target, identifier)
        else:
            value_kind = java.parameters[0]
            call = self._java_env_call(
                f"Set{static}{self._JAVA_VALUES[value_kind][0]}Field",
                target,
                identifier,
                IRFieldAccess(IRIndex(arguments, IRLiteral("0")), self._JAVA_VALUES[value_kind][2]),
            )
        outcome = IRVar("__btrc_java_result")
        if java.result == "V":
            statements.append(IRExprStmt(call))
        else:
            native_type = CType(self._JAVA_VALUES[java.result][1])
            statements.append(
                IRVarDecl(
                    native_type, outcome.name, init=IRCast(native_type, call) if java.result == "string" else call
                )
            )
        statements.append(self._java_check())
        returned = None
        if java.result == "object":
            returned = self._java_object_result(member, java, outcome, c_parameters, statements)
        elif java.result == "string":
            returned = self._java_string_result(outcome, result_type, statements)
        elif java.result != "V":
            returned = IRCast(result_type, outcome)
        statements.append(IRExprStmt(self._java_env_call("PopLocalFrame", IRLiteral("NULL"))))
        statements.extend([*releases, *cleanup])
        if java.kind == "constructor":
            statements.append(self._boundary.native_null_guard(returned, f"{what}: null result"))
        if returned is not None:
            statements.append(IRReturn(returned))
        name = f"__btrc_unique_{symbol}_{member.name}_public"
        self._boundary.native_unique_function(name, result_type.text, c_parameters, statements)

    def _java_object_result(self, member, java, outcome, parameters, statements):
        """A local result becomes a new owner of one global reference before the frame pops.

        The owner is registered in a cleanup slot before NewGlobalRef, the next
        throwing call, so a failure there releases it with no reference.
        """
        owner = java.owner if java.kind == "constructor" else member.return_type.base
        value_type = TypeExpr(base=owner, is_nullable=True, pointer_depth=1)
        slot = IRVarDecl(CType(self._types.render(value_type)), "__btrc_java_object", init=IRLiteral("NULL"))
        result = IRVar(slot.name)
        global_reference = IRVar("__btrc_java_global")
        missing = self._boundary.native_null_guard(
            global_reference, f"Java call {java.owner}.{member.name}: no memory for a global reference"
        )
        statements.extend(
            [
                slot,
                self._boundary.protect_slot(slot, value_type),
                IRIf(
                    IRBinOp(outcome, "!=", IRLiteral("NULL")),
                    IRBlock(
                        [
                            IRAssign(result, IRCall(f"__btrc_unique_{owner}_new", [])),
                            IRVarDecl(
                                CType("jobject"),
                                global_reference.name,
                                init=self._java_env_call("NewGlobalRef", outcome),
                            ),
                            self._java_check(),
                            missing,
                            IRAssign(IRFieldAccess(result, "value", arrow=True), global_reference),
                            IRExprStmt(IRCall("btrcJavaClaim", [])),
                        ]
                    ),
                ),
            ]
        )
        return result

    def _java_string_result(self, outcome, result_type, statements):
        """A Java string copies through UTF-16 into a new BTRC string; null stays null.

        U+0000 has no BTRC spelling, so such a string throws after the copy is
        freed and the frame is popped.
        """
        for helper in ("__btrc_string_alloc", "__btrc_safe_calloc"):
            self._session.require_helper(helper)
        text, count, units, length = (
            IRVar("__btrc_java_text"),
            IRVar("__btrc_java_count"),
            IRVar("__btrc_java_units"),
            IRVar("__btrc_java_length"),
        )
        release_units = IRExprStmt(IRCall("free", [units]))

        def refuse(message):
            return IRBlock(
                [
                    release_units,
                    IRExprStmt(self._java_env_call("PopLocalFrame", IRLiteral("NULL"))),
                    IRExprStmt(self._boundary.throw_call(IRLiteral(json.dumps(message)))),
                ]
            )

        statements.extend(
            [
                IRVarDecl(result_type, text.name, init=IRLiteral("NULL")),
                IRIf(
                    IRBinOp(outcome, "!=", IRLiteral("NULL")),
                    IRBlock(
                        [
                            IRVarDecl(CType("jsize"), count.name, init=self._java_env_call("GetStringLength", outcome)),
                            self._java_check(),
                            IRVarDecl(
                                CType("jchar*"),
                                units.name,
                                init=IRCast(
                                    CType("jchar*"),
                                    IRCall(
                                        "__btrc_safe_calloc",
                                        [
                                            IRBinOp(IRCast(CType("size_t"), count), "+", IRLiteral("1")),
                                            IRSizeof(CType("jchar")),
                                        ],
                                    ),
                                ),
                            ),
                            IRExprStmt(self._java_env_call("GetStringRegion", outcome, IRLiteral("0"), count, units)),
                            self._java_check([release_units]),
                            IRVarDecl(
                                CType("long long"), length.name, init=IRCall("btrcJavaStringLength", [units, count])
                            ),
                            IRIf(
                                IRBinOp(length, "<", IRLiteral("0")),
                                refuse("Java string contains U+0000, which a BTRC string cannot hold"),
                            ),
                            IRIf(
                                IRBinOp(length, ">", IRLiteral("2147483646")),
                                refuse("Java string is too long for a BTRC string"),
                            ),
                            IRAssign(text, IRCall("__btrc_string_alloc", [IRCast(CType("int"), length)])),
                            IRExprStmt(IRCall("btrcJavaEncodeString", [units, count, text])),
                            release_units,
                        ]
                    ),
                ),
            ]
        )
        return text

    def _java_executor_check(self, executor, what):
        """executor = "main": the adapter terminates unless it runs on the main Looper's thread."""
        if executor != "main":
            return []
        return [IRExprStmt(IRCall("btrcJavaRequireMain", [IRVar(self._JAVA_ENVIRONMENT), IRLiteral(json.dumps(what))]))]

    # The members of the generated Java resources: JavaWeak<Class> and the primitive array owners.
    _JAVA_GENERATED_MEMBERS: ClassVar[frozenset[str]] = frozenset(
        {"weak-create", "weak-get", "array-create", "array-length", "array-read", "array-write"}
    )

    def _java_span_bound(self, span, what):
        """A Span longer than a Java array can be throws before any JNI call."""
        return IRIf(
            IRBinOp(IRFieldAccess(span, "length"), ">", IRLiteral("(size_t)2147483647")),
            IRBlock(
                [
                    IRExprStmt(
                        self._boundary.throw_call(
                            IRLiteral(json.dumps(f"{what}: a Java array holds at most 2147483647 elements"))
                        )
                    )
                ]
            ),
        )

    def _emit_java_generated_member(self, declaration, member, java):
        """One member of a generated Java resource, framed and checked like every JNI adapter.

        JavaWeak<Class>.create takes NewWeakGlobalRef of its leased referent
        and get promotes NewLocalRef to a new global owner, or returns null
        once the object is collected. A primitive array owner's create copies
        a Span through New<X>Array and Set<X>ArrayRegion, length reads
        GetArrayLength, and read and write copy through Get<X>ArrayRegion and
        Set<X>ArrayRegion (native-interop-ownership.md section 2.3, "Global
        refs" and "Arrays"); an empty Span copies nothing.
        """
        symbol = declaration.name
        what = f"Java call {symbol}.{member.name}"
        parameters = [self._signatures.lower_source_param(parameter) for parameter in member.params]
        result_type = CType(self._types.render(member.return_type))
        instance = not java.static_member
        c_parameters = list(parameters)
        statements = []
        releases = []
        if instance:
            c_parameters.insert(0, IRParam(CType(f"struct __btrc_native_{symbol}*"), "self"))
            statements.append(self._boundary.native_null_guard(IRVar("self"), f"{what}: null receiver"))
        cleanup = self._boundary.native_cleanup_scope(c_parameters, statements)
        receiver = (
            self._boundary.native_lease(
                0,
                TypeExpr(base=symbol, is_nullable=True, pointer_depth=1),
                IRVar("self"),
                c_parameters,
                statements,
                releases,
            )
            if instance
            else None
        )
        span = next((IRVar(parameter.name) for parameter in parameters if parameter.name == "elements"), None)
        if span is not None:
            statements.append(self._java_span_bound(span, what))
        referent = None
        if java.kind == "weak-create":
            statements.append(self._boundary.native_null_guard(IRVar(parameters[0].name), f"{what}: null referent"))
            referent = self._boundary.native_lease(
                1, member.params[0].type, IRVar(parameters[0].name), c_parameters, statements, releases
            )
        letter = java.descriptor[1:] if java.descriptor.startswith("[") else ""
        family, element = (self._JAVA_VALUES[letter][0], self._JAVA_VALUES[letter][1]) if letter else ("", "")
        statements.extend(
            [
                IRVarDecl(CType("JNIEnv*"), self._JAVA_ENVIRONMENT, init=IRCall("btrcJavaEnvironment", [])),
                IRIf(
                    IRBinOp(self._java_env_call("PushLocalFrame", IRLiteral("2")), "!=", IRLiteral("0")),
                    self._java_translate(False),
                ),
                *self._java_frame_slot(),
            ]
        )
        returned = None
        count = IRCast(CType("jsize"), IRFieldAccess(span, "length")) if span is not None else None
        nonempty = IRBinOp(IRFieldAccess(span, "length"), ">", IRLiteral("0")) if span is not None else None
        if java.kind == "weak-create":
            value_type = TypeExpr(base=symbol, is_nullable=True, pointer_depth=1)
            slot = IRVarDecl(CType(self._types.render(value_type)), "__btrc_java_object", init=IRLiteral("NULL"))
            result = IRVar(slot.name)
            weak = IRVar("__btrc_java_weak")
            statements.extend(
                [
                    slot,
                    self._boundary.protect_slot(slot, value_type),
                    IRAssign(result, IRCall(f"__btrc_unique_{symbol}_new", [])),
                    IRVarDecl(
                        CType("jweak"),
                        weak.name,
                        init=self._java_env_call("NewWeakGlobalRef", IRFieldAccess(referent, "value", arrow=True)),
                    ),
                    self._java_check(),
                    self._boundary.native_null_guard(weak, f"{what}: no memory for a weak global reference"),
                    IRAssign(IRFieldAccess(result, "value", arrow=True), weak),
                    IRExprStmt(IRCall("btrcJavaWeakClaim", [])),
                ]
            )
            returned = result
        elif java.kind == "weak-get":
            local = IRVar("__btrc_java_local")
            statements.extend(
                [
                    IRVarDecl(
                        CType("jobject"),
                        local.name,
                        init=self._java_env_call("NewLocalRef", IRFieldAccess(receiver, "value", arrow=True)),
                    ),
                    self._java_check(),
                ]
            )
            returned = self._java_object_result(member, java, local, c_parameters, statements)
        elif java.kind == "array-create":
            array = IRVar("__btrc_java_array")
            statements.extend(
                [
                    IRVarDecl(
                        CType(declaration.source_file.type_spelling),
                        array.name,
                        init=self._java_env_call(f"New{family}Array", count),
                    ),
                    self._java_check(),
                    self._boundary.native_null_guard(array, f"{what}: New{family}Array returned null"),
                    IRIf(
                        nonempty,
                        IRBlock(
                            [
                                IRExprStmt(
                                    self._java_env_call(
                                        f"Set{family}ArrayRegion",
                                        array,
                                        IRLiteral("0"),
                                        count,
                                        IRCast(CType(f"const {element}*"), IRFieldAccess(span, "data")),
                                    )
                                ),
                                self._java_check(),
                            ]
                        ),
                    ),
                ]
            )
            returned = self._java_object_result(member, java, array, c_parameters, statements)
        elif java.kind == "array-length":
            length = IRVar("__btrc_java_length")
            statements.extend(
                [
                    IRVarDecl(
                        CType("jsize"),
                        length.name,
                        init=self._java_env_call("GetArrayLength", IRFieldAccess(receiver, "value", arrow=True)),
                    ),
                    self._java_check(),
                ]
            )
            returned = IRCast(result_type, length)
        else:
            reading = java.kind == "array-read"
            data = IRFieldAccess(span, "data")
            statements.append(
                IRIf(
                    nonempty,
                    IRBlock(
                        [
                            IRExprStmt(
                                self._java_env_call(
                                    f"{'Get' if reading else 'Set'}{family}ArrayRegion",
                                    IRFieldAccess(receiver, "value", arrow=True),
                                    IRCast(CType("jsize"), IRVar(parameters[0].name)),
                                    count,
                                    IRCast(CType(f"{element}*" if reading else f"const {element}*"), data),
                                )
                            ),
                            self._java_check(),
                        ]
                    ),
                )
            )
        statements.append(IRExprStmt(self._java_env_call("PopLocalFrame", IRLiteral("NULL"))))
        statements.extend([*releases, *cleanup])
        if java.kind in ("weak-create", "array-create"):
            statements.append(self._boundary.native_null_guard(returned, f"{what}: null result"))
        if returned is not None:
            statements.append(IRReturn(returned))
        self._boundary.native_unique_function(
            f"__btrc_unique_{symbol}_{member.name}_public", result_type.text, c_parameters, statements
        )

    def emit_java_natives_adapter(self, declaration, contract):
        """A Java class's natives: RegisterNatives thunks over one M2 holder, and the registration factory.

        The holder is `{ pins, state, context, thread, registered }`: a state
        word (0 live, 1 cancelled, 2 dead), the registering thread, and one
        external claim on the registration's CallbackContext, held while the
        holder is pinned. The class's binding pins it while the registration
        lives, and each call pins it for its duration (rule 2), so a receiver
        may cancel its own registration inside a call. One static slot names
        the live holder. A thunk on another thread terminates (rule 3); with
        no live holder it raises IllegalStateException without entering BTRC,
        which is the cancellation's entry barrier. The natives stay bound to
        the thunks, which are the stubs that throw (native-interop-ownership.md
        section 2.3, "Java -> btrc").
        """
        natives = contract.java_natives
        module = self._session.module
        prefix = f"__btrc_java_natives_{natives.owner}"
        holder_name, registration_name = prefix + "_holder", prefix + "_registration"
        holder_type, registration_type = CType(f"struct {holder_name}*"), CType(f"struct {registration_name}*")
        context_type = declaration.return_type
        context_c = CType(self._types.render(context_type))
        context_symbol = context_c.text.removesuffix("*").strip()
        token_type = context_type.generic_args[1]
        token_c = CType(self._types.render(token_type))
        token_symbol = token_c.text.removesuffix("*").strip()
        include = IRInclude(header="pthread.h")
        if include not in module.preprocessor_decls:
            module.preprocessor_decls.append(include)
        module.struct_forwards.extend([IRStructForward(holder_name), IRStructForward(registration_name)])
        module.struct_defs.extend(
            [
                IRStructDef(
                    holder_name,
                    [
                        IRStructField(CType("uint32_t"), "pins"),
                        IRStructField(CType("uint32_t"), "state"),
                        IRStructField(CType("void*"), "context"),
                        IRStructField(CType("volatile int*"), "thread"),
                        IRStructField(CType("bool"), "registered"),
                    ],
                ),
                IRStructDef(registration_name, [IRStructField(holder_type, "holder")]),
            ]
        )
        lock_name, current = prefix + "_lock", IRVar(prefix + "_current")
        module.global_decls.extend(
            [
                IRGlobalDecl(
                    CType("pthread_mutex_t"), lock_name, init=IRLiteral("PTHREAD_MUTEX_INITIALIZER"), is_static=True
                ),
                IRGlobalDecl(holder_type, current.name, init=IRLiteral("NULL"), is_static=True),
            ]
        )
        holder, registration = IRVar("holder"), IRVar("registration")
        state, pins = IRFieldAccess(holder, "state", arrow=True), IRFieldAccess(holder, "pins", arrow=True)
        registered = IRFieldAccess(holder, "registered", arrow=True)
        context = IRCast(context_c, IRFieldAccess(holder, "context", arrow=True))
        on_thread = self._boundary.thread_token()

        def define(name, result, params, body):
            module.function_decls.append(IRFunctionDecl(name, result, params, is_static=True))
            module.function_defs.append(
                IRFunctionDef(name=name, return_type=result, params=params, is_static=True, body=IRBlock(body))
            )

        def locked(function):
            return self._boundary.native_unique_checked(function, [IRAddressOf(IRVar(lock_name))])

        def closed():
            return [IRExprStmt(IRCall("free", [holder])), IRExprStmt(IRCall("btrcJavaNativesClosed", []))]

        # Pin: the live holder, on its own thread, for one call.
        what = IRVar("what")
        define(
            f"{prefix}_pin",
            holder_type,
            [IRParam(CType("JNIEnv*"), "env"), IRParam(CType("const char*"), what.name)],
            [
                locked("pthread_mutex_lock"),
                IRVarDecl(holder_type, holder.name, init=current),
                IRIf(
                    IRBinOp(holder, "==", IRLiteral("NULL")),
                    IRBlock(
                        [
                            locked("pthread_mutex_unlock"),
                            IRExprStmt(
                                IRCall(
                                    "btrcJavaThrow",
                                    [
                                        IRVar("env"),
                                        IRLiteral('"java/lang/IllegalStateException"'),
                                        IRLiteral(json.dumps(f"Java natives {natives.class_name} are not registered")),
                                    ],
                                )
                            ),
                            IRReturn(IRLiteral("NULL")),
                        ]
                    ),
                ),
                IRIf(
                    IRBinOp(IRFieldAccess(holder, "thread", arrow=True), "!=", on_thread),
                    IRBlock(
                        [
                            IRExprStmt(
                                IRCall(
                                    "fprintf",
                                    [
                                        IRVar("stderr"),
                                        IRLiteral(json.dumps("%s: called off its executor thread\n")),
                                        what,
                                    ],
                                )
                            ),
                            IRExprStmt(IRCall("abort", [], never_returns=True)),
                        ]
                    ),
                ),
                IRAssign(pins, IRBinOp(pins, "+", IRLiteral("1u"))),
                locked("pthread_mutex_unlock"),
                IRReturn(holder),
            ],
        )
        # Unpin: at zero the holder is dead before its claim is released, and
        # frees itself once its registration has also let go of it. That last
        # unpin is the holder's final event: a cancellation off its executor
        # thread would release the claim there, which terminates (rule 4).
        remaining = IRVar("remaining")
        released_elsewhere = self._boundary.native_null_guard(
            IRLiteral("NULL"), f"Java natives {natives.class_name}: foreign holder released on the wrong thread"
        )
        released_elsewhere.condition = IRBinOp(IRFieldAccess(holder, "thread", arrow=True), "!=", on_thread)
        define(
            f"{prefix}_unpin",
            CType("void"),
            [IRParam(holder_type, holder.name)],
            [
                locked("pthread_mutex_lock"),
                IRAssign(pins, IRBinOp(pins, "-", IRLiteral("1u"))),
                IRVarDecl(CType("uint32_t"), remaining.name, init=pins),
                IRIf(IRBinOp(remaining, "==", IRLiteral("0u")), IRBlock([IRAssign(state, IRLiteral("2u"))])),
                locked("pthread_mutex_unlock"),
                IRIf(
                    IRBinOp(remaining, "==", IRLiteral("0u")),
                    IRBlock(
                        [
                            released_elsewhere,
                            self._exceptions.native_callback_boundary(
                                IRBlock(
                                    [
                                        IRExprStmt(self._lifetime.release_value(context, context_type)),
                                        *self._exceptions.leave_callback(),
                                    ]
                                )
                            ),
                            IRAssign(IRFieldAccess(holder, "context", arrow=True), IRLiteral("NULL")),
                            IRIf(IRUnaryOp(op="!", operand=registered), IRBlock(closed())),
                        ]
                    ),
                ),
            ],
        )

        def raw():
            return IRParam(CType("void*"), "rawRegistration")

        def load():
            return [
                IRVarDecl(
                    registration_type, registration.name, init=IRCast(registration_type, IRVar("rawRegistration"))
                ),
                IRVarDecl(holder_type, holder.name, init=IRFieldAccess(registration, "holder", arrow=True)),
            ]

        # Unregister, the entry barrier: no later call finds the holder, and
        # the class's binding stops pinning it.
        live = IRVar("live")
        define(
            f"{prefix}_unregister",
            CType("bool"),
            [raw()],
            [
                *load(),
                IRIf(IRBinOp(holder, "==", IRLiteral("NULL")), IRBlock([IRReturn(IRLiteral("true"))])),
                locked("pthread_mutex_lock"),
                IRVarDecl(CType("bool"), live.name, init=IRBinOp(state, "==", IRLiteral("0u"))),
                IRIf(
                    live,
                    IRBlock(
                        [
                            IRAssign(state, IRLiteral("1u")),
                            IRIf(
                                IRBinOp(current, "==", holder),
                                IRBlock([IRAssign(current, IRLiteral("NULL"))]),
                            ),
                        ]
                    ),
                ),
                locked("pthread_mutex_unlock"),
                IRIf(live, IRBlock([IRExprStmt(IRCall(f"{prefix}_unpin", [holder]))])),
                IRReturn(IRLiteral("true")),
            ],
        )
        # Destroy: the registration has drained; a dead holder is freed now, a
        # pinned one at its last unpin.
        define(
            f"{prefix}_destroy",
            CType("void"),
            [raw()],
            [
                *load(),
                IRIf(
                    IRBinOp(holder, "!=", IRLiteral("NULL")),
                    IRBlock(
                        [
                            IRAssign(registered, IRLiteral("false")),
                            IRIf(IRBinOp(state, "==", IRLiteral("2u")), IRBlock(closed())),
                        ]
                    ),
                ),
                IRExprStmt(IRCall("free", [registration])),
            ],
        )
        token = IRParam(token_c, "token")
        define(
            f"{prefix}_cancel",
            CType("bool"),
            [token],
            [IRReturn(IRCall(f"{token_symbol}_unregister", [IRVar(token.name)]))],
        )
        signatures = self._analyzed.interface_table[natives.interface].methods
        thunks = [
            self._java_native_thunk(natives, method, signatures[method.name], prefix, holder_type, context_type, define)
            for method in natives.methods
        ]
        # The factory: refuse a second live registration, bind every native,
        # then the registration, token, context and holder, and publish.
        environment = IRVar(self._JAVA_ENVIRONMENT)
        name = contract.adapter_symbol(declaration.name)
        parameters = [self._signatures.lower_source_param(parameter) for parameter in declaration.params]
        receiver, scope = (IRVar(parameter.name) for parameter in parameters)
        body = [IRVarDecl(CType("jclass"), "__btrc_java_class", init=IRLiteral("NULL"), is_static=True)]
        cleanup = self._boundary.native_cleanup_scope(parameters, body)
        body.extend(
            self._boundary.native_null_guard(
                IRVar(parameter.name), f"Native call {declaration.name}: null {parameter.name}"
            )
            for parameter in parameters
        )
        taken = IRVar("taken")
        already = f"Java natives {natives.class_name} are already registered"
        body.extend(
            [
                locked("pthread_mutex_lock"),
                IRVarDecl(CType("bool"), taken.name, init=IRBinOp(current, "!=", IRLiteral("NULL"))),
                locked("pthread_mutex_unlock"),
                IRIf(
                    taken,
                    IRBlock([IRExprStmt(self._boundary.throw_call(IRLiteral(json.dumps(already))))]),
                ),
            ]
        )
        methods = IRVar("__btrc_java_methods")
        body.extend(
            [
                IRVarDecl(CType("JNIEnv*"), self._JAVA_ENVIRONMENT, init=IRCall("btrcJavaEnvironment", [])),
                # executor = "main": the registering thread, and so every call's, is the main Looper's.
                *self._java_executor_check(natives.executor, f"Java natives {natives.class_name}"),
                IRIf(
                    IRBinOp(self._java_env_call("PushLocalFrame", IRLiteral("2")), "!=", IRLiteral("0")),
                    self._java_translate(False),
                ),
                *self._java_frame_slot(),
                IRVarDecl(
                    CType("jclass"),
                    "__btrc_java_owner",
                    init=IRCall(
                        "btrcJavaClass",
                        [
                            environment,
                            IRAddressOf(IRVar("__btrc_java_class")),
                            IRLiteral(json.dumps(natives.binary_name)),
                        ],
                    ),
                ),
                self._java_check(),
                IRVarDecl(CType("JNINativeMethod"), methods.name, array_size=IRLiteral(str(len(thunks)))),
                *(
                    IRExprStmt(
                        IRCall(
                            "btrcJavaNativeMethod",
                            [
                                IRAddressOf(IRIndex(methods, IRLiteral(str(index)))),
                                IRLiteral(json.dumps(method.name)),
                                IRLiteral(json.dumps(method.descriptor)),
                                IRCast(CType("void (*)(void)"), IRFunctionRef(thunk)),
                            ],
                        )
                    )
                    for index, (method, thunk) in enumerate(zip(natives.methods, thunks, strict=True))
                ),
                IRExprStmt(
                    IRCall(
                        "btrcJavaRegisterNatives",
                        [
                            environment,
                            IRVar("__btrc_java_owner"),
                            methods,
                            IRLiteral(str(len(thunks))),
                            IRLiteral(json.dumps(natives.binary_name)),
                        ],
                    )
                ),
                self._java_check(),
                IRExprStmt(self._java_env_call("PopLocalFrame", IRLiteral("NULL"))),
            ]
        )
        self._session.require_helper("__btrc_safe_calloc")
        token_slot = IRVarDecl(
            token_c,
            "registrationToken",
            init=IRCall(
                f"{token_symbol}_new",
                [
                    IRFunctionRef(f"{prefix}_destroy"),
                    IRCast(CType("void*"), registration),
                    IRFunctionRef(f"{prefix}_destroy"),
                    IRFunctionRef(f"{prefix}_unregister"),
                    IRCast(CType("void*"), registration),
                ],
            ),
        )
        context_slot = IRVarDecl(
            context_c, "context", init=IRCall(f"{context_symbol}_new", [receiver, IRFunctionRef(f"{prefix}_cancel")])
        )
        context_value = IRVar(context_slot.name)
        race = self._boundary.native_null_guard(IRLiteral("NULL"), already)
        race.condition = IRBinOp(current, "!=", IRLiteral("NULL"))
        body.extend(
            [
                IRVarDecl(
                    registration_type,
                    registration.name,
                    init=IRCast(
                        registration_type,
                        IRCall("__btrc_safe_calloc", [IRLiteral("1"), IRSizeof(CType(f"struct {registration_name}"))]),
                    ),
                ),
                token_slot,
                self._boundary.protect_slot(token_slot, token_type),
                context_slot,
                self._boundary.protect_slot(context_slot, context_type),
                IRExprStmt(IRCall(f"{context_symbol}_activate", [context_value, scope])),
                IRVarDecl(
                    holder_type,
                    holder.name,
                    init=IRCast(
                        holder_type,
                        IRCall("__btrc_safe_calloc", [IRLiteral("1"), IRSizeof(CType(f"struct {holder_name}"))]),
                    ),
                ),
                IRExprStmt(IRCall("btrcJavaNativesOpened", [])),
                IRAssign(IRFieldAccess(holder, "thread", arrow=True), on_thread),
                IRAssign(registered, IRLiteral("true")),
                # The holder's one external claim on the context.
                IRExprStmt(self._lifetime.retain_value(context_value, context_type)),
                IRAssign(IRFieldAccess(holder, "context", arrow=True), IRCast(CType("void*"), context_value)),
                IRAssign(IRFieldAccess(registration, "holder", arrow=True), holder),
                # Publication: the class's binding pins the holder.
                locked("pthread_mutex_lock"),
                race,
                IRAssign(current, holder),
                IRAssign(pins, IRLiteral("1u")),
                locked("pthread_mutex_unlock"),
                IRExprStmt(IRCall(f"{context_symbol}_publish", [context_value, IRVar(token_slot.name)])),
            ]
        )
        release_locals = []
        token_release = self._lifetime.release_and_clear(
            IRVar(token_slot.name), token_type, release_locals, token_c.text
        )
        body.extend(
            [*release_locals, *(IRExprStmt(value) for value in token_release), *cleanup, IRReturn(context_value)]
        )
        define(name, context_c, parameters, body)

    def _java_native_thunk(self, natives, method, signature, prefix, holder_type, context_type, define):
        """One native's thunk: pin, install the env, frame, convert, enter the receiver, convert back.

        Arguments convert before BTRC is entered: an object to a new global
        reference, a string to a BTRC string; a JNI failure returns to Java
        with its exception pending, after releasing what it converted. Inside
        the callback boundary the global references become owners and the
        receiver is entered through the context. A BTRC exception escaping the
        receiver has run its cleanups and, with failure = "throw", is raised
        as java.lang.RuntimeException carrying its message (F1, reversed).
        """
        name = f"{prefix}_{method.name}"
        what = f"Java natives {natives.class_name}.{method.name}{method.descriptor}"
        context_c = CType(self._types.render(context_type))
        context_symbol = context_c.text.removesuffix("*").strip()
        receiver_type = context_type.generic_args[0]
        holder = IRVar("holder")
        context = IRCast(context_c, IRFieldAccess(holder, "context", arrow=True))
        environment = IRVar(self._JAVA_ENVIRONMENT)
        previous = IRVar("__btrc_java_previous")
        target = IRVar("__btrc_java_target")
        params = [
            IRParam(CType("JNIEnv*"), "env"),
            IRParam(CType("jclass" if method.static_member else "jobject"), target.name),
        ]
        kinds = list(method.parameters)
        values = [target] if not method.static_member else []
        if not method.static_member:
            kinds.insert(0, "object")
        for index, kind in enumerate(method.parameters):
            native_type = (
                f"{self._JAVA_VALUES[kind[1]][1]}Array" if kind.startswith("[") else self._JAVA_VALUES[kind][1]
            )
            params.append(IRParam(CType(native_type), f"argument{index}"))
            values.append(IRVar(f"argument{index}"))
        value_types = [parameter.type for parameter in signature.params]
        result_c = CType(self._JAVA_VALUES[method.result][1])
        zero = (
            None
            if method.result == "V"
            else IRLiteral("NULL")
            if method.result in ("string", "object")
            else IRCast(result_c, IRLiteral("0"))
        )
        unpin = IRExprStmt(IRCall(f"{prefix}_unpin", [holder]))
        restore = IRExprStmt(IRCall("btrcJavaLeave", [previous]))

        def pop_frame():
            return IRExprStmt(self._java_env_call("PopLocalFrame", IRLiteral("NULL")))

        def to_java(undo):
            """Back to Java with its exception pending, after unwinding what this call made."""
            return IRBlock([*undo, pop_frame(), unpin, restore, IRReturn(zero)])

        body = [] if not method.static_member else [IRExprStmt(IRCast(CType("void"), target))]
        body.extend(
            [
                IRVarDecl(
                    holder_type, holder.name, init=IRCall(f"{prefix}_pin", [IRVar("env"), IRLiteral(json.dumps(what))])
                ),
                IRIf(IRBinOp(holder, "==", IRLiteral("NULL")), IRBlock([IRReturn(zero)])),
                # The environment Java called with is the thread's for the call.
                IRVarDecl(CType("JNIEnv*"), previous.name, init=IRCall("btrcJavaEnter", [IRVar("env")])),
                IRVarDecl(CType("JNIEnv*"), self._JAVA_ENVIRONMENT, init=IRCall("btrcJavaEnvironment", [])),
                IRIf(
                    IRBinOp(self._java_env_call("PushLocalFrame", IRLiteral("2")), "!=", IRLiteral("0")),
                    IRBlock([unpin, restore, IRReturn(zero)]),
                ),
                *self._java_frame_slot(),
            ]
        )
        undo = []
        converted = []
        strings = {}
        # (array, elements, family, writable) of each borrowed span.
        spans = []
        string_type = TypeExpr(base="string", is_nullable=True, pointer_depth=1)
        for position, (kind, value) in enumerate(zip(kinds, values, strict=True)):
            if kind == "object":
                reference = IRVar(f"__btrc_java_global_{position}")
                body.extend(
                    [
                        IRVarDecl(CType("jobject"), reference.name, init=IRLiteral("NULL")),
                        IRIf(
                            IRBinOp(value, "!=", IRLiteral("NULL")),
                            IRBlock(
                                [
                                    IRAssign(reference, self._java_env_call("NewGlobalRef", value)),
                                    IRIf(self._java_env_call("ExceptionCheck"), to_java(list(undo))),
                                    self._boundary.native_null_guard(
                                        reference, f"{what}: no memory for a global reference"
                                    ),
                                ]
                            ),
                        ),
                    ]
                )
                undo.insert(
                    0,
                    IRIf(
                        IRBinOp(reference, "!=", IRLiteral("NULL")),
                        IRBlock([IRExprStmt(self._java_env_call("DeleteGlobalRef", reference))]),
                    ),
                )
                converted.append(reference)
            elif kind == "string":
                self._session.require_helper("__btrc_string_adopt")
                text = IRVarDecl(CType("char*"), f"__btrc_java_text_{position}", init=IRLiteral("NULL"))
                body.extend(
                    [
                        text,
                        IRIf(
                            IRBinOp(value, "!=", IRLiteral("NULL")),
                            IRBlock(
                                [
                                    IRAssign(IRVar(text.name), IRCall("btrcJavaCopyString", [environment, value])),
                                    IRIf(self._java_env_call("ExceptionCheck"), to_java(list(undo))),
                                    IRAssign(
                                        IRVar(text.name),
                                        IRCall(
                                            "__btrc_string_adopt", [IRVar(text.name)], helper_ref="__btrc_string_adopt"
                                        ),
                                    ),
                                ]
                            ),
                        ),
                    ]
                )
                undo.insert(0, IRExprStmt(self._lifetime.release_value(IRVar(text.name), string_type)))
                strings[position] = text
                converted.append(IRVar(text.name))
            elif kind.startswith("["):
                # A borrowed span: the array's elements for the call, released
                # with JNI_ABORT unless writable (rule "Arrays"); a null array
                # has no span, so Java gets a NullPointerException instead.
                argument = position - (0 if method.static_member else 1)
                family, element = self._JAVA_VALUES[kind[1]][0], self._JAVA_VALUES[kind[1]][1]
                elements = IRVar(f"__btrc_java_elements_{position}")
                count = IRVar(f"__btrc_java_count_{position}")
                span = IRVar(f"__btrc_java_span_{position}")
                span_type = value_types[position]
                data_type = TypeExpr(
                    base=span_type.generic_args[0].base, is_const=span_type.generic_args[0].is_const, pointer_depth=1
                )
                refused_null = IRBlock(
                    [
                        *undo,
                        IRExprStmt(
                            IRCall(
                                "btrcJavaThrow",
                                [
                                    IRVar("env"),
                                    IRLiteral('"java/lang/NullPointerException"'),
                                    IRLiteral(json.dumps(f"{what}: argument{argument} is null")),
                                ],
                            )
                        ),
                        pop_frame(),
                        unpin,
                        restore,
                        IRReturn(zero),
                    ]
                )
                body.extend(
                    [
                        IRIf(IRBinOp(value, "==", IRLiteral("NULL")), refused_null),
                        IRVarDecl(CType("jsize"), count.name, init=self._java_env_call("GetArrayLength", value)),
                        IRIf(self._java_env_call("ExceptionCheck"), to_java(list(undo))),
                        IRVarDecl(
                            CType(f"{element}*"),
                            elements.name,
                            init=self._java_env_call(f"Get{family}ArrayElements", value, IRLiteral("NULL")),
                        ),
                        IRIf(self._java_env_call("ExceptionCheck"), to_java(list(undo))),
                        self._boundary.native_null_guard(elements, f"{what}: Get{family}ArrayElements returned null"),
                        IRVarDecl(CType(self._types.render(span_type)), span.name),
                        IRAssign(IRFieldAccess(span, "data"), IRCast(CType(self._types.render(data_type)), elements)),
                        IRAssign(IRFieldAccess(span, "length"), IRCast(CType("size_t"), count)),
                    ]
                )
                undo.insert(
                    0,
                    IRExprStmt(
                        self._java_env_call(f"Release{family}ArrayElements", value, elements, IRLiteral("JNI_ABORT"))
                    ),
                )
                spans.append((value, elements, family, argument in method.writable))
                converted.append(span)
            else:
                converted.append(value)
        admitted = IRVar("__btrc_java_admitted")
        if natives.failure == "throw":
            body.append(IRVarDecl(CType("int"), admitted.name, init=IRLiteral("0"), is_volatile=True))
        cleanup = self._boundary.native_cleanup_scope(params, body)
        # Inside the boundary: owners and strings protected first, then the receiver.
        inner = []
        arguments = []
        managed = []
        for position, (kind, value_type, value) in enumerate(zip(kinds, value_types, converted, strict=True)):
            if kind == "object":
                owner_type = TypeExpr(base=value_type.base, is_nullable=True, pointer_depth=1)
                slot = IRVarDecl(
                    CType(self._types.render(owner_type)), f"__btrc_java_object_{position}", init=IRLiteral("NULL")
                )
                owner = IRVar(slot.name)
                inner.extend(
                    [
                        slot,
                        self._boundary.protect_slot(slot, owner_type),
                        IRIf(
                            IRBinOp(value, "!=", IRLiteral("NULL")),
                            IRBlock(
                                [
                                    IRAssign(owner, IRCall(f"__btrc_unique_{value_type.base}_new", [])),
                                    IRAssign(IRFieldAccess(owner, "value", arrow=True), value),
                                    IRExprStmt(IRCall("btrcJavaClaim", [])),
                                ]
                            ),
                        ),
                    ]
                )
                arguments.append(owner)
                managed.append((owner, owner_type))
            elif kind == "string":
                inner.append(self._boundary.protect_slot(strings[position], string_type))
                arguments.append(value)
                managed.append((value, string_type))
            elif kind.startswith("["):
                arguments.append(value)
            else:
                arguments.append(IRCast(CType(self._types.render(value_type)), value))
        receiver_slot = IRVarDecl(
            CType(self._types.render(receiver_type)), "receiver", init=IRCall(f"{context_symbol}_enter", [context])
        )
        receiver = IRVar(receiver_slot.name)
        inner.extend([receiver_slot, self._boundary.protect_slot(receiver_slot, receiver_type)])
        result_type = signature.return_type
        result = IRVar("__btrc_java_value")
        returns_managed = method.result in ("string", "object")
        if method.result != "V":
            result_slot = IRVarDecl(
                CType(self._types.render(result_type)),
                result.name,
                init=IRLiteral("NULL")
                if returns_managed
                else IRCast(CType(self._types.render(result_type)), IRLiteral("0")),
            )
            inner.append(result_slot)
            if returns_managed:
                inner.append(self._boundary.protect_slot(result_slot, result_type))
        entered = IRVar("__btrc_java_entered")
        inner.append(IRVarDecl(CType("bool"), entered.name, init=IRBinOp(receiver, "!=", IRLiteral("NULL"))))
        call = IRCall(f"{natives.interface}_{method.name}", [receiver, *arguments])
        inner.append(
            IRIf(
                entered,
                IRBlock(
                    [
                        *([IRAssign(admitted, IRLiteral("1"))] if natives.failure == "throw" else []),
                        IRAssign(result, call) if method.result != "V" else IRExprStmt(call),
                        IRExprStmt(IRCall(f"{context_symbol}_leave", [context])),
                        *([IRAssign(admitted, IRLiteral("0"))] if natives.failure == "throw" else []),
                    ]
                ),
            )
        )

        def release_spans(committed):
            """Each borrowed span's release: a writable one copies back once the receiver ran."""
            return [
                IRExprStmt(
                    self._java_env_call(
                        f"Release{family}ArrayElements",
                        array,
                        elements,
                        IRTernary(committed, IRLiteral("0"), IRLiteral("JNI_ABORT"))
                        if writable
                        else IRLiteral("JNI_ABORT"),
                    )
                )
                for array, elements, family, writable in spans
            ]

        inner.extend(release_spans(entered))
        release_locals = []
        releases = [
            *self._lifetime.release_and_clear(
                receiver, receiver_type, release_locals, self._types.render(receiver_type)
            ),
        ]
        for value, value_type in managed:
            releases.extend(
                self._lifetime.release_and_clear(value, value_type, release_locals, self._types.render(value_type))
            )
        inner.extend([*release_locals, *(IRExprStmt(value) for value in releases)])
        result_locals = []
        result_release = (
            [
                IRExprStmt(value)
                for value in self._lifetime.release_and_clear(
                    result, result_type, result_locals, self._types.render(result_type)
                )
            ]
            if returns_managed
            else []
        )
        leaving = [*cleanup, *self._exceptions.leave_callback()]
        out = IRVar("__btrc_java_out")
        if method.result == "string":
            inner.extend(
                [
                    *result_locals,
                    IRVarDecl(CType("jstring"), out.name, init=IRLiteral("NULL")),
                    IRIf(
                        IRBinOp(result, "!=", IRLiteral("NULL")),
                        IRBlock(
                            [
                                IRAssign(out, IRCall("btrcJavaNewString", [environment, result])),
                                IRIf(self._java_env_call("ExceptionCheck"), to_java([*result_release, *leaving])),
                            ]
                        ),
                    ),
                    *result_release,
                ]
            )
        elif method.result == "object":
            prefix_owner = f"__btrc_unique_{result_type.base}"
            inner.extend(
                [
                    *result_locals,
                    IRVarDecl(CType("jobject"), out.name, init=IRLiteral("NULL")),
                    IRIf(
                        IRBinOp(result, "!=", IRLiteral("NULL")),
                        IRBlock(
                            [
                                IRExprStmt(self._lifetime.retain_value(result, result_type)),
                                IRExprStmt(IRCall(prefix_owner + "_begin_borrow", [result])),
                                IRAssign(
                                    out, self._java_env_call("NewLocalRef", IRFieldAccess(result, "value", arrow=True))
                                ),
                                IRIf(
                                    self._java_env_call("ExceptionCheck"),
                                    to_java(
                                        [
                                            IRExprStmt(IRCall(prefix_owner + "_end_borrow", [result])),
                                            *result_release,
                                            *leaving,
                                        ]
                                    ),
                                ),
                                IRExprStmt(IRCall(prefix_owner + "_end_borrow", [result])),
                            ]
                        ),
                    ),
                    *result_release,
                ]
            )
        inner.extend(leaving)
        refused = IRBlock(
            [
                pop_frame(),
                unpin,
                restore,
                IRExprStmt(
                    IRCall(
                        "btrcJavaThrow",
                        [
                            IRVar("env"),
                            IRLiteral('"java/lang/IllegalStateException"'),
                            IRLiteral(json.dumps(f"Java natives {natives.class_name} are not registered")),
                        ],
                    )
                ),
                IRReturn(zero),
            ]
        )
        inner.append(IRIf(IRUnaryOp(op="!", operand=entered), refused))
        returned = IRVar("__btrc_java_returned")
        if returns_managed:
            inner.append(
                IRVarDecl(
                    result_c,
                    returned.name,
                    init=IRCast(result_c, self._java_env_call("PopLocalFrame", out)),
                )
            )
        else:
            if method.result != "V":
                inner.append(IRVarDecl(result_c, returned.name, init=IRCast(result_c, result)))
            inner.append(pop_frame())
        inner.extend([unpin, restore, IRReturn(returned if method.result != "V" else None)])
        failure = None
        if natives.failure == "throw":
            message = IRVar("__btrc_java_failure")
            failure = IRBlock(
                [
                    # The exception ran its cleanups and popped the boundary's frame.
                    IRIf(
                        admitted,
                        IRBlock(
                            [
                                self._exceptions.native_callback_boundary(
                                    IRBlock(
                                        [
                                            IRExprStmt(IRCall(f"{context_symbol}_leave", [context])),
                                            *self._exceptions.leave_callback(),
                                        ]
                                    )
                                )
                            ]
                        ),
                    ),
                    *release_spans(admitted),
                    IRVarDecl(CType("char"), message.name, array_size=IRLiteral("1024")),
                    IRExprStmt(
                        IRCall(
                            "snprintf",
                            [
                                message,
                                IRSizeof(message),
                                IRLiteral('"%s"'),
                                self._exceptions.native_failure_message(),
                            ],
                        )
                    ),
                    pop_frame(),
                    unpin,
                    restore,
                    IRExprStmt(
                        IRCall("btrcJavaThrow", [IRVar("env"), IRLiteral('"java/lang/RuntimeException"'), message])
                    ),
                    IRReturn(zero),
                ]
            )
        body.append(self._exceptions.native_callback_boundary(IRBlock(inner), failure))
        define(name, result_c, params, body)
        return name
