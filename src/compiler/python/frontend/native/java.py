"""Java declaration import owner."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import TYPE_CHECKING, ClassVar

from ...abi.native_generated import (
    NativeBuiltin,
    NativeJavaArray,
    NativeJavaClass,
    NativeJavaField,
    NativeJavaMethod,
    NativeJavaObject,
)
from ...syntax.ast import generated as ast
from ..packages import NativeResourceBinding
from .models import (
    NativeCallContract,
    NativeImportError,
    NativeJavaMember,
    NativeJavaNative,
    NativeJavaNatives,
)

if TYPE_CHECKING:
    from .state import NativeBindingState
    from .types import NativeTypeImporter


class JavaNativeImporter:
    """Project Java classes, members, arrays, weak references and native registrations."""

    JAVA_PRIMITIVES: ClassVar[Mapping[str, tuple[str, str]]] = {
        "jboolean": ("Z", "bool"),
        "jbyte": ("B", "signed char"),
        "jchar": ("C", "unsigned short"),
        "jshort": ("S", "short"),
        "jint": ("I", "int"),
        "jlong": ("J", "long long"),
        "jfloat": ("F", "float"),
        "jdouble": ("D", "double"),
    }

    # Each primitive array's generated owner, by element descriptor letter
    # (native-interop-ownership.md 2.3, "Arrays").
    JAVA_ARRAYS: ClassVar[Mapping[str, str]] = {
        "Z": "JavaBooleanArray",
        "B": "JavaByteArray",
        "C": "JavaCharArray",
        "S": "JavaShortArray",
        "I": "JavaIntArray",
        "J": "JavaLongArray",
        "F": "JavaFloatArray",
        "D": "JavaDoubleArray",
    }

    def __init__(self, state: NativeBindingState, types: NativeTypeImporter) -> None:
        self._state = state
        self._types = types

    def project_java_classes(self, header, classes):
        """Each selected class is an abstract unique owner of one JNI global reference."""
        for declaration in header.exports:
            if not isinstance(declaration, NativeJavaClass):
                continue
            if declaration.name in classes:
                raise NativeImportError(f"Java class {declaration.name} is selected by two bindings")
            if "$" in declaration.binary_name:
                raise NativeImportError(f"Java nested classes are not projected yet: {declaration.name}")
            if declaration.binary_name == "java/lang/String":
                raise NativeImportError("java.lang.String projects to string, not to a class")
            simple = declaration.binary_name.rsplit("/", 1)[-1]
            for other, (owner, _) in classes.items():
                if owner == simple:
                    raise NativeImportError(
                        f"Java classes {other} and {declaration.name} project to the same BTRC name {simple}"
                    )
            classes[declaration.name] = (simple, declaration)
            self._types.add(
                simple,
                ast.ClassDecl(
                    name=simple,
                    is_abstract=True,
                    members=[
                        ast.MethodDecl(name="close", return_type=ast.TypeExpr(base="void"), access="public"),
                        ast.MethodDecl(name="isOpen", return_type=ast.TypeExpr(base="bool"), access="public"),
                    ],
                ),
                ("java-class", declaration.identity),
                type_spelling="jobject",
                resource=NativeResourceBinding(simple, "unique", "", ""),
            )

    def _java_value(self, native, member, classes, *, result=False, span=None):
        """A Java value's kind and BTRC type; a selected class is a nullable owner.

        A primitive array is a nullable owner of its generated array class,
        except a natives parameter (`span` is whether it is writable), which
        is a borrowed Span of its elements whose kind is its descriptor.
        """
        if isinstance(native, NativeBuiltin):
            if result and native.name == "void":
                return "V", ast.TypeExpr(base="void")
            if native.name not in self.JAVA_PRIMITIVES:
                raise NativeImportError(f"Java member {member} uses unsupported type {native.name}")
            kind, base = self.JAVA_PRIMITIVES[native.name]
            return kind, ast.TypeExpr(base=base)
        if isinstance(native, NativeJavaArray):
            element = native.element
            if not isinstance(element, NativeBuiltin) or element.name not in self.JAVA_PRIMITIVES:
                raise NativeImportError(f"Java arrays of objects or arrays are not projected yet: {member}")
            letter, base = self.JAVA_PRIMITIVES[element.name]
            if span is not None:
                elements = ast.TypeExpr(base=base, is_const=not span)
                return f"[{letter}", ast.TypeExpr(base="Span", generic_args=[elements])
            return "object", ast.TypeExpr(
                base=self._project_java_array(letter, classes), is_nullable=True, pointer_depth=1
            )
        if not isinstance(native, NativeJavaObject):
            raise NativeImportError(f"Java member {member} uses an unsupported type")
        if native.binary_name == "java/lang/String":
            return "string", ast.TypeExpr(base="string", is_nullable=True, pointer_depth=1)
        if native.name not in classes:
            raise NativeImportError(f"Java member {member} uses unselected class {native.name}")
        return "object", ast.TypeExpr(base=classes[native.name][0], is_nullable=True, pointer_depth=1)

    def _project_java_generated(self, name, subject, classes, spelling, identity, members):
        """A generated Java resource: a unique owner of one JNI reference and its generated members.

        Each member is (kind, name, static, parameters, return type,
        parameter kinds, result kind); its adapter is generated from the kind
        (native-interop-ownership.md section 2.3).
        """
        for other, (owner, _) in classes.items():
            if owner == name:
                raise NativeImportError(f"Java class {other} and {subject} project to the same BTRC name {name}")
        declaration = ast.ClassDecl(
            name=name,
            is_abstract=True,
            members=[
                ast.MethodDecl(name="close", return_type=ast.TypeExpr(base="void"), access="public"),
                ast.MethodDecl(name="isOpen", return_type=ast.TypeExpr(base="bool"), access="public"),
            ],
        )
        self._types.add(
            name,
            declaration,
            identity,
            type_spelling=spelling,
            resource=NativeResourceBinding(name, "unique", "", ""),
        )
        declaration = self._state.declarations[(str(self._state.origin), name)]
        binary_name, descriptor = identity[1], identity[1] if identity[0] == "java-array" else ""
        for kind, member, static, parameters, return_type, kinds, result in members:
            declaration.source_file.methods[member] = NativeCallContract(
                java_member=NativeJavaMember(
                    kind, name, binary_name, "", descriptor, binary_name, static, kinds, result
                )
            )
            declaration.members.append(
                ast.MethodDecl(
                    access="class" if static else "public",
                    name=member,
                    return_type=return_type,
                    params=list(parameters),
                )
            )

    def _project_java_array(self, letter, classes):
        """The owner of one primitive array kind, projected the first time a member uses it.

        create copies a Span into a new Java array through Set<X>ArrayRegion;
        read and write copy a Span's elements out of and into it through
        Get<X>ArrayRegion and Set<X>ArrayRegion, from `start`
        (native-interop-ownership.md section 2.3, "Arrays").
        """
        name = self.JAVA_ARRAYS[letter]
        if letter in self._state.java_arrays:
            return name
        self._state.java_arrays[letter] = name
        base = next(base for code, base in self.JAVA_PRIMITIVES.values() if code == letter)
        spelling = next(native for native, (code, _) in self.JAVA_PRIMITIVES.items() if code == letter) + "Array"

        def elements(read_only):
            return ast.Param(
                name="elements",
                type=ast.TypeExpr(base="Span", generic_args=[ast.TypeExpr(base=base, is_const=read_only)]),
            )

        start = ast.Param(name="start", type=ast.TypeExpr(base="int"))
        void = ast.TypeExpr(base="void")
        self._project_java_generated(
            name,
            f"[{letter}",
            classes,
            spelling,
            ("java-array", f"[{letter}"),
            [
                ("array-create", "create", True, [elements(True)], ast.TypeExpr(base=name), ("span",), "object"),
                ("array-length", "length", False, [], ast.TypeExpr(base="int"), (), "I"),
                ("array-read", "read", False, [start, elements(False)], void, ("I", "span"), "V"),
                ("array-write", "write", False, [start, elements(True)], void, ("I", "span"), "V"),
            ],
        )
        return name

    def project_java_weak(self, class_name, classes):
        """JavaWeak<Class>: a unique owner of one weak global reference to an object of a selected class.

        create(referent) takes NewWeakGlobalRef of a live owner; get() returns
        a new owner of a new global reference (NewLocalRef, then a null check,
        then NewGlobalRef), or null once the object has been collected
        (native-interop-ownership.md section 2.3, "Global refs").
        """
        simple, owner_class = classes[class_name]
        name = f"JavaWeak{simple}"
        self._project_java_generated(
            name,
            f"the weak reference class of {class_name}",
            classes,
            "jweak",
            ("java-weak", owner_class.binary_name),
            [
                (
                    "weak-create",
                    "create",
                    True,
                    [ast.Param(name="referent", type=ast.TypeExpr(base=simple))],
                    ast.TypeExpr(base=name),
                    ("object",),
                    "object",
                ),
                (
                    "weak-get",
                    "get",
                    False,
                    [],
                    ast.TypeExpr(base=simple, is_nullable=True, pointer_depth=1),
                    (),
                    "object",
                ),
            ],
        )

    def project_java_members(self, header, classes, selected, executors):
        """Constructors, methods and fields of the selected classes, by JNI descriptor.

        A constructor is the class method create(); a static member is a class
        method; a field is a getter named for it plus set<Field> unless final.
        A native method only a natives registration names is not callable.
        A member of a class whose executor is "main" checks its thread.
        """
        projected = {}
        for declaration in header.exports:
            if isinstance(declaration, NativeJavaClass):
                continue
            if not isinstance(declaration, (NativeJavaMethod, NativeJavaField)):
                raise NativeImportError("Java class documents declare only classes, methods and fields")
            if declaration.name not in selected:
                continue
            simple, owner_class = classes[declaration.owner]
            owner = self._state.declarations[(str(self._state.origin), simple)]
            names = projected.setdefault(
                simple, {"close": f"{declaration.owner}.close", "isOpen": f"{declaration.owner}.isOpen"}
            )
            static = declaration.static_member
            access = "class" if static else "public"
            if isinstance(declaration, NativeJavaMethod):
                values = [
                    self._java_value(parameter, declaration.name, classes)
                    for parameter in declaration.signature.parameters
                ]
                kinds = tuple(kind for kind, _ in values)
                parameters = [
                    ast.Param(name=f"argument{index}", type=value_type) for index, (_, value_type) in enumerate(values)
                ]
                if declaration.constructor:
                    if owner_class.interface_class or owner_class.abstract_class:
                        raise NativeImportError(
                            f"Java constructor {declaration.name} cannot create an abstract class or interface"
                        )
                    shapes = [
                        ("constructor", "create", "class", kinds, "object", ast.TypeExpr(base=simple), parameters)
                    ]
                else:
                    result, return_type = self._java_value(
                        declaration.signature.return_type, declaration.name, classes, result=True
                    )
                    shapes = [("method", declaration.method_name, access, kinds, result, return_type, parameters)]
                member_name = declaration.method_name
            else:
                kind, value_type = self._java_value(declaration.value_type, declaration.name, classes)
                member_name = declaration.field_name
                shapes = [("getter", member_name, access, (), kind, value_type, [])]
                if not declaration.read_only:
                    setter = "set" + member_name[:1].upper() + member_name[1:]
                    value = ast.Param(name="value", type=replace(value_type))
                    shapes.append(("setter", setter, access, (kind,), "V", ast.TypeExpr(base="void"), [value]))
            for role, name, member_access, kinds, result, return_type, parameters in shapes:
                if name in names:
                    raise NativeImportError(
                        f"Java members {names[name]} and {declaration.name} project to the same BTRC name {name}"
                    )
                names[name] = declaration.name
                member = NativeJavaMember(
                    role,
                    simple,
                    owner_class.binary_name,
                    member_name,
                    declaration.descriptor,
                    declaration.identity,
                    static,
                    kinds,
                    result,
                    executors.get(declaration.owner, ""),
                )
                owner.source_file.methods[name] = NativeCallContract(java_member=member)
                owner.members.append(
                    ast.MethodDecl(access=member_access, name=name, return_type=return_type, params=list(parameters))
                )

    def project_java_natives(self, binding, header, classes):
        """Each natives registration: its receiver interface and its registration factory (M2, R3).

        Every method must be one of the class's ACC_NATIVE methods and becomes
        the interface method of its Java name. Parameters and results project
        as for calls into Java; an instance method's own object reaches the
        receiver first, as an owner of its class. The factory takes the
        receiver and a CallbackScope and returns the registration
        (native-interop-ownership.md section 2.3, "Java -> btrc").
        """
        exports = {declaration.name: declaration for declaration in header.exports}
        for natives in binding.java_natives:
            if natives.class_name not in classes:
                raise NativeImportError(f"Java natives {natives.class_name} require a class the reader reports")
            simple, owner_class = classes[natives.class_name]
            signatures, methods, names = [], [], {}
            for method in natives.methods:
                symbol = f"{natives.class_name}.{method}"
                declaration = exports.get(symbol)
                if not isinstance(declaration, NativeJavaMethod) or declaration.constructor:
                    raise NativeImportError(f"Java natives method {symbol} is not a method the reader reports")
                if not declaration.native_method:
                    raise NativeImportError(f"Java RegisterNatives target {symbol} is not ACC_NATIVE")
                writable = sorted(
                    int(index)
                    for entry in natives.writable_arrays
                    for named, _, index in (entry.rpartition(".argument"),)
                    if named == method
                )
                values = [
                    self._java_value(parameter, symbol, classes, span=position in writable)
                    for position, parameter in enumerate(declaration.signature.parameters)
                ]
                for position in writable:
                    if position >= len(values) or not values[position][0].startswith("["):
                        raise NativeImportError(
                            f"Java natives {symbol}: argument{position} is not a primitive array parameter, "
                            "so writable-arrays cannot name it"
                        )
                result, return_type = self._java_value(declaration.signature.return_type, symbol, classes, result=True)
                name = declaration.method_name
                if name in names:
                    raise NativeImportError(
                        f"Java natives {names[name]} and {symbol} project to the same BTRC name {name}"
                    )
                names[name] = symbol
                parameters = [
                    ast.Param(name=f"argument{index}", type=value_type) for index, (_, value_type) in enumerate(values)
                ]
                if not declaration.static_member:
                    parameters.insert(0, ast.Param(name="instance", type=ast.TypeExpr(base=simple)))
                signatures.append(ast.MethodSig(name=name, return_type=return_type, params=parameters))
                methods.append(
                    NativeJavaNative(
                        name,
                        declaration.descriptor,
                        declaration.identity,
                        declaration.static_member,
                        tuple(kind for kind, _ in values),
                        result,
                        tuple(writable),
                    )
                )
            self._types.add(
                natives.interface,
                ast.InterfaceDecl(name=natives.interface, methods=signatures),
                ("java-natives", owner_class.identity, tuple(method.identity for method in methods)),
            )
            projection = NativeJavaNatives(
                simple,
                owner_class.binary_name,
                natives.class_name,
                natives.interface,
                natives.failure,
                tuple(methods),
                natives.executor,
            )
            token = ast.TypeExpr(
                base="OwnedClosure",
                generic_args=[
                    ast.TypeExpr(
                        base="__fn_ptr",
                        generic_args=[ast.TypeExpr(base="void"), ast.TypeExpr(base="void", pointer_depth=1)],
                    )
                ],
            )
            parameters = [
                ast.Param(type=ast.TypeExpr(base=natives.interface), name="receiver"),
                ast.Param(type=ast.TypeExpr(base="CallbackScope"), name="scope"),
            ]
            factory = ast.FunctionDecl(
                name=natives.name,
                return_type=ast.TypeExpr(
                    base="CallbackContext", generic_args=[ast.TypeExpr(base=natives.interface), token]
                ),
                params=parameters,
                body=None,
            )
            contract = NativeCallContract(
                tuple(True for _ in parameters),
                True,
                tuple(False for _ in parameters),
                False,
                resource_parameters=tuple("" for _ in parameters),
                java_natives=projection,
            )
            self._types.add(
                natives.name, factory, ("java-natives-factory", owner_class.identity), call_contract=contract
            )
