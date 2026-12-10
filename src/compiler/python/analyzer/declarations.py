"""Declaration registration, policy, hierarchy, and body ownership."""

from __future__ import annotations

import copy
import sys
from dataclasses import fields, is_dataclass, replace
from types import MappingProxyType

from src.compiler.python.abi.declarations import AbiType
from src.compiler.python.abi.hosted import HOSTED_ABI
from src.compiler.python.analyzer.ownership import OwnershipAnalyzer
from src.compiler.python.analyzer.program import (
    AnalysisContext,
    AnalysisSession,
    AnalyzedProgram,
    ClassInfo,
    DeclarationIndex,
    InterfaceInfo,
    SourceMacroNamespace,
    SymbolInfo,
)
from src.compiler.python.analyzer.types import TypeIdentity, TypeShapeError, TypeSystem
from src.compiler.python.frontend.sources import CompilerStdlibSource, SourceMacroRules
from src.compiler.python.gpu.catalog import GpuCatalog
from src.compiler.python.syntax.ast.generated import (
    AnnotationDecl,
    AssignExpr,
    BinaryExpr,
    Block,
    BoolLiteral,
    BraceInitializer,
    CallExpr,
    CastExpr,
    CForStmt,
    CharLiteral,
    ClassDecl,
    CommaExpr,
    Decorator,
    DoWhileStmt,
    ElseBlock,
    ElseIf,
    EnumDecl,
    ExprStmt,
    FieldAccessExpr,
    FieldDecl,
    FloatLiteral,
    ForInitExpr,
    ForInitVar,
    ForInStmt,
    FStringExpr,
    FStringLiteral,
    FunctionDecl,
    GenericTypeRef,
    GotoStmt,
    Identifier,
    IfStmt,
    IndexExpr,
    InterfaceDecl,
    IntLiteral,
    LabelStmt,
    LambdaBlock,
    LambdaExpr,
    LambdaExprBody,
    ListLiteral,
    MapLiteral,
    MethodDecl,
    MethodSig,
    NewExpr,
    NullLiteral,
    ParallelForStmt,
    Param,
    PreprocessorDirective,
    Program,
    PropertyDecl,
    ReturnStmt,
    RichEnumDecl,
    SelfExpr,
    StringConcat,
    StringLiteral,
    StructDecl,
    SwitchStmt,
    TernaryExpr,
    ThrowStmt,
    TryCatchStmt,
    TupleLiteral,
    TypedefDecl,
    TypeExpr,
    UnaryExpr,
    VarDeclStmt,
    WhileStmt,
)
from src.compiler.python.syntax.tokens import SourceSymbolDirective

from ..frontend.native.models import NativeHeaderSource
from .value_generics import ValueGenericEvaluator


class EnumRegistrar:
    def __init__(
        self,
        registry: DeclarationRegistry,
        names: TopLevelRegistrar,
        context: AnalysisContext,
        index: DeclarationIndex,
    ) -> None:
        self.registry = registry
        self.names = names
        self.context = context
        self.index = index

    def register_simple(self, declaration) -> None:
        registry = self.registry
        context = self.context
        policy = registry
        if not declaration.values:
            context.error(
                f"Enum '{declaration.name or '<anonymous>'}' requires at least one value",
                declaration.line,
                declaration.col,
            )
        if declaration.name:
            self.names.claim_name(
                declaration.name,
                "enum",
                declaration.name_line or declaration.line,
                declaration.name_col or declaration.col,
            )
            self.index.declared_type_names.add(declaration.name)
        values = []
        seen = set()
        for value in declaration.values:
            valid_name = policy.validate_name(
                value.name, "Enum value", value.line, value.col, c_name_generated=bool(declaration.name)
            )
            if valid_name and (not declaration.name) and HOSTED_ABI.owned_name(value.name):
                context.error(
                    f"Enum value name '{value.name}' collides with a compiler-owned hosted C symbol",
                    value.line,
                    value.col,
                )
            if value.name in seen:
                context.error(
                    f"Duplicate enum value '{value.name}' in enum '{declaration.name}'", value.line, value.col
                )
            seen.add(value.name)
            values.append(value.name)
            self.index.enum_member_owners.setdefault(value.name, set()).add(declaration.name)
            if not declaration.name:
                self.names.claim_name(value.name, "anonymous enum value", value.line, value.col)
        key = declaration.name or ""
        if key in self.index.enum_table and declaration.name:
            return
        if declaration.name:
            self.index.enum_table[key] = values
            self.names.alias_tag(declaration)
        else:
            self.index.enum_table.setdefault("", []).extend(values)

    def register_rich(self, declaration) -> None:
        registry = self.registry
        context = self.context
        policy = registry
        if not declaration.variants:
            context.error(
                f"Rich enum '{declaration.name}' requires at least one variant", declaration.line, declaration.col
            )
        self.names.claim_name(
            declaration.name, "enum", declaration.name_line or declaration.line, declaration.name_col or declaration.col
        )
        self.index.declared_type_names.add(declaration.name)
        variants = set()
        for variant in declaration.variants:
            policy.validate_name(variant.name, "Rich-enum variant", variant.line, variant.col, c_name_generated=True)
            if variant.name in variants:
                context.error(
                    f"Duplicate variant '{variant.name}' in rich enum '{declaration.name}'", variant.line, variant.col
                )
            variants.add(variant.name)
            policy.validate_parameter_names(variant.params, f"rich-enum variant '{declaration.name}.{variant.name}'")
        self.index.rich_enum_table[declaration.name] = declaration


class InheritanceResolver:
    def __init__(
        self,
        registry: DeclarationRegistry,
        context: AnalysisContext,
        index: DeclarationIndex,
    ) -> None:
        self.registry = registry
        self.context = context
        self.index = index

    def resolve(self, pre_resolved_classes=frozenset()) -> None:
        order: list[str] = []
        visiting: set[str] = set()
        done: set[str] = set()

        def visit(name: str) -> None:
            if name in done or name in visiting:
                return
            visiting.add(name)
            info = self.index.class_table.get(name)
            if info and info.parent and (info.parent in self.index.class_table):
                visit(info.parent)
            visiting.discard(name)
            done.add(name)
            order.append(name)

        for name in self.index.class_table:
            visit(name)
        for name in order:
            info = self.index.class_table[name]
            if id(info) not in pre_resolved_classes:
                self._merge_parent(info)

    def claim_member_name(self, declaration, member, kind, declared) -> None:
        existing = declared.get(member.name)
        if existing and existing != kind and ("property" in (existing, kind)):
            self.context.error(
                f"Member '{member.name}' in class '{declaration.name}' is declared as both {existing} and {kind}",
                member.line,
                member.col,
            )
        declared[member.name] = kind

    def _merge_parent(self, info) -> None:
        registry = self.registry
        if not info.parent or info.parent not in self.index.class_table:
            return
        parent = self.index.class_table[info.parent]
        registry.validate_inherited_member_names(info, parent)
        parent_sub = (
            dict(zip(parent.generic_params, info.parent_generic_args))
            if parent.generic_params and len(parent.generic_params) == len(info.parent_generic_args)
            else {}
        )
        parent_fields = (
            {name: registry.substitute_inherited_member(field, parent_sub) for name, field in parent.fields.items()}
            if parent_sub
            else parent.fields
        )
        parent_properties = (
            {name: registry.substitute_inherited_member(prop, parent_sub) for name, prop in parent.properties.items()}
            if parent_sub
            else parent.properties
        )
        own_fields = {name: field for name, field in info.fields.items() if name not in parent_fields}
        info.fields = {**parent_fields, **own_fields}
        own_field_owners = {name: owner for name, owner in info.field_owners.items() if name not in parent_fields}
        info.field_owners = {**parent.field_owners, **own_field_owners}
        inherited_methods = {
            name: (registry.substitute_inherited_member(method, parent_sub) if parent_sub else method)
            for name, method in parent.methods.items()
            if not method.is_constructor
        }
        inherited_method_owners = {
            name: owner for name, owner in parent.method_owners.items() if not parent.methods[name].is_constructor
        }
        info.methods = {**inherited_methods, **info.methods}
        info.method_owners = {**inherited_method_owners, **info.method_owners}
        info.properties = {**parent_properties, **info.properties}
        info.property_owners = {**parent.property_owners, **info.property_owners}
        parent_storage = [
            (
                storage_name,
                parent_fields[member.name]
                if isinstance(member, FieldDecl) and member.name in parent_fields
                else parent_properties.get(member.name, member),
            )
            for storage_name, member in parent.instance_storage
        ]
        parent_storage_names = {name for name, _member in parent_storage}
        info.instance_storage = [
            *parent_storage,
            *(entry for entry in info.instance_storage if entry[0] not in parent_storage_names),
        ]


class SignatureTypePolicy:
    """Own canonical equality and substitution for callable signatures."""

    def __init__(self, context: AnalysisContext, index: DeclarationIndex, type_identity: TypeIdentity) -> None:
        self.context = context
        self.index = index
        self._type_identity = type_identity
        self._reported_shape_errors: set[tuple[str, int, int]] = set()

    def equal(self, left: TypeExpr | None, right: TypeExpr | None) -> bool:
        """Compare signature types after typedef and reference normalization."""
        if left is None or right is None:
            return left is right
        left = self.canonical(left)
        right = self.canonical(right)
        if (
            left.base != right.base
            or self.semantic_pointer_depth(left) != self.semantic_pointer_depth(right)
            or left.is_array != right.is_array
            or (left.is_nullable != right.is_nullable)
            or (left.is_const != right.is_const)
            or (left.is_volatile != right.is_volatile)
        ):
            return False
        left_args = left.generic_args or []
        right_args = right.generic_args or []
        return len(left_args) == len(right_args) and all(
            (self.equal(first, second) for first, second in zip(left_args, right_args))
        )

    def substitute(self, type_expr: TypeExpr | None, substitutions: dict[str, TypeExpr]) -> TypeExpr | None:
        """Substitute signature parameters and report unrepresentable shapes."""
        try:
            return self._type_identity.substitute(type_expr, substitutions, reference_resolver=self.canonical)
        except TypeShapeError as error:
            bad_type = error.type_expr or type_expr
            line = getattr(bad_type, "line", 0) or getattr(type_expr, "line", 0)
            col = getattr(bad_type, "col", 0) or getattr(type_expr, "col", 0)
            marker = (str(error), line, col)
            if marker not in self._reported_shape_errors:
                self._reported_shape_errors.add(marker)
                self.context.error(str(error), line, col)
            return type_expr

    def canonical(self, type_expr: TypeExpr | None) -> TypeExpr | None:
        return TypeSystem.canonical_declaration_type(type_expr, self.index.typedef_table)

    @staticmethod
    def semantic_pointer_depth(type_expr: TypeExpr) -> int:
        depth = type_expr.pointer_depth
        intrinsic_base = type_expr.base in {"string", "Thread", "Mutex", "__fn_ptr", "__realtime_fn_ptr"}
        if TypeSystem.nullable_collapses_reference_layer(type_expr, base_is_reference=intrinsic_base):
            depth -= 1
        if intrinsic_base:
            depth += 1
        elif type_expr.base in {"Vector", "List", "Map", "Set", "Array"} and type_expr.generic_args and (depth == 0):
            depth = 1
        return depth


class SourceMacroDeclarations:
    """Build the analyzer's immutable macro namespace from source order."""

    def __init__(self, context: AnalysisContext) -> None:
        self.context = context

    def collect(self, declarations) -> SourceMacroNamespace:
        """Validate every directive in hoisted program order (M1-M4) and build the namespace."""

        parsed = [
            (declaration, directive)
            for declaration in declarations
            if isinstance(declaration, PreprocessorDirective)
            and (directive := SourceSymbolDirective.parse(declaration.text)) is not None
        ]
        own_definitions = {
            directive.name
            for declaration, directive in parsed
            if directive.operation == "define"
            and not CompilerStdlibSource.authenticated(getattr(declaration, "source_file", None))
        }
        names: set[str] = set()
        undefined: set[str] = set()
        definitions: dict[str, SourceSymbolDirective] = {}
        for declaration, directive in parsed:
            name = directive.name
            define = directive.operation == "define"
            # A refused name is still recorded, so later declarations report
            # their collisions with it.
            refused = self._validate_mutation(declaration, name, define=define)
            if define:
                previous = definitions.get(name)
                if previous is not None and not SourceMacroRules.same_definition(previous, directive):
                    self.context.error(SourceMacroRules.redefinition_message(name), declaration.line, declaration.col)
                names.add(name)
                definitions[name] = directive
                continue
            if refused:
                continue
            if name not in own_definitions:
                self.context.error(
                    f"#undef of '{name}' is not allowed; btrc undefines only macros that its own sources #define",
                    declaration.line,
                    declaration.col,
                )
                continue
            undefined.add(name)
            definitions.pop(name, None)
        return SourceMacroNamespace(names, definitions, undefined)

    def _validate_mutation(self, declaration, name: str, *, define: bool) -> bool:
        """Report a refused ``#define``/``#undef`` name; true when one was refused."""

        message = SourceMacroRules.violation(name, define=define)
        if message is None:
            return False
        self.context.error(message, declaration.line, declaration.col)
        return True


class TopLevelRegistrar:
    # Declarations of a type name; one may not take a built-in GPU type's name (D35).
    TYPE_KINDS = frozenset({"class", "struct", "union", "enum", "typedef", "interface"})

    def __init__(
        self,
        registry: DeclarationRegistry,
        session: AnalysisSession,
        index: DeclarationIndex,
    ) -> None:
        self.registry = registry
        self.session = session
        self.index = index

    def register_struct(self, declaration) -> None:
        registry = self.registry
        keyword = TypeSystem.record_keyword(declaration)
        if not declaration.name:
            self.session.error(f"anonymous {keyword} at top level must be named", declaration.line, declaration.col)
            return
        self.claim_name(
            declaration.name,
            keyword,
            declaration.name_line or declaration.line,
            declaration.name_col or declaration.col,
            allow_same=True,
            trusted_hosted=isinstance(declaration.source_file, NativeHeaderSource)
            or registry.hosted_type_declaration_allowed(declaration),
        )
        self.index.declared_type_names.add(declaration.name)
        if not declaration.is_forward:
            if not TypeSystem.record_declarators(declaration) and not isinstance(
                declaration.source_file, NativeHeaderSource
            ):
                self.session.error(
                    f"{keyword.capitalize()} '{declaration.name}' cannot have an empty body under strict C11",
                    declaration.line,
                    declaration.col,
                )
            seen = set()
            for field in TypeSystem.record_fields(declaration):
                registry.validate_name(field.name, "Struct field", field.line, field.col)
                if field.name in seen:
                    self.session.error(
                        f"Duplicate field '{field.name}' in {keyword} '{declaration.name}'", field.line, field.col
                    )
                seen.add(field.name)
            if declaration.name in self.index.struct_definitions:
                self.session.error(
                    f"Duplicate definition of {keyword} '{declaration.name}'", declaration.line, declaration.col
                )
            else:
                self.index.struct_definitions[declaration.name] = declaration
                self.index.struct_table[declaration.name] = declaration
        elif declaration.name not in self.index.struct_table:
            self.index.struct_table[declaration.name] = declaration
        self.alias_tag(declaration)

    def alias_tag(self, declaration) -> None:
        """Register enum and native record tags in the canonical alias index.

        Source record tags are normalized before registration. Enum tags
        retain their spelling, and native records retain the SDK spelling.
        A key containing a space cannot claim a source name.
        """
        source = declaration.source_file
        if isinstance(declaration, EnumDecl) and not isinstance(source, NativeHeaderSource):
            spelling = f"enum {declaration.name}"
        elif isinstance(source, NativeHeaderSource):
            spelling = source.type_spelling
            if spelling not in (f"struct {declaration.name}", f"union {declaration.name}"):
                return
        else:
            return
        self.index.typedef_table.setdefault(spelling, TypeExpr(base=declaration.name))

    def register_function(self, declaration) -> None:
        registry = self.registry
        self.claim_name(
            declaration.name,
            "function",
            declaration.name_line or declaration.line,
            declaration.name_col or declaration.col,
            allow_same=True,
            trusted_prototype=declaration.body is None,
            c_name_generated=declaration.body is not None,
        )
        registry.validate_parameter_names(declaration.params, f"function '{declaration.name}'")
        existing = self.index.function_table.get(declaration.name)
        if existing is None:
            self.index.function_table[declaration.name] = declaration
            return
        if not registry.declarations_compatible(existing, declaration):
            self.session.error(
                f"Conflicting declarations for function '{declaration.name}'", declaration.line, declaration.col
            )
        if existing.body is not None and declaration.body is not None:
            self.session.error(
                f"Duplicate definition of function '{declaration.name}'", declaration.line, declaration.col
            )
            return
        if declaration.body is not None:
            registry.merge_defaults(declaration, existing)
            self.index.function_table[declaration.name] = declaration
        elif existing.body is None and any(not parameter.name for parameter in existing.params):
            # A named prototype supersedes an unnamed one, so a later
            # definition is checked against the names it declares.
            registry.merge_defaults(declaration, existing)
            self.index.function_table[declaration.name] = declaration
        else:
            registry.merge_defaults(existing, declaration)

    def register_global(self, declaration) -> None:
        registry = self.registry
        self.claim_name(
            declaration.name,
            "global",
            declaration.name_line or declaration.line,
            declaration.name_col or declaration.col,
            allow_same=True,
            trusted_hosted=isinstance(getattr(declaration, "source_file", None), NativeHeaderSource)
            or registry.hosted_object_declaration_allowed(declaration),
        )
        previous = self.index.global_declarations.get(declaration.name)
        if previous is not None and (
            isinstance(getattr(previous, "source_file", None), NativeHeaderSource)
            != isinstance(getattr(declaration, "source_file", None), NativeHeaderSource)
        ):
            self.session.error(
                f"Native global '{declaration.name}' must not be redeclared in BTRC", declaration.line, declaration.col
            )
        if previous is not None and (not registry.global_types_compatible(previous.type, declaration.type)):
            self.session.error(f"Conflicting types for global '{declaration.name}'", declaration.line, declaration.col)
        is_extern = bool(declaration.type and declaration.type.is_extern and (declaration.initializer is None))
        if not is_extern:
            if declaration.name in self.index.global_definitions:
                self.session.error(
                    f"Duplicate definition of global '{declaration.name}'", declaration.line, declaration.col
                )
            else:
                self.index.global_definitions[declaration.name] = declaration
        chosen = self.index.global_definitions.get(declaration.name, previous or declaration)
        self.index.global_declarations[declaration.name] = chosen
        symbol_type = chosen.type if chosen is not None else declaration.type
        self.session.global_scope.define(
            declaration.name,
            SymbolInfo(
                declaration.name,
                symbol_type,
                "global",
                decl_line=declaration.name_line or declaration.line,
                decl_col=declaration.name_col or declaration.col,
                decl_file=self.session.current_source_file,
                is_weak=bool(getattr(chosen, "is_weak", False)),
            ),
        )

    def claim_name(
        self,
        name,
        kind,
        line,
        col,
        *,
        allow_same=False,
        trusted_prototype=False,
        trusted_hosted=False,
        c_name_generated=False,
    ) -> None:
        registry = self.registry
        if kind in self.TYPE_KINDS and not trusted_hosted and GpuCatalog.shared().is_builtin_type_name(name):
            self.session.error(f"'{name}' is a built-in GPU type and cannot be redeclared", line, col)
        if kind != "function" and (not trusted_hosted) and HOSTED_ABI.owned_name(name):
            self.session.error(
                f"{kind.capitalize()} name '{name}' collides with a compiler-owned hosted C symbol", line, col
            )
        registry.validate_name(
            name,
            kind.capitalize(),
            line,
            col,
            file_scope=True,
            trusted_prototype=trusted_prototype,
            trusted_hosted=trusted_hosted,
            c_name_generated=c_name_generated,
        )
        existing = self.index.top_level_kinds.get(name)
        if existing is None:
            self.index.top_level_kinds[name] = kind
        elif existing == kind:
            if not allow_same:
                self.session.error(f"Duplicate {kind} name '{name}'", line, col)
        else:
            self.session.error(f"Top-level name '{name}' is declared as both {existing} and {kind}", line, col)


class HierarchyValidator:
    """Validate registered hierarchy contracts without analyzer inheritance."""

    def __init__(self, context: AnalysisContext, index: DeclarationIndex, signature_types: SignatureTypePolicy) -> None:
        self.context = context
        self.index = index
        self._signature_types = signature_types

    def validate(self, program: Program) -> None:
        self._validate_inheritance(program)
        self._validate_interfaces(program)
        self._validate_overrides(program)

    def _validate_inheritance(self, program: Program) -> None:
        for declaration in self.context.declarations(program):
            if not isinstance(declaration, ClassDecl) or not declaration.parent:
                continue
            if declaration.parent not in self.index.class_table:
                self.context.error(f"Parent class '{declaration.parent}' not found", declaration.line, declaration.col)
                continue
            parent_info = self.index.class_table[declaration.parent]
            if parent_info.native_language:
                self.context.error(
                    "Native class inheritance requires managed native lowering", declaration.line, declaration.col
                )
                continue
            if parent_info.generic_params:
                if len(declaration.parent_generic_args) != len(parent_info.generic_params):
                    self.context.error(
                        f"Parent class '{parent_info.name}' expects {len(parent_info.generic_params)} generic argument(s), got {len(declaration.parent_generic_args)}",
                        declaration.line,
                        declaration.col,
                    )
            elif declaration.parent_generic_args:
                self.context.error(
                    f"Parent class '{parent_info.name}' is not generic and takes no generic arguments",
                    declaration.line,
                    declaration.col,
                )
            seen = {declaration.name}
            parent = declaration.parent
            while parent and parent in self.index.class_table:
                if parent in seen:
                    self.context.error(
                        f"Circular inheritance detected: '{declaration.name}' -> '{parent}'",
                        declaration.line,
                        declaration.col,
                    )
                    break
                seen.add(parent)
                parent = self.index.class_table[parent].parent

    def _validate_interfaces(self, program: Program) -> None:
        self._validate_interface_redeclarations(program)
        for declaration in self.context.declarations(program):
            if not isinstance(declaration, ClassDecl):
                continue
            class_info = self.index.class_table.get(declaration.name)
            if class_info is None:
                continue
            for interface_name in class_info.interfaces:
                self._validate_interface(declaration, class_info, interface_name)
            self._validate_abstract_parent(declaration, class_info)

    def _validate_interface_redeclarations(self, program: Program) -> None:
        for declaration in self.context.declarations(program):
            if not isinstance(declaration, InterfaceDecl) or not declaration.parent:
                continue
            parent = self.index.interface_table.get(declaration.parent)
            if parent is None:
                continue
            for method in declaration.methods:
                inherited = parent.methods.get(method.name)
                if inherited is not None:
                    self._validate_signature(
                        declaration.name, method, inherited, f"parent interface '{declaration.parent}'"
                    )

    def _validate_interface(self, declaration, class_info, interface_name) -> None:
        if interface_name not in self.index.interface_table:
            self.context.error(f"Interface '{interface_name}' not found", declaration.line, declaration.col)
            return
        interface = self.index.interface_table[interface_name]
        substitutions = {}
        if len(class_info.generic_params) < len(interface.generic_params):
            if (
                interface_name == "Iterable"
                and len(class_info.generic_params) == 0
                and len(interface.generic_params) == 1
                and "iterGet" in interface.methods
            ):
                impl_get = class_info.methods.get("iterGet")
                if impl_get is None:
                    self.context.error(
                        f"Class '{declaration.name}' does not implement interface method 'iterGet' from '{interface_name}'",
                        declaration.line,
                        declaration.col,
                    )
                    return
                resolved_return = (
                    self._signature_types.canonical(impl_get.return_type) if impl_get.return_type is not None else None
                )
                if resolved_return is None or (
                    resolved_return.base == "void"
                    and resolved_return.pointer_depth == 0
                    and not resolved_return.is_array
                    and not resolved_return.generic_args
                ):
                    self.context.error(
                        f"Method '{declaration.name}.iterGet' cannot return 'void' when implementing 'Iterable'",
                        getattr(impl_get, "line", declaration.line),
                        getattr(impl_get, "col", declaration.col),
                    )
                    return
                substitutions = {interface.generic_params[0]: impl_get.return_type}
            else:
                # `implements` names an interface, never its arguments, so nothing else could bind them.
                declared = len(class_info.generic_params)
                self.context.error(
                    f"Class '{declaration.name}' cannot implement generic interface "
                    f"'{interface_name}<{', '.join(interface.generic_params)}>': an interface's type parameters bind "
                    f"to the implementing class's own, in order, and '{declaration.name}' declares "
                    + ("none" if declared == 0 else f"{declared} of the {len(interface.generic_params)}"),
                    declaration.line,
                    declaration.col,
                )
                return
        else:
            substitutions = {
                parameter: TypeExpr(base=class_info.generic_params[index])
                for index, parameter in enumerate(interface.generic_params)
                if index < len(class_info.generic_params)
            }
        for method_name, signature in interface.methods.items():
            if method_name not in class_info.methods:
                self.context.error(
                    f"Class '{declaration.name}' does not implement interface method '{method_name}' from '{interface_name}'",
                    declaration.line,
                    declaration.col,
                )
                continue
            implementation = class_info.methods[method_name]
            self._validate_signature(
                declaration.name,
                implementation,
                signature,
                f"interface '{interface_name}'",
                substitutions,
            )
            if getattr(implementation, "access", "public") != "public":
                self.context.error(
                    f"Interface method implementation '{declaration.name}.{method_name}' must be public",
                    getattr(implementation, "line", declaration.line),
                    getattr(implementation, "col", declaration.col),
                )
            if not class_info.is_abstract and getattr(implementation, "is_abstract", False):
                self.context.error(
                    f"Concrete class '{declaration.name}' does not implement abstract method '{method_name}'",
                    declaration.line,
                    declaration.col,
                )

    def _validate_abstract_parent(self, declaration, class_info) -> None:
        if not class_info.parent or class_info.parent not in self.index.class_table or class_info.is_abstract:
            return
        parent = self.index.class_table[class_info.parent]
        if not parent.is_abstract:
            return
        own_methods = {member.name for member in declaration.members if isinstance(member, MethodDecl)}
        for method_name, method in parent.methods.items():
            if method.is_abstract and method_name not in own_methods:
                self.context.error(
                    f"Class '{declaration.name}' must implement abstract method '{method_name}' from '{class_info.parent}'",
                    declaration.line,
                    declaration.col,
                )

    def _validate_overrides(self, program: Program) -> None:
        for declaration in self.context.declarations(program):
            if not isinstance(declaration, ClassDecl):
                continue
            parent = self.index.class_table.get(declaration.parent)
            parent_sub = (
                dict(zip(parent.generic_params, declaration.parent_generic_args))
                if parent is not None
                and parent.generic_params
                and len(parent.generic_params) == len(declaration.parent_generic_args)
                else None
            )
            for member in declaration.members:
                if not isinstance(member, MethodDecl) or member.is_constructor:
                    continue
                parent_method = parent.methods.get(member.name) if parent is not None else None
                if parent_method is not None and parent_method.is_constructor:
                    parent_method = None
                if member.is_override and parent_method is None:
                    self.context.error(
                        f"Method '{declaration.name}.{member.name}' is marked override but no inherited method exists",
                        member.line,
                        member.col,
                    )
                if parent_method is not None:
                    self._validate_signature(
                        declaration.name,
                        member,
                        parent_method,
                        f"parent class '{declaration.parent}'",
                        parent_sub,
                    )

    def _validate_signature(self, class_name, implementation, expected, source, substitutions=None) -> None:
        name = implementation.name
        line = getattr(implementation, "line", 0)
        col = getattr(implementation, "col", 0)
        substitutions = dict(substitutions or {})
        actual_generics = list(getattr(implementation, "generic_params", ()))
        expected_generics = list(getattr(expected, "generic_params", ()))
        if len(actual_generics) != len(expected_generics):
            self.context.error(
                f"Override '{name}' in '{class_name}' has {len(actual_generics)} generic parameter(s) (expected {len(expected_generics)} from {source})",
                line,
                col,
            )
        elif expected_generics:
            substitutions.update(
                {
                    expected_name: TypeExpr(base=actual_name)
                    for expected_name, actual_name in zip(expected_generics, actual_generics)
                }
            )
        actual_static = getattr(implementation, "access", "") == "class"
        expected_static = getattr(expected, "access", "") == "class"
        if actual_static != expected_static:
            self.context.error(
                f"Override '{name}' in '{class_name}' changes the static/instance calling convention (expected {('static' if expected_static else 'instance')} from {source})",
                line,
                col,
            )
        if bool(getattr(implementation, "keep_return", False)) != bool(getattr(expected, "keep_return", False)):
            self.context.error(
                f"Override '{name}' in '{class_name}' has incompatible keep-return ownership from {source}", line, col
            )
        if OwnershipAnalyzer.owned_transfer_param_indices(
            implementation
        ) != OwnershipAnalyzer.owned_transfer_param_indices(expected):
            self.context.error(
                f"Override '{name}' in '{class_name}' changes consuming-parameter ownership from {source}", line, col
            )
        if bool(getattr(implementation, "gpu", None) is not None) != bool(getattr(expected, "gpu", None) is not None):
            self.context.error(f"Override '{name}' in '{class_name}' changes @gpu execution from {source}", line, col)
        if isinstance(expected, MethodDecl) and implementation.is_realtime != expected.is_realtime:
            self.context.error(
                f"Override '{name}' in '{class_name}' changes @realtime execution from {source}", line, col
            )
        expected_return = getattr(expected, "return_type", None)
        if substitutions:
            expected_return = self._signature_types.substitute(expected_return, substitutions)
        actual_return = getattr(implementation, "return_type", None)
        if expected_return and actual_return and (not self._signature_types.equal(expected_return, actual_return)):
            self.context.error(
                f"Override '{name}' in '{class_name}' has incompatible return type '{actual_return.base}' (expected '{expected_return.base}' from {source})",
                line,
                col,
            )
        self._validate_parameters(class_name, implementation, expected, source, substitutions)

    def _validate_parameters(self, class_name, implementation, expected, source, substitutions) -> None:
        actual_parameters = getattr(implementation, "params", [])
        expected_parameters = getattr(expected, "params", [])
        if len(actual_parameters) != len(expected_parameters):
            self.context.error(
                f"Override '{implementation.name}' in '{class_name}' has {len(actual_parameters)} parameter(s) (expected {len(expected_parameters)} from {source})",
                getattr(implementation, "line", 0),
                getattr(implementation, "col", 0),
            )
            return
        pairs = enumerate(zip(expected_parameters, actual_parameters), 1)
        for index, (expected_parameter, actual_parameter) in pairs:
            expected_type = expected_parameter.type
            if substitutions:
                expected_type = self._signature_types.substitute(expected_type, substitutions)
            if not self._signature_types.equal(expected_type, actual_parameter.type):
                self.context.error(
                    f"Override '{implementation.name}' param {index} in '{class_name}' has incompatible type '{actual_parameter.type.base}' (expected '{expected_type.base}' from {source})",
                    getattr(implementation, "line", 0),
                    getattr(implementation, "col", 0),
                )
            if bool(getattr(expected_parameter, "keep", False)) != bool(getattr(actual_parameter, "keep", False)):
                self.context.error(
                    f"Override '{implementation.name}' param {index} in '{class_name}' has incompatible keep ownership from {source}",
                    getattr(implementation, "line", 0),
                    getattr(implementation, "col", 0),
                )


C11_RESERVED_NAMES = frozenset(
    {
        "auto",
        "break",
        "case",
        "char",
        "const",
        "continue",
        "default",
        "do",
        "double",
        "else",
        "enum",
        "extern",
        "float",
        "for",
        "goto",
        "if",
        "inline",
        "int",
        "long",
        "register",
        "restrict",
        "return",
        "short",
        "signed",
        "sizeof",
        "static",
        "struct",
        "switch",
        "typedef",
        "union",
        "unsigned",
        "void",
        "volatile",
        "while",
        "_Alignas",
        "_Alignof",
        "_Atomic",
        "_Bool",
        "_Complex",
        "_Generic",
        "_Imaginary",
        "_Noreturn",
        "_Static_assert",
        "_Thread_local",
    }
)
# Generated AST nodes, the only values the record-tag walk descends into.
_AST_MODULE = TypeExpr.__module__
MAGIC_METHOD_SIGNATURES = {
    "__add__": (1, None),
    "__sub__": (1, None),
    "__mul__": (1, None),
    "__div__": (1, None),
    "__mod__": (1, None),
    "__eq__": (1, "bool"),
    "__ne__": (1, "bool"),
    "__lt__": (1, "bool"),
    "__gt__": (1, "bool"),
    "__le__": (1, "bool"),
    "__ge__": (1, "bool"),
    "__neg__": (0, None),
    "toString": (0, "string"),
    "__del__": (0, "void"),
}
_C_BASES = {
    "byte": "unsigned char",
    "long int": "long",
    "long long int": "long long",
    "short int": "short",
    "signed": "int",
    "signed int": "int",
    "string": "char",
    "unsigned": "unsigned int",
    "uint": "unsigned int",
    "unsigned long int": "unsigned long",
    "unsigned long long int": "unsigned long long",
    "unsigned short int": "unsigned short",
}
_KNOWN_C_GLOBALS = frozenset({"stdin", "stdout", "stderr", "errno", "__func__"})


class DeclarationRegistry:
    """Own the pass-one declaration-registration cascade."""

    def __init__(
        self,
        session: AnalysisSession,
        index: DeclarationIndex,
        type_identity: TypeIdentity,
        *,
        seed: AnalyzedProgram | None = None,
    ) -> None:
        self.session = session
        self.index = index
        self._type_identity = type_identity
        self._source_macro_declarations = SourceMacroDeclarations(session)
        if seed is not None:
            self.seed(seed)

    @staticmethod
    def compiler_reserved_prefix(name: str) -> str | None:
        return SourceMacroRules.compiler_reserved_prefix(name)

    @staticmethod
    def c_reserved_identifier(name: str) -> bool:
        return name.startswith("__") or (len(name) > 1 and name[0] == "_" and ("A" <= name[1] <= "Z"))

    @staticmethod
    def c_file_scope_reserved_identifier(name: str) -> bool:
        return name.startswith("_")

    @staticmethod
    def trusted_native_binding(name: str, source_file: str | None) -> bool:
        """Whether a bodyless prototype may take a compiler-reserved name.

        A compiler stdlib source may. A native binding's header may declare a
        hosted function, or a function of the GPU driver ABI: the btrc_gpu_
        namespace is reserved for that ABI, which is declared only by the
        header a package binds (SourceMacroRules.gpu_driver_name). Every other
        source declaration of a btrc_ name is refused, and so is any btrc_gpu_
        definition, global or type. NameValidator.trustedNativeBinding is the
        self-hosted twin.
        """
        return CompilerStdlibSource.authenticated(source_file) or (
            isinstance(source_file, NativeHeaderSource)
            and (name in HOSTED_ABI.function_names or SourceMacroRules.gpu_driver_name(name))
        )

    @staticmethod
    def known_c_global(name: str) -> bool:
        return name in _KNOWN_C_GLOBALS

    def global_types_compatible(self, left, right) -> bool:
        """Compare source global declarations after removing linkage storage."""
        if left is None or right is None:
            return left is right
        return self._type_identity.shape_key(replace(left, is_extern=False)) == self._type_identity.shape_key(
            replace(right, is_extern=False)
        )

    def validate_name(
        self,
        name,
        subject,
        line=0,
        col=0,
        *,
        allow_magic=False,
        file_scope=False,
        trusted_prototype=False,
        trusted_hosted=False,
        c_name_generated=False,
    ) -> bool:
        """Validate one source spelling against language and C namespaces."""
        if not name:
            return True
        if self.index.source_macros.declared(name):
            self.session.error(f"{subject} name '{name}' collides with source macro '{name}'", line, col)
            return False
        if name in HOSTED_ABI.macros and (not (c_name_generated or trusted_hosted)):
            self.session.error(f"{subject} name '{name}' collides with an automatically included C macro", line, col)
            return False
        if name in C11_RESERVED_NAMES:
            self.session.error(f"{subject} name '{name}' is reserved by C11", line, col)
            return False
        reserved_prefix = self.compiler_reserved_prefix(name)
        if reserved_prefix:
            if trusted_prototype and self.trusted_native_binding(name, self.session.current_source_file):
                return True
            self.session.error(
                f"{subject} name '{name}' uses the compiler-reserved '{reserved_prefix}' prefix", line, col
            )
            return False
        native_import = isinstance(self.session.current_source_file, NativeHeaderSource)
        if (
            self.c_reserved_identifier(name)
            and not native_import
            and (not (allow_magic and self.is_magic_method_name(name)))
        ):
            self.session.error(f"{subject} name '{name}' is reserved by C11", line, col)
            return False
        if file_scope and self.c_file_scope_reserved_identifier(name) and not native_import:
            self.session.error(f"{subject} name '{name}' is reserved by C11 at file scope", line, col)
            return False
        return True

    def validate_parameter_names(self, parameters, owner) -> None:
        seen = set()
        for parameter in parameters:
            if not parameter.name:
                # An unnamed prototype parameter (C11 6.7.6.3) declares no name.
                continue
            line = parameter.name_line or parameter.line
            col = parameter.name_col or parameter.col
            self.validate_name(parameter.name, "Parameter", line, col, c_name_generated=True)
            if parameter.name in seen:
                self.session.error(f"Duplicate parameter name '{parameter.name}' in {owner}", line, col)
            seen.add(parameter.name)

    def validate_generic_parameter_names(self, names, owner, line=0, col=0) -> None:
        seen = set()
        for name in names:
            self.validate_name(name, "Generic parameter", line, col)
            if name in seen:
                self.session.error(f"Duplicate generic parameter name '{name}' in {owner}", line, col)
            seen.add(name)

    def validate_default_parameters(self, parameters, line, col) -> None:
        seen_default = False
        for index, parameter in enumerate(parameters):
            if parameter.default is not None:
                seen_default = True
            elif seen_default:
                label = f"'{parameter.name}'" if parameter.name else str(index + 1)
                self.session.error(
                    f"Non-default parameter {label} follows default parameter",
                    parameter.line or line,
                    parameter.col or col,
                )
                break

    def substitute_inherited_member(self, member, substitutions: dict[str, TypeExpr]):
        """Clone an inherited member declaration with parent generic parameters substituted."""
        if not substitutions:
            return member
        if isinstance(member, FieldDecl):
            return replace(member, type=self._type_identity.substitute(member.type, substitutions))
        if isinstance(member, PropertyDecl):
            return replace(member, type=self._type_identity.substitute(member.type, substitutions))
        if isinstance(member, MethodDecl):
            method_subs = {
                name: value for name, value in substitutions.items() if name not in set(member.generic_params)
            }
            if not method_subs:
                return member
            return replace(
                member,
                return_type=self._type_identity.substitute(member.return_type, method_subs),
                params=[
                    replace(param, type=self._type_identity.substitute(param.type, method_subs))
                    for param in member.params
                ],
            )
        return member

    def validate_inherited_member_names(self, child, parent) -> None:
        own_fields = {name for name, owner in child.field_owners.items() if owner == child.name}
        own_methods = {
            name for name, owner in child.method_owners.items() if owner == child.name and name != child.name
        }
        own_properties = {name for name, owner in child.property_owners.items() if owner == child.name}
        conflicts = (
            own_fields & parent.properties.keys()
            | own_methods & parent.properties.keys()
            | own_properties & (parent.fields.keys() | parent.methods.keys())
        )
        for name in sorted(conflicts):
            member = child.fields.get(name) or child.methods.get(name) or child.properties.get(name)
            self.session.error(
                f"Member '{name}' in class '{child.name}' conflicts with an inherited member of a different kind",
                getattr(member, "line", 0),
                getattr(member, "col", 0),
            )
        parent_storage = {name for name, _member in parent.instance_storage}
        for storage_name, member in child.instance_storage:
            if storage_name in parent_storage:
                self.session.error(
                    f"Instance storage '{storage_name}' in class '{child.name}' conflicts with inherited storage",
                    getattr(member, "line", 0),
                    getattr(member, "col", 0),
                )

    @staticmethod
    def is_magic_method_name(name: str) -> bool:
        return name in MAGIC_METHOD_SIGNATURES

    def validate_array_return(self, declaration, owner=None) -> None:
        return_type = declaration.return_type
        if not return_type or (getattr(declaration, "gpu", None) is not None):
            return
        canonical = TypeSystem.canonical_declaration_type(return_type, self.index.typedef_table)
        is_array_return = return_type.is_array or bool(
            canonical is not None and canonical.is_array and canonical.array_size is not None
        )
        if not is_array_return:
            return
        subject = f"Method '{owner}.{declaration.name}'" if owner else f"Function '{declaration.name}'"
        self.session.error(f"{subject} cannot return an array outside @gpu", declaration.line, declaration.col)

    def validate_class_shape(self, class_decl, method) -> None:
        owner = f"method '{class_decl.name}.{method.name}'"
        if method.is_constructor:
            self._validate_constructor_shape(class_decl, method)
            return
        if method.name == class_decl.name:
            message = (
                f"Constructor '{class_decl.name}' cannot have return type '{method.return_type.base}'"
                if method.return_type.base != class_decl.name
                else f"Method '{class_decl.name}.{method.name}' uses explicit-return constructor syntax"
            )
            self.session.error(message, method.line, method.col)
        if method.is_abstract:
            if not class_decl.is_abstract:
                self.session.error(f"Abstract {owner} requires an abstract class", method.line, method.col)
            if method.body is not None:
                self.session.error(f"Abstract {owner} cannot have a body", method.line, method.col)
        elif method.body is None and not (
            isinstance(class_decl.source_file, NativeHeaderSource)
            and (
                method.name in class_decl.source_file.methods
                or (
                    class_decl.source_file.resource is not None
                    and class_decl.source_file.resource.ownership == "unique"
                    and method.name in {"close", "isOpen"}
                )
            )
        ):
            self.session.error(f"Concrete {owner} requires a body", method.line, method.col)
        signature = MAGIC_METHOD_SIGNATURES.get(method.name)
        if signature is None:
            return
        arity, return_base = signature
        if method.access == "class":
            self.session.error(f"Magic {owner} must be an instance method", method.line, method.col)
        if method.is_abstract or method.body is None:
            self.session.error(f"Magic {owner} requires a concrete body", method.line, method.col)
        if method.generic_params:
            self.session.error(f"Magic {owner} cannot be generic", method.line, method.col)
        if len(method.params) != arity:
            self.session.error(
                f"Magic {owner} expects {arity} explicit parameter(s) but got {len(method.params)}",
                method.line,
                method.col,
            )
        canonical_return = TypeSystem.canonical_declaration_type(method.return_type, self.index.typedef_table)
        if return_base and (
            canonical_return is None
            or canonical_return.base != return_base
            or canonical_return.pointer_depth
            or canonical_return.is_array
            or canonical_return.generic_args
        ):
            self.session.error(f"Magic {owner} must return '{return_base}'", method.line, method.col)

    def declarations_compatible(self, left, right) -> bool:
        if (
            self._function_linkage(left) != self._function_linkage(right)
            or self._function_type_key(left.return_type) != self._function_type_key(right.return_type)
            or (left.gpu is not None) != (right.gpu is not None)
            or left.is_realtime != right.is_realtime
            or (left.keep_return != right.keep_return)
            or (len(left.params) != len(right.params))
        ):
            return False
        return all(
            first.keep == second.keep
            and self._function_type_key(first.type) == self._function_type_key(second.type)
            and self._compatible_defaults(first.default, second.default)
            for first, second in zip(left.params, right.params)
        )

    @staticmethod
    def merge_defaults(definition, declaration) -> None:
        for target, source in zip(definition.params, declaration.params):
            if target.default is None and source.default is not None:
                target.default = source.default

    def validate_main_signature(self, function) -> None:
        if function.name != "main":
            return
        result = TypeSystem.canonical_declaration_type(function.return_type, self.index.typedef_table)
        valid_result = bool(
            result
            and result.base in {"int", "void"}
            and (result.pointer_depth == 0)
            and (not result.is_array)
            and (not result.generic_args)
        )
        valid_params = not function.params
        if valid_result and len(function.params) == 1:
            param = function.params[0]
            canonical = TypeSystem.canonical_declaration_type(param.type, self.index.typedef_table)
            vec_cls = self.index.class_table.get("Vector")
            elem = (
                TypeSystem.canonical_declaration_type(canonical.generic_args[0], self.index.typedef_table)
                if canonical and len(canonical.generic_args) == 1
                else None
            )
            valid_params = bool(
                not param.keep
                and param.default is None
                and canonical
                and canonical.base == "Vector"
                and (not canonical.is_array)
                and canonical.pointer_depth <= 1
                and (not canonical.is_nullable)
                and canonical.nullable_outer_depth == 0
                and vec_cls is not None
                and bool(vec_cls.generic_params)
                and "push" in vec_cls.methods
                and elem is not None
                and elem.base == "string"
                and elem.pointer_depth == 0
                and (not elem.is_array)
                and (not elem.generic_args)
                and (not elem.is_nullable)
                and elem.nullable_outer_depth == 0
            )
        if result and result.base == "int" and (len(function.params) == 2):
            argc = TypeSystem.canonical_declaration_type(function.params[0].type, self.index.typedef_table)
            argv = TypeSystem.canonical_declaration_type(function.params[1].type, self.index.typedef_table)
            argv_depth = argv.pointer_depth + int(argv.is_array) if argv else -1
            valid_params = bool(
                argc
                and argc.base == "int"
                and (argc.pointer_depth == 0)
                and (not argc.is_array)
                and argv
                and (argv.base == "char")
                and (argv_depth == 2)
            )
        if not valid_result or not valid_params or (function.gpu is not None):
            self.session.error(
                "main must be 'int main()', 'int main(int, char**)', 'int main(Vector<string>)', 'void main()', or 'void main(Vector<string>)'",
                function.line,
                function.col,
            )

    def _validate_constructor_shape(self, class_decl, method) -> None:
        owner = f"Constructor '{class_decl.name}'"
        checks = (
            (method.access == "class", f"{owner} cannot be class/static"),
            (method.is_abstract, f"{owner} cannot be abstract"),
            ((method.gpu is not None), f"{owner} cannot be @gpu"),
            (method.keep_return, f"{owner} cannot use keep-return"),
            (method.body is None, f"{owner} requires a concrete body"),
            (bool(method.generic_params), f"{owner} cannot be generic"),
        )
        for invalid, message in checks:
            if invalid:
                self.session.error(message, method.line, method.col)

    @staticmethod
    def _compatible_defaults(left, right) -> bool:
        return (
            left is None
            or right is None
            or AnalysisSession.semantic_ast_key(left) == AnalysisSession.semantic_ast_key(right)
        )

    @staticmethod
    def _function_linkage(declaration) -> str:
        return "internal" if declaration.return_type.is_static else "external"

    def _function_type_key(self, type_expr):
        return self._type_identity.shape_key(TypeSystem.function_signature_component(type_expr))

    def hosted_type_declaration_allowed(self, declaration) -> bool:
        return bool(
            CompilerStdlibSource.authenticated(self.session.current_source_file)
            and declaration.name == "winsize"
            and declaration.is_forward
            and (not TypeSystem.record_declarators(declaration))
        )

    def hosted_object_declaration_allowed(self, declaration) -> bool:
        type_expr = declaration.type
        canonical = TypeSystem.canonical_declaration_type(type_expr, self.index.typedef_table)
        return bool(
            CompilerStdlibSource.authenticated(self.session.current_source_file)
            and declaration.name == "environ"
            and (declaration.initializer is None)
            and (type_expr is not None)
            and type_expr.is_extern
            and (canonical is not None)
            and (canonical.base == "char")
            and (canonical.pointer_depth == 2)
            and (not canonical.is_array)
            and (not canonical.generic_args)
        )

    def validate_hosted_function(self, declaration) -> None:
        if declaration.body is not None or isinstance(declaration.source_file, NativeHeaderSource):
            return
        name = declaration.name
        if name in HOSTED_ABI.macros:
            self.session.error(
                f"Hosted macro '{name}' cannot be redeclared as a function", declaration.line, declaration.col
            )
            return
        spec = HOSTED_ABI.function(name)
        if (
            spec is None
            and self.trusted_native_binding(name, self.session.current_source_file)
            and CompilerStdlibSource.authenticated(self.session.current_source_file)
        ):
            return
        if spec is None:
            if HOSTED_ABI.owned_name(name):
                self.session.error(
                    f"Hosted symbol '{name}' has no source-representable prototype; include its standard header and call it directly",
                    declaration.line,
                    declaration.col,
                )
            return
        if spec.parameters is None or spec.variadic:
            self.session.error(
                f"Hosted function '{name}' has an ABI that btrc prototypes cannot represent; include its standard header and call it directly",
                declaration.line,
                declaration.col,
            )
            return
        actual_result = self.hosted_abi_type(declaration.return_type)
        actual_parameters = tuple(self.hosted_abi_type(parameter.type) for parameter in declaration.params)
        modifiers_valid = bool(
            not declaration.return_type.is_static
            and (not declaration.return_type.is_volatile)
            and (not (declaration.gpu is not None))
            and (not declaration.keep_return)
            and all(
                not parameter.keep
                and parameter.default is None
                and (not parameter.type.is_static)
                and (not parameter.type.is_extern)
                and (not parameter.type.is_volatile)
                for parameter in declaration.params
            )
        )
        if not modifiers_valid or actual_result != spec.result or actual_parameters != spec.parameters:
            self.session.error(
                f"Hosted function declaration '{name}' does not match compiler-owned C ABI '{self._format_hosted_abi(spec)}'",
                declaration.line,
                declaration.col,
            )

    def hosted_abi_type(self, type_expr) -> AbiType | None:
        canonical = TypeSystem.canonical_declaration_type(type_expr, self.index.typedef_table)
        if canonical is None:
            return None
        if canonical.generic_args:
            if canonical.pointer_depth != 0 or canonical.is_array or canonical.is_const or canonical.is_nullable:
                return None
            arguments = tuple(self.hosted_abi_type(argument) for argument in canonical.generic_args)
            if any(argument is None for argument in arguments):
                return None
            if canonical.base == "__fn_ptr":
                return AbiType("CFunction", generic_args=arguments)
            if canonical.base == "Span" and len(arguments) == 1:
                return AbiType("Span", generic_args=arguments)
            return None
        base = _C_BASES.get(canonical.base, canonical.base)
        depth = canonical.pointer_depth + int(canonical.is_array)
        if canonical.base == "string":
            depth += 1
        if TypeSystem.nullable_collapses_reference_layer(canonical, base_is_reference=canonical.base == "string"):
            depth -= 1
        return AbiType(base, depth, bool(canonical.is_const))

    @staticmethod
    def _format_hosted_abi(spec) -> str:
        def render(type_shape: AbiType) -> str:
            if type_shape.base == "CFunction":
                signature = ", ".join(render(argument) for argument in type_shape.generic_args)
                return f"CFunction<{signature}>"
            if type_shape.base == "Span":
                signature = ", ".join(render(argument) for argument in type_shape.generic_args)
                return f"Span<{signature}>"
            qualifier = "const " if type_shape.is_const else ""
            return qualifier + type_shape.base + "*" * type_shape.pointer_depth

        parameters = ", ".join(render(item) for item in spec.parameters or ())
        if spec.variadic:
            parameters = f"{parameters}, ..." if parameters else "..."
        return f"{render(spec.result)} ({parameters or 'void'})"

    def seed(self, analyzed: AnalyzedProgram) -> None:
        self.index.class_table = dict(analyzed.class_table)
        self.index.function_table = dict(analyzed.function_table)
        self.index.typedef_table = dict(analyzed.typedef_table)
        self.index.struct_table = dict(analyzed.struct_table)
        self.index.enum_table = {name: list(values) for name, values in analyzed.enum_table.items()}
        self.index.interface_table = dict(analyzed.interface_table)
        self.index.rich_enum_table = dict(analyzed.rich_enum_table)

    def register(self, program: Program) -> None:
        if sys.getrecursionlimit() < 40000:
            sys.setrecursionlimit(40000)
        top_level = TopLevelRegistrar(self, self.session, self.index)
        enum_registrar = EnumRegistrar(self, top_level, self.session, self.index)
        inheritance = InheritanceResolver(self, self.session, self.index)
        pre_resolved_classes = {id(info) for info in self.index.class_table.values()}
        self.index.definition_index = self._build_definition_index(program)
        self.index.top_level_kinds = {}
        self.index.source_macros = self._source_macro_declarations.collect(self.session.declarations(program))
        self.index.enum_member_owners = {}
        self.index.enum_constant_values = {}
        self.index.global_declarations = {}
        self.index.global_definitions = {}
        self.index.struct_definitions = {}
        self.index.annotation_table = {}
        self.index.aspect_table = {}
        self.index.synthetic_class_owners = {}
        self.normalize_record_tags(program)
        records = {
            declaration.name: declaration
            for declaration in self.session.declarations(program)
            if isinstance(declaration, StructDecl)
        }
        enums = {
            declaration.name
            for declaration in self.session.declarations(program)
            if isinstance(declaration, EnumDecl) and not isinstance(declaration.source_file, NativeHeaderSource)
        }
        pre_typedefs = dict(self.index.typedef_table)
        for declaration in self.session.declarations(program):
            if isinstance(declaration, TypedefDecl) and not TypeSystem.is_identity_typedef(declaration, records, enums):
                pre_typedefs[declaration.alias] = declaration.original
        self._normalize_void_parameters(program, pre_typedefs)
        for declaration in self.session.declarations(program):
            if isinstance(declaration, InterfaceDecl):
                self._register_interface(declaration, top_level)
        self.index.declared_type_names = set()
        for declaration in self.session.declarations(program):
            if isinstance(declaration, ClassDecl):
                self._register_class(declaration, top_level, inheritance)
            elif isinstance(declaration, FunctionDecl):
                top_level.register_function(declaration)
            elif isinstance(declaration, StructDecl):
                top_level.register_struct(declaration)
            elif isinstance(declaration, EnumDecl):
                enum_registrar.register_simple(declaration)
            elif isinstance(declaration, RichEnumDecl):
                enum_registrar.register_rich(declaration)
            elif isinstance(declaration, TypedefDecl):
                if TypeSystem.is_identity_typedef(declaration, records, enums):
                    continue
                top_level.claim_name(
                    declaration.alias,
                    "typedef",
                    declaration.name_line or declaration.line,
                    declaration.name_col or declaration.col,
                    trusted_hosted=isinstance(declaration.source_file, NativeHeaderSource),
                )
                self.index.declared_type_names.add(declaration.alias)
                self.index.typedef_table[declaration.alias] = declaration.original
                release = getattr(declaration.source_file, "unmanaged_release", "")
                if release:
                    self.index.native_unmanaged_releases.setdefault(release, set()).add(declaration.alias)
            elif isinstance(declaration, VarDeclStmt):
                top_level.register_global(declaration)
            elif isinstance(declaration, AnnotationDecl):
                top_level.claim_name(
                    declaration.name,
                    "annotation",
                    declaration.line,
                    declaration.col,
                )
                self.index.annotation_table[declaration.name] = declaration
        if self.index.aspect_table and "CallSite" not in self.index.class_table:
            self._register_builtin_callsite()
        inheritance.resolve(pre_resolved_classes)
        self._disambiguate_function_pointer_statements(program)

    def _register_builtin_callsite(self) -> None:
        """Synthesize CallSite metadata when --no-stdlib disables the Core prelude."""
        str_type = TypeExpr(base="string")
        void_type = TypeExpr(base="void")
        callsite_fields: dict[str, FieldDecl] = {}
        callsite_field_owners: dict[str, str] = {}
        callsite_storage: list[tuple[str, FieldDecl | PropertyDecl]] = []
        for fname in ("className", "methodName", "qualifiedName"):
            fdecl = FieldDecl(access="public", type=copy.deepcopy(str_type), name=fname)
            callsite_fields[fname] = fdecl
            callsite_field_owners[fname] = "CallSite"
            callsite_storage.append((fname, fdecl))
        proceed = MethodDecl(
            access="public",
            return_type=void_type,
            name="proceed",
            params=[],
            body=Block(statements=[]),
        )
        info = ClassInfo(
            name="CallSite",
            fields=callsite_fields,
            field_owners=callsite_field_owners,
            instance_storage=callsite_storage,
            methods={"proceed": proceed},
            method_owners={"proceed": "CallSite"},
        )
        self.index.class_table["CallSite"] = info
        self.index.declared_type_names.add("CallSite")

    def _is_known_type_for_fn_ptr(self, name: str, active_type_params: frozenset[str]) -> bool:
        if not name:
            return False
        if name in active_type_params:
            return True
        if (
            name in self.index.typedef_table
            or name in self.index.struct_table
            or name in self.index.enum_table
            or name in self.index.rich_enum_table
            or name in self.index.class_table
            or name in self.index.interface_table
        ):
            return True
        return (
            name in HOSTED_ABI.types
            or name in HOSTED_ABI.typedefs
            or GpuCatalog.shared().is_cpu_value_name(name)
            or name.endswith("_t")
        )

    @staticmethod
    def _extract_fn_ptr_expr(expr) -> tuple[Identifier, int, Identifier, object | None, list] | None:
        if isinstance(expr, CallExpr):
            if any(expr.arg_names) or not isinstance(expr.callee, CallExpr):
                return None
            inner = expr.callee
            if any(inner.arg_names) or not isinstance(inner.callee, Identifier) or len(inner.args) != 1:
                return None
            head = inner.args[0]
            if not (isinstance(head, UnaryExpr) and head.op == "*" and head.prefix):
                return None
            ret_ident = inner.callee
            ret_depth = 0
            declarator = head.operand
            param_args = expr.args
        elif isinstance(expr, BinaryExpr) and expr.op == "*" and isinstance(expr.left, Identifier):
            ret_ident = expr.left
            ret_depth = 1
            cur = expr.right
            while isinstance(cur, UnaryExpr) and cur.op == "*" and cur.prefix:
                ret_depth += 1
                cur = cur.operand
            if not isinstance(cur, CallExpr) or any(cur.arg_names):
                return None
            if not (isinstance(cur.callee, UnaryExpr) and cur.callee.op == "*" and cur.callee.prefix):
                return None
            declarator = cur.callee.operand
            param_args = cur.args
        else:
            return None
        if isinstance(declarator, Identifier):
            return (ret_ident, ret_depth, declarator, None, param_args)
        if isinstance(declarator, IndexExpr) and isinstance(declarator.obj, Identifier):
            return (ret_ident, ret_depth, declarator.obj, declarator.index, param_args)
        return None

    @classmethod
    def _extract_fn_ptr_param_type(cls, arg) -> TypeExpr | None:
        if isinstance(arg, Identifier):
            return TypeExpr(base=arg.name, line=arg.line, col=arg.col)
        if isinstance(arg, IndexExpr) and isinstance(arg.obj, Identifier):
            return TypeExpr(base=arg.obj.name, pointer_depth=1, line=arg.line, col=arg.col)
        if isinstance(arg, BinaryExpr) and arg.op == "*" and isinstance(arg.left, Identifier):
            depth = 1
            cur = arg.right
            while isinstance(cur, UnaryExpr) and cur.op == "*" and cur.prefix:
                depth += 1
                cur = cur.operand
            if isinstance(cur, Identifier):
                return TypeExpr(base=arg.left.name, pointer_depth=depth, line=arg.line, col=arg.col)
            if isinstance(cur, IndexExpr) and isinstance(cur.obj, Identifier):
                return TypeExpr(base=arg.left.name, pointer_depth=depth + 1, line=arg.line, col=arg.col)
            return None
        nested = cls._extract_fn_ptr_expr(arg)
        if nested is None:
            return None
        nested_ret, nested_depth, _, nested_array_size, nested_args = nested
        nested_params: list[TypeExpr] = []
        for child in nested_args:
            converted = cls._extract_fn_ptr_param_type(child)
            if converted is None:
                return None
            nested_params.append(converted)
        ret_type = TypeExpr(base=nested_ret.name, pointer_depth=nested_depth, line=nested_ret.line, col=nested_ret.col)
        return TypeExpr(
            base="__fn_ptr",
            generic_args=[ret_type, *nested_params],
            pointer_depth=1 if nested_array_size is not None else 0,
            line=arg.line,
            col=arg.col,
        )

    def _try_disambiguate_fn_ptr_expr(
        self,
        expr,
        line: int,
        col: int,
        scopes: list[set[str]],
        top_level_values: set[str],
        active_type_params: frozenset[str],
    ) -> VarDeclStmt | None:
        extracted = self._extract_fn_ptr_expr(expr)
        if extracted is None:
            return None
        ret_ident, ret_depth, name_ident, array_size, param_args = extracted
        if any(ret_ident.name in frame for frame in scopes) or ret_ident.name in top_level_values:
            return None
        if not self._is_known_type_for_fn_ptr(ret_ident.name, active_type_params):
            return None
        param_types: list[TypeExpr] = []
        for arg in param_args:
            converted = self._extract_fn_ptr_param_type(arg)
            if converted is None:
                return None
            param_types.append(converted)
        ret_type = TypeExpr(base=ret_ident.name, pointer_depth=ret_depth, line=ret_ident.line, col=ret_ident.col)
        fn_type = TypeExpr(
            base="__fn_ptr",
            generic_args=[ret_type, *param_types],
            is_array=array_size is not None,
            array_size=array_size,
            line=line,
            col=col,
        )
        self._visit_void_param_node(fn_type, self.index.typedef_table, active_type_params, report_errors=False)
        return VarDeclStmt(
            type=fn_type,
            name=name_ident.name,
            initializer=None,
            name_line=name_ident.line,
            name_col=name_ident.col,
            line=line,
            col=col,
        )

    def _disambiguate_function_pointer_statements(self, program: Program) -> None:
        """Rewrite bare-type-name ``T (*name)(list);`` statements parsed as expressions."""
        top_level_values: set[str] = set()
        for declaration in self.session.declarations(program):
            if isinstance(declaration, (FunctionDecl, VarDeclStmt)) and declaration.name:
                top_level_values.add(declaration.name)
            elif isinstance(declaration, EnumDecl):
                for value in declaration.values:
                    if value.name:
                        top_level_values.add(value.name)
        for declaration in self.session.declarations(program):
            if isinstance(declaration, FunctionDecl) and declaration.body is not None:
                params = {p.name for p in declaration.params if p.name} | {
                    gp.name for gp in getattr(declaration, "generic_value_params", ()) if gp.name
                }
                self._disambiguate_block(
                    declaration.body,
                    [params],
                    top_level_values,
                    frozenset(getattr(declaration, "generic_params", ())),
                )
            elif isinstance(declaration, ClassDecl):
                class_tparams = frozenset(declaration.generic_params)
                class_vparams = {gp.name for gp in declaration.generic_value_params if gp.name}
                for member in declaration.members:
                    if isinstance(member, MethodDecl) and member.body is not None:
                        params = (
                            set(class_vparams)
                            | {p.name for p in member.params if p.name}
                            | {gp.name for gp in member.generic_value_params if gp.name}
                        )
                        if member.access != "class":
                            params.add("self")
                        self._disambiguate_block(
                            member.body,
                            [params],
                            top_level_values,
                            class_tparams | frozenset(member.generic_params),
                        )
                    elif isinstance(member, PropertyDecl):
                        base_names = set(class_vparams)
                        if member.access != "class":
                            base_names.add("self")
                        if member.getter_body is not None:
                            self._disambiguate_block(
                                member.getter_body, [set(base_names)], top_level_values, class_tparams
                            )
                        if member.setter_body is not None:
                            self._disambiguate_block(
                                member.setter_body,
                                [base_names | {"value"}],
                                top_level_values,
                                class_tparams,
                            )

    def _disambiguate_statement_list(
        self,
        statements: list,
        scopes: list[set[str]],
        top_level_values: set[str],
        active_type_params: frozenset[str],
    ) -> None:
        for index, stmt in enumerate(statements):
            if isinstance(stmt, ExprStmt):
                rewritten = self._try_disambiguate_fn_ptr_expr(
                    stmt.expr, stmt.line, stmt.col, scopes, top_level_values, active_type_params
                )
                if rewritten is not None:
                    statements[index] = rewritten
                    scopes[-1].add(rewritten.name)
                    if rewritten.type is not None and rewritten.type.array_size is not None:
                        self._disambiguate_expr_lambdas(
                            rewritten.type.array_size, scopes, top_level_values, active_type_params
                        )
                    continue
                self._disambiguate_expr_lambdas(stmt.expr, scopes, top_level_values, active_type_params)
            elif isinstance(stmt, VarDeclStmt):
                if stmt.initializer is not None:
                    self._disambiguate_expr_lambdas(stmt.initializer, scopes, top_level_values, active_type_params)
                if stmt.name:
                    scopes[-1].add(stmt.name)
            elif isinstance(stmt, Block):
                self._disambiguate_block(stmt, scopes, top_level_values, active_type_params)
            elif isinstance(stmt, IfStmt):
                self._disambiguate_expr_lambdas(stmt.condition, scopes, top_level_values, active_type_params)
                self._disambiguate_block(stmt.then_block, scopes, top_level_values, active_type_params)
                else_node = stmt.else_block
                while else_node is not None:
                    if isinstance(else_node, ElseBlock):
                        self._disambiguate_block(else_node.body, scopes, top_level_values, active_type_params)
                        break
                    if isinstance(else_node, ElseIf) and isinstance(else_node.if_stmt, IfStmt):
                        self._disambiguate_expr_lambdas(
                            else_node.if_stmt.condition, scopes, top_level_values, active_type_params
                        )
                        self._disambiguate_block(
                            else_node.if_stmt.then_block, scopes, top_level_values, active_type_params
                        )
                        else_node = else_node.if_stmt.else_block
                    else:
                        break
            elif isinstance(stmt, WhileStmt):
                self._disambiguate_expr_lambdas(stmt.condition, scopes, top_level_values, active_type_params)
                self._disambiguate_block(stmt.body, scopes, top_level_values, active_type_params)
            elif isinstance(stmt, DoWhileStmt):
                self._disambiguate_block(stmt.body, scopes, top_level_values, active_type_params)
                self._disambiguate_expr_lambdas(stmt.condition, scopes, top_level_values, active_type_params)
            elif isinstance(stmt, (ForInStmt, ParallelForStmt)):
                self._disambiguate_expr_lambdas(stmt.iterable, scopes, top_level_values, active_type_params)
                loop_names = {stmt.var_name}
                var2 = getattr(stmt, "var_name2", None)
                if var2:
                    loop_names.add(var2)
                scopes.append(loop_names)
                self._disambiguate_block(stmt.body, scopes, top_level_values, active_type_params)
                scopes.pop()
            elif isinstance(stmt, CForStmt):
                scopes.append(set())
                if isinstance(stmt.init, ForInitExpr):
                    rewritten = self._try_disambiguate_fn_ptr_expr(
                        stmt.init.expression,
                        stmt.init.expression.line or stmt.line,
                        stmt.init.expression.col or stmt.col,
                        scopes,
                        top_level_values,
                        active_type_params,
                    )
                    if rewritten is not None:
                        stmt.init = ForInitVar(declarations=[rewritten])
                        scopes[-1].add(rewritten.name)
                    else:
                        self._disambiguate_expr_lambdas(
                            stmt.init.expression, scopes, top_level_values, active_type_params
                        )
                elif isinstance(stmt.init, ForInitVar):
                    for decl in stmt.init.declarations:
                        if isinstance(decl, VarDeclStmt):
                            if decl.initializer is not None:
                                self._disambiguate_expr_lambdas(
                                    decl.initializer, scopes, top_level_values, active_type_params
                                )
                            if decl.name:
                                scopes[-1].add(decl.name)
                if stmt.condition is not None:
                    self._disambiguate_expr_lambdas(stmt.condition, scopes, top_level_values, active_type_params)
                if stmt.update is not None:
                    self._disambiguate_expr_lambdas(stmt.update, scopes, top_level_values, active_type_params)
                self._disambiguate_block(stmt.body, scopes, top_level_values, active_type_params)
                scopes.pop()
            elif isinstance(stmt, SwitchStmt):
                self._disambiguate_expr_lambdas(stmt.value, scopes, top_level_values, active_type_params)
                for clause in stmt.cases:
                    if clause.value is not None:
                        self._disambiguate_expr_lambdas(clause.value, scopes, top_level_values, active_type_params)
                    scopes.append(set())
                    self._disambiguate_statement_list(clause.body, scopes, top_level_values, active_type_params)
                    scopes.pop()
            elif isinstance(stmt, TryCatchStmt):
                self._disambiguate_block(stmt.try_block, scopes, top_level_values, active_type_params)
                if stmt.catch_block is not None:
                    scopes.append({stmt.catch_var} if stmt.catch_var else set())
                    self._disambiguate_block(stmt.catch_block, scopes, top_level_values, active_type_params)
                    scopes.pop()
                if stmt.finally_block is not None:
                    self._disambiguate_block(stmt.finally_block, scopes, top_level_values, active_type_params)
            else:
                self._disambiguate_expr_lambdas(stmt, scopes, top_level_values, active_type_params)

    def _disambiguate_block(
        self,
        block: Block,
        scopes: list[set[str]],
        top_level_values: set[str],
        active_type_params: frozenset[str],
    ) -> None:
        scopes.append(set())
        self._disambiguate_statement_list(block.statements, scopes, top_level_values, active_type_params)
        scopes.pop()

    def _disambiguate_expr_lambdas(
        self,
        node,
        scopes: list[set[str]],
        top_level_values: set[str],
        active_type_params: frozenset[str],
    ) -> None:
        if node is None:
            return
        if isinstance(node, LambdaExpr):
            scopes.append({p.name for p in node.params if p.name})
            if isinstance(node.body, LambdaBlock):
                self._disambiguate_block(node.body.body, scopes, top_level_values, active_type_params)
            elif isinstance(node.body, LambdaExprBody):
                self._disambiguate_expr_lambdas(node.body.expression, scopes, top_level_values, active_type_params)
            scopes.pop()
            return
        if isinstance(node, list):
            for item in node:
                self._disambiguate_expr_lambdas(item, scopes, top_level_values, active_type_params)
            return
        if hasattr(node, "__dataclass_fields__"):
            for member in fields(node):
                value = getattr(node, member.name)
                if isinstance(value, list) or hasattr(value, "__dataclass_fields__"):
                    self._disambiguate_expr_lambdas(value, scopes, top_level_values, active_type_params)

    _VOID_PARAMETER_ERROR = "A 'void' parameter must be the only one, unnamed and unqualified: write '(void)'"
    _UNNAMED_PARAMETER_ERROR = "Parameter name required: only a function prototype without a body may omit it"

    @staticmethod
    def _resolve_void_typedef(
        type_expr: TypeExpr | None,
        typedefs: dict[str, TypeExpr],
        active_type_params: frozenset[str],
    ) -> tuple[bool, bool]:
        """Classify whether ``type_expr`` resolves to bare ``void`` through typedefs.

        Returns ``(is_void, is_unqualified_bare)``.
        """
        if type_expr is None or type_expr.pointer_depth != 0 or type_expr.generic_args:
            return (False, False)
        current = type_expr
        qualified_or_shaped = False
        seen: set[str] = set()
        while True:
            if (
                current.is_const
                or current.is_volatile
                or current.is_nullable
                or current.is_array
                or current.is_static
                or current.is_extern
                or current.is_register
                or current.is_auto
            ):
                qualified_or_shaped = True
            if current.pointer_depth != 0 or current.generic_args:
                return (False, False)
            if current.base == "void":
                return (True, not qualified_or_shaped)
            if current.base in active_type_params or current.base in seen or current.base not in typedefs:
                return (False, False)
            seen.add(current.base)
            current = typedefs[current.base]

    def _normalize_void_parameters(self, program: Program, typedefs: dict[str, TypeExpr]) -> None:
        """Reduce lone unqualified ``typedef void`` parameter lists to ``()`` (C11 6.7.6.3p10)."""
        self._walk_void_parameters(program, typedefs, report_errors=False)

    def validate_void_and_unnamed_parameters(self, program: Program) -> None:
        """Reject invalid ``typedef void`` parameters and deferred unnamed non-prototype parameters."""
        self._walk_void_parameters(program, self.index.typedef_table, report_errors=True)

    def _walk_void_parameters(self, program: Program, typedefs: dict[str, TypeExpr], *, report_errors: bool) -> None:
        for declaration in self.session.declarations(program):
            with self.session.source(getattr(declaration, "source_file", None)):
                self._visit_void_param_node(declaration, typedefs, frozenset(), report_errors=report_errors)

    def _check_callable_params(
        self,
        params: list,
        typedefs: dict[str, TypeExpr],
        active_type_params: frozenset[str],
        *,
        allow_unnamed: bool,
        report_errors: bool,
    ) -> None:
        if len(params) == 1:
            param = params[0]
            is_void, unqualified_bare = self._resolve_void_typedef(param.type, typedefs, active_type_params)
            if (
                is_void
                and unqualified_bare
                and not param.name
                and not param.keep
                and param.default is None
                and not param.specialize
                and not param.vertex_input
            ):
                if not report_errors:
                    params.clear()
                return
        if not report_errors:
            return
        for param in params:
            is_void, _ = self._resolve_void_typedef(param.type, typedefs, active_type_params)
            if is_void:
                self.session.error(self._VOID_PARAMETER_ERROR, param.line, param.col)
            elif not param.name and not allow_unnamed:
                self.session.error(self._UNNAMED_PARAMETER_ERROR, param.line, param.col)

    def _visit_void_param_node(
        self,
        node,
        typedefs: dict[str, TypeExpr],
        active_type_params: frozenset[str],
        *,
        report_errors: bool,
    ) -> None:
        if node is None:
            return
        if isinstance(node, list):
            for item in node:
                self._visit_void_param_node(item, typedefs, active_type_params, report_errors=report_errors)
            return
        if type(node).__module__ != _AST_MODULE:
            return
        if isinstance(node, TypeExpr):
            if node.base in ("__fn_ptr", "__realtime_fn_ptr") and len(node.generic_args) > 1:
                param_types = node.generic_args[1:]
                if len(param_types) == 1:
                    is_void, unqualified_bare = self._resolve_void_typedef(param_types[0], typedefs, active_type_params)
                    if is_void and unqualified_bare:
                        if not report_errors:
                            del node.generic_args[1:]
                        self._visit_void_param_node(
                            node.generic_args[0], typedefs, active_type_params, report_errors=report_errors
                        )
                        return
                if report_errors:
                    for arg in param_types:
                        is_void, _ = self._resolve_void_typedef(arg, typedefs, active_type_params)
                        if is_void:
                            self.session.error(self._VOID_PARAMETER_ERROR, arg.line or node.line, arg.col or node.col)
            for arg in node.generic_args:
                self._visit_void_param_node(arg, typedefs, active_type_params, report_errors=report_errors)
            return
        next_params = active_type_params
        if isinstance(node, (ClassDecl, InterfaceDecl)):
            if node.generic_params:
                next_params = active_type_params | frozenset(node.generic_params)
            if isinstance(node, InterfaceDecl):
                for method in node.methods:
                    self._check_callable_params(
                        method.params, typedefs, next_params, allow_unnamed=False, report_errors=report_errors
                    )
        elif isinstance(node, FunctionDecl):
            fn_generics = getattr(node, "generic_params", ())
            if fn_generics:
                next_params = active_type_params | frozenset(fn_generics)
            self._check_callable_params(
                node.params,
                typedefs,
                next_params,
                allow_unnamed=node.body is None,
                report_errors=report_errors,
            )
        elif isinstance(node, MethodDecl):
            if node.generic_params:
                next_params = active_type_params | frozenset(node.generic_params)
            self._check_callable_params(
                node.params, typedefs, next_params, allow_unnamed=False, report_errors=report_errors
            )
        elif isinstance(node, RichEnumDecl):
            for variant in node.variants:
                self._check_callable_params(
                    variant.params, typedefs, next_params, allow_unnamed=False, report_errors=report_errors
                )
        elif isinstance(node, LambdaExpr):
            self._check_callable_params(
                node.params, typedefs, next_params, allow_unnamed=False, report_errors=report_errors
            )
        for member in fields(node):
            value = getattr(node, member.name)
            if isinstance(value, list) or type(value).__module__ == _AST_MODULE:
                self._visit_void_param_node(value, typedefs, next_params, report_errors=report_errors)

    def normalize_record_tags(self, program: Program) -> None:
        """Spell every source record's C tag as the record's name (C row 9).

        btrc emits ``typedef struct P P;`` for every source record, so
        ``struct P`` and ``P`` are one C type. Rewriting the written tag, in
        every type position (generic and tuple arguments and ``CFunction``
        signatures included), makes them one btrc type too: one generic
        instance, one assignability rule and one lowering. A tag of another
        kind stays for the wrong-keyword refusal, an SDK record keeps its
        written spelling, and a typedef named for its own tag (``typedef struct
        P P;``) keeps its original for identity-typedef classification. It runs
        before registration, so prototype and global compatibility compare
        one spelling.

        A record named like any generic parameter in the program (``T``,
        ``K``, ``V``, ``Buffer``, the stdlib's included) keeps its written tag
        everywhere and normalizes bare occurrences outside scopes where that
        name is an active type parameter to its tagged spelling (``struct T``,
        ``union V``). Inside a generic scope whose type parameter has that
        name, bare ``T`` stays the type parameter while ``struct T`` and any
        outer declaration's type stay the concrete record so specialization
        never captures them.
        """
        parameters = self._generic_parameter_names(program)
        unshadowed_records: dict[str, str] = {}
        shadowed_records: dict[str, str] = {}
        for declaration in self.session.declarations(program):
            if (
                isinstance(declaration, StructDecl)
                and declaration.name
                and not isinstance(getattr(declaration, "source_file", None), NativeHeaderSource)
            ):
                keyword = TypeSystem.record_keyword(declaration)
                if declaration.name in parameters:
                    shadowed_records.setdefault(declaration.name, keyword)
                else:
                    unshadowed_records.setdefault(declaration.name, keyword)
        if not unshadowed_records and not shadowed_records:
            return
        empty: frozenset[str] = frozenset()
        stack: list[tuple[object, frozenset[str]]] = [
            (declaration, empty) for declaration in self.session.declarations(program)
        ]
        while stack:
            node, shadowed = stack.pop()
            if isinstance(node, list):
                for item in node:
                    stack.append((item, shadowed))
                continue
            if type(node).__module__ != _AST_MODULE:
                continue
            if isinstance(node, TypeExpr):
                self._normalize_record_tag(node, unshadowed_records, shadowed_records, shadowed)
            elif isinstance(node, TypedefDecl) and (
                self._names_its_own_tag(node) or (node.original is not None and node.original.base == node.alias)
            ):
                if node.original is not None:
                    for argument in node.original.generic_args:
                        stack.append((argument, shadowed))
                continue
            next_shadowed = shadowed
            if isinstance(node, (ClassDecl, InterfaceDecl, FunctionDecl, MethodDecl)) and getattr(
                node, "generic_params", ()
            ):
                next_shadowed = shadowed | frozenset(node.generic_params)
            for member in fields(node):
                value = getattr(node, member.name)
                if isinstance(value, list) or type(value).__module__ == _AST_MODULE:
                    stack.append((value, next_shadowed))

    def _generic_parameter_names(self, program: Program) -> set[str]:
        """Every generic parameter a class, interface, function or method declares."""
        names: set[str] = set()
        for declaration in self.session.declarations(program):
            if isinstance(declaration, (ClassDecl, InterfaceDecl, FunctionDecl)):
                names.update(getattr(declaration, "generic_params", ()))
            if isinstance(declaration, ClassDecl):
                for member in declaration.members:
                    names.update(getattr(member, "generic_params", ()))
        return names

    @staticmethod
    def _normalize_record_tag(
        type_expr: TypeExpr,
        unshadowed_records: dict[str, str],
        shadowed_records: dict[str, str],
        shadowed: frozenset[str],
    ) -> None:
        keyword, separator, name = type_expr.base.partition(" ")
        if separator:
            if keyword in ("struct", "union") and unshadowed_records.get(name) == keyword:
                type_expr.base = name
        elif type_expr.base in shadowed_records and type_expr.base not in shadowed:
            type_expr.base = f"{shadowed_records[type_expr.base]} {type_expr.base}"

    @staticmethod
    def _names_its_own_tag(declaration: TypedefDecl) -> bool:
        """``typedef struct P P;`` or ``typedef struct P* P;``: the alias
        reuses the tag's name, which registration must classify unchanged."""
        original = declaration.original
        return (
            original is not None
            and original.base != declaration.alias
            and original.base
            in (f"struct {declaration.alias}", f"union {declaration.alias}", f"enum {declaration.alias}")
        )

    @staticmethod
    def _build_definition_index(program: Program) -> dict[str, tuple[object, str]]:
        index: dict[str, tuple[object, str]] = {}
        for declaration in program.declarations:
            if isinstance(declaration, ClassDecl):
                index.setdefault(declaration.name, (declaration, "class"))
            elif isinstance(declaration, FunctionDecl):
                index.setdefault(declaration.name, (declaration, "function"))
            elif isinstance(declaration, EnumDecl):
                index.setdefault(declaration.name, (declaration, "enum"))
                for value in declaration.values:
                    index.setdefault(value.name, (value, "enum"))
            elif isinstance(declaration, RichEnumDecl):
                index.setdefault(declaration.name, (declaration, "enum"))
                for variant in declaration.variants:
                    index.setdefault(variant.name, (variant, "enum"))
        return index

    def definition(self, name: str) -> tuple[object | None, str]:
        """Return the registered definition site and semantic kind for a name."""
        return self.index.definition_index.get(name, (None, ""))

    def resolve_interface_parents(self, program: Program) -> None:
        declarations = {
            declaration.name: declaration
            for declaration in self.session.declarations(program)
            if isinstance(declaration, InterfaceDecl)
        }
        visiting: set[str] = set()
        done: set[str] = set()

        def resolve(name: str) -> None:
            if name in done:
                return
            declaration = declarations[name]
            if name in visiting:
                self.session.error(
                    f"Circular interface inheritance involving '{name}'", declaration.line, declaration.col
                )
                return
            visiting.add(name)
            info = self.index.interface_table[name]
            if info.parent:
                if info.parent not in self.index.interface_table:
                    self.session.error(f"Parent interface '{info.parent}' not found", declaration.line, declaration.col)
                else:
                    resolve(info.parent)
                    inherited = dict(self.index.interface_table[info.parent].methods)
                    inherited.update(info.methods)
                    info.methods = inherited
            visiting.remove(name)
            done.add(name)

        for name in declarations:
            resolve(name)

    def _resolve_value_generic_type(self, t: TypeExpr | None) -> TypeExpr | None:
        if t is None:
            return None
        seen: set[str] = set()
        cur = t
        while cur.base in self.index.typedef_table and cur.base not in seen:
            seen.add(cur.base)
            target = self.index.typedef_table[cur.base]
            cur = TypeExpr(
                base=target.base,
                generic_args=list(target.generic_args),
                pointer_depth=cur.pointer_depth + target.pointer_depth,
                is_array=cur.is_array or target.is_array,
                is_nullable=cur.is_nullable or target.is_nullable,
            )
        return cur

    def _collect_value_generic_params(self, generic_value_params, owner_label: str) -> dict[str, TypeExpr]:
        result: dict[str, TypeExpr] = {}
        for gp in generic_value_params or []:
            canonical = self._resolve_value_generic_type(gp.value_type)
            if not ValueGenericEvaluator.is_valid_value_generic_type(canonical, self.index.enum_table):
                self.session.error(
                    f"Value generic parameter '{gp.name}' on {owner_label} must have an integral, bool, or plain enum type",
                    gp.line,
                    gp.col,
                )
            elif gp.value_type is not None:
                result[gp.name] = gp.value_type
        return result

    def _register_interface(self, declaration: InterfaceDecl, top_level: TopLevelRegistrar) -> None:
        policy = self
        top_level.claim_name(
            declaration.name,
            "interface",
            declaration.name_line or declaration.line,
            declaration.name_col or declaration.col,
        )
        policy.validate_generic_parameter_names(
            declaration.generic_params, f"interface '{declaration.name}'", declaration.line, declaration.col
        )
        iface_val_params = self._collect_value_generic_params(
            declaration.generic_value_params, f"interface '{declaration.name}'"
        )
        info = InterfaceInfo(
            name=declaration.name,
            parent=declaration.parent,
            generic_params=declaration.generic_params,
            generic_value_params=iface_val_params,
        )
        for method in declaration.methods:
            policy.validate_name(
                method.name,
                "Interface method",
                method.name_line or method.line,
                method.name_col or method.col,
                allow_magic=True,
                c_name_generated=True,
            )
            policy.validate_parameter_names(method.params, f"interface method '{declaration.name}.{method.name}'")
            policy.validate_array_return(method, declaration.name)
            if method.name in info.methods:
                self.session.error(
                    f"Duplicate method '{method.name}' in interface '{declaration.name}'", method.line, method.col
                )
            info.methods[method.name] = method
        self.index.interface_table[declaration.name] = info

    def _register_class(
        self,
        declaration: ClassDecl,
        top_level: TopLevelRegistrar,
        inheritance: InheritanceResolver,
    ) -> None:
        policy = self
        origin = declaration.source_file
        top_level.claim_name(
            declaration.name,
            "class",
            declaration.name_line or declaration.line,
            declaration.name_col or declaration.col,
            trusted_hosted=isinstance(origin, NativeHeaderSource)
            and origin.language == "c"
            and origin.resource is not None
            and origin.resource.name == declaration.name
            and origin.resource.ownership == "unique",
        )
        policy.validate_generic_parameter_names(
            declaration.generic_params, f"class '{declaration.name}'", declaration.line, declaration.col
        )
        cls_val_params = self._collect_value_generic_params(
            declaration.generic_value_params, f"class '{declaration.name}'"
        )
        info = ClassInfo(
            name=declaration.name,
            native_language=declaration.source_file.language
            if isinstance(declaration.source_file, NativeHeaderSource)
            else "",
            native_ancestors=declaration.source_file.native_ancestors
            if isinstance(declaration.source_file, NativeHeaderSource)
            else (),
            native_query_type=declaration.source_file.resource_query_type
            if isinstance(declaration.source_file, NativeHeaderSource)
            else "",
            native_invocation=declaration.source_file.invocation
            if isinstance(declaration.source_file, NativeHeaderSource)
            else "",
            native_iid=declaration.source_file.resource.iid
            if isinstance(declaration.source_file, NativeHeaderSource) and declaration.source_file.resource is not None
            else "",
            native_protocol=isinstance(declaration.source_file, NativeHeaderSource)
            and declaration.source_file.objective_c_protocol,
            generic_params=declaration.generic_params,
            generic_value_params=cls_val_params,
            parent=declaration.parent,
            parent_generic_args=list(declaration.parent_generic_args),
            interfaces=declaration.interfaces,
            is_abstract=declaration.is_abstract,
            is_aspect=declaration.is_aspect,
            is_ui=declaration.is_ui,
        )
        fields: set[str] = set()
        methods: set[str] = set()
        properties: set[str] = set()
        members: dict[str, str] = {}
        storage_names = {"__arc", "__rc", "__cycle_safe_rc"}
        for member in declaration.members:
            if isinstance(member, FieldDecl):
                policy.validate_name(
                    member.name, "Field", member.name_line or member.line, member.name_col or member.col
                )
                if member.name in fields:
                    self.session.error(
                        f"Duplicate field '{member.name}' in class '{declaration.name}'", member.line, member.col
                    )
                fields.add(member.name)
                inheritance.claim_member_name(declaration, member, "field", members)
                target = info.static_fields if member.access == "class" else info.fields
                target[member.name] = member
                info.field_owners[member.name] = declaration.name
            elif isinstance(member, MethodDecl):
                policy.validate_name(
                    member.name,
                    "Method",
                    member.name_line or member.line,
                    member.name_col or member.col,
                    allow_magic=True,
                    c_name_generated=True,
                )
                policy.validate_generic_parameter_names(
                    member.generic_params, f"method '{declaration.name}.{member.name}'", member.line, member.col
                )
                policy.validate_parameter_names(member.params, f"method '{declaration.name}.{member.name}'")
                if member.name in methods:
                    self.session.error(
                        f"Duplicate method '{member.name}' in class '{declaration.name}'", member.line, member.col
                    )
                methods.add(member.name)
                inheritance.claim_member_name(declaration, member, "method", members)
                if member.is_constructor:
                    info.constructor = member
                info.methods[member.name] = member
                info.method_owners[member.name] = declaration.name
                if isinstance(declaration.source_file, NativeHeaderSource):
                    contract = declaration.source_file.methods.get(member.name)
                    if contract is not None:
                        info.native_method_contracts[member.name] = contract
            elif isinstance(member, PropertyDecl):
                policy.validate_name(
                    member.name,
                    "Property",
                    member.name_line or member.line,
                    member.name_col or member.col,
                    c_name_generated=True,
                )
                if member.name in properties:
                    self.session.error(
                        f"Duplicate property '{member.name}' in class '{declaration.name}'", member.line, member.col
                    )
                properties.add(member.name)
                inheritance.claim_member_name(declaration, member, "property", members)
                target_props = info.static_properties if member.access == "class" else info.properties
                target_props[member.name] = member
                info.property_owners[member.name] = declaration.name
            storage_name = None
            if isinstance(member, FieldDecl) and member.access != "class":
                storage_name = member.name
            elif (
                isinstance(member, PropertyDecl)
                and member.access != "class"
                and (
                    (member.has_getter and member.getter_body is None)
                    or (member.has_setter and member.setter_body is None)
                )
            ):
                storage_name = f"_prop_{member.name}"
            if storage_name is not None:
                if storage_name in storage_names:
                    self.session.error(
                        f"Instance storage name '{storage_name}' collides with another member in class '{declaration.name}'",
                        member.line,
                        member.col,
                    )
                else:
                    storage_names.add(storage_name)
                    info.instance_storage.append((storage_name, member))
        self.index.class_table[declaration.name] = info
        if declaration.is_aspect:
            self.index.aspect_table[declaration.name] = declaration
        if isinstance(declaration.source_file, NativeHeaderSource) and declaration.source_file.resource is not None:
            resource = declaration.source_file.resource
            self.index.native_lifetime_operations.update((resource.retain, resource.release))

    def register_synthetic_class(self, declaration: ClassDecl) -> None:
        """Register a compiler-synthesized class (e.g. SAM lambda adapter) after initial registration."""
        top_level = TopLevelRegistrar(self, self.session, self.index)
        inheritance = InheritanceResolver(self, self.session, self.index)
        self._register_class(declaration, top_level, inheritance)
        self.index.declared_type_names.add(declaration.name)

    def register_synthetic_function(self, declaration: FunctionDecl) -> None:
        """Register a compiler-synthesized function (e.g. global @state cell accessor)."""
        top_level = TopLevelRegistrar(self, self.session, self.index)
        top_level.register_function(declaration)


class AspectWeaver:
    """Validate @aspect classes and weave compile-time advice directly into target AST bodies."""

    _HOOK_NAMES = frozenset({"enter", "exit", "onThrow", "around"})

    def __init__(self, session: AnalysisSession, index: DeclarationIndex) -> None:
        self.session = session
        self.index = index
        self._next_id = 0

    def weave_program(self, program: Program) -> None:
        for aspect in self.index.aspect_table.values():
            with self.session.source(getattr(aspect, "source_file", None)):
                self._validate_aspect_class(aspect)
        for decl in self.session.declarations(program):
            self._validate_declaration_decorators(decl)
        if not self.index.aspect_table:
            return
        for decl in self.session.declarations(program):
            if isinstance(decl, FunctionDecl):
                self._weave_callable(decl, None)
            elif isinstance(decl, ClassDecl) and not decl.is_aspect:
                for member in decl.members:
                    if isinstance(member, MethodDecl):
                        self._weave_callable(member, decl)

    @staticmethod
    def _is_type_name(type_expr: TypeExpr | None, name: str, *, allow_class_ptr: bool = False) -> bool:
        if type_expr is None or type_expr.base != name or type_expr.is_array or type_expr.generic_args:
            return False
        if type_expr.is_nullable:
            return False
        return type_expr.pointer_depth in (0, 1) if allow_class_ptr else type_expr.pointer_depth == 0

    def _validate_aspect_class(self, aspect: ClassDecl) -> None:
        if aspect.generic_params:
            self.session.error(f"@aspect class '{aspect.name}' cannot be generic", aspect.line, aspect.col)
        if aspect.parent:
            self.session.error(f"@aspect class '{aspect.name}' cannot extend another class", aspect.line, aspect.col)
        for member in aspect.members:
            if not isinstance(member, MethodDecl) or member.is_constructor:
                continue
            if member.name not in self._HOOK_NAMES:
                continue
            if member.access != "public":
                self.session.error(
                    f"@aspect hook '{aspect.name}.{member.name}' must be public", member.line, member.col
                )
            if not self._is_type_name(member.return_type, "void"):
                self.session.error(
                    f"@aspect hook '{aspect.name}.{member.name}' must return void", member.line, member.col
                )
            if member.name == "onThrow":
                if (
                    len(member.params) != 2
                    or not self._is_type_name(member.params[0].type, "CallSite", allow_class_ptr=True)
                    or not self._is_type_name(member.params[1].type, "string")
                ):
                    self.session.error(
                        f"@aspect hook '{aspect.name}.onThrow' must have signature (CallSite call, string error)",
                        member.line,
                        member.col,
                    )
            else:
                if len(member.params) != 1 or not self._is_type_name(
                    member.params[0].type, "CallSite", allow_class_ptr=True
                ):
                    self.session.error(
                        f"@aspect hook '{aspect.name}.{member.name}' must have signature (CallSite call)",
                        member.line,
                        member.col,
                    )
            if member.name != "around" and member.params and member.body is not None:
                self._forbid_proceed(member.body, member.params[0].name)

    def _forbid_proceed(self, node, call_param: str) -> None:
        if node is None or isinstance(node, (str, int, float, bool, TypeExpr)):
            return
        if isinstance(node, list):
            for item in node:
                self._forbid_proceed(item, call_param)
            return
        if (
            isinstance(node, CallExpr)
            and isinstance(node.callee, FieldAccessExpr)
            and isinstance(node.callee.obj, Identifier)
            and node.callee.obj.name == call_param
            and node.callee.field == "proceed"
        ):
            self.session.error("CallSite.proceed() is only valid inside an @aspect 'around' hook", node.line, node.col)
        if is_dataclass(node):
            for f in fields(node):
                if f.name not in {"line", "col", "source_file", "name_line", "name_col"}:
                    self._forbid_proceed(getattr(node, f.name), call_param)

    def _validate_decorator_list(
        self, decorators: list[Decorator], *, allow_aspect: bool, is_gpu: bool = False
    ) -> None:
        for dec in decorators:
            if dec.name == "skip":
                for arg in dec.args:
                    if not isinstance(arg, Identifier) or arg.name not in self.index.aspect_table:
                        target = arg.name if isinstance(arg, Identifier) else "<expr>"
                        self.session.error(f"@skip target '{target}' is not a declared @aspect", dec.line, dec.col)
                continue
            if dec.name in self.index.aspect_table:
                if not allow_aspect:
                    self.session.error(
                        f"@aspect '@{dec.name}' can only be applied to classes, methods, or functions",
                        dec.line,
                        dec.col,
                    )
                    continue
                if is_gpu:
                    self.session.error(f"@aspect '@{dec.name}' cannot be applied to @gpu functions", dec.line, dec.col)
                    continue
                aspect = self.index.aspect_table[dec.name]
                ctor = next((m for m in aspect.members if isinstance(m, MethodDecl) and m.is_constructor), None)
                if ctor is None:
                    if dec.args:
                        self.session.error(f"@aspect '@{dec.name}' takes no arguments", dec.line, dec.col)
                else:
                    max_args = len(ctor.params)
                    min_args = sum(1 for p in ctor.params if p.default is None)
                    if not (min_args <= len(dec.args) <= max_args):
                        self.session.error(
                            f"@aspect '@{dec.name}' expects {min_args} to {max_args} argument(s), got {len(dec.args)}",
                            dec.line,
                            dec.col,
                        )
                continue
            if dec.name in self.index.annotation_table:
                if dec.args:
                    self.session.error(f"Custom annotation '@{dec.name}' does not take arguments", dec.line, dec.col)
                continue
            self.session.error(f"Unknown annotation '@{dec.name}'", dec.line, dec.col)

    def _validate_declaration_decorators(self, decl) -> None:
        if isinstance(decl, ClassDecl):
            self._validate_decorator_list(decl.decorators, allow_aspect=not decl.is_aspect)
            for member in decl.members:
                if isinstance(member, MethodDecl):
                    self._validate_decorator_list(
                        member.decorators,
                        allow_aspect=not decl.is_aspect,
                        is_gpu=member.gpu is not None,
                    )
                elif isinstance(member, (FieldDecl, PropertyDecl)):
                    self._validate_decorator_list(member.decorators, allow_aspect=False)
        elif isinstance(decl, FunctionDecl):
            self._validate_decorator_list(decl.decorators, allow_aspect=True, is_gpu=decl.gpu is not None)
        elif isinstance(decl, InterfaceDecl):
            self._validate_decorator_list(decl.decorators, allow_aspect=False)
            for sig in decl.methods:
                self._validate_decorator_list(sig.decorators, allow_aspect=False)
        elif isinstance(decl, (StructDecl, EnumDecl, RichEnumDecl)):
            self._validate_decorator_list(decl.decorators, allow_aspect=False)

    def _weave_callable(self, target: FunctionDecl | MethodDecl, owner: ClassDecl | None) -> None:
        if target.body is None or target.gpu is not None:
            return
        skipped: set[str] = set()
        for dec in target.decorators:
            if dec.name == "skip":
                for arg in dec.args:
                    if isinstance(arg, Identifier):
                        skipped.add(arg.name)
        applied: list[Decorator] = []
        if (
            owner is not None
            and isinstance(target, MethodDecl)
            and target.access == "public"
            and not target.is_constructor
            and target.name != "__del__"
            and not target.is_abstract
        ):
            for dec in owner.decorators:
                if dec.name in self.index.aspect_table and dec.name not in skipped:
                    applied.append(dec)
        for dec in target.decorators:
            if dec.name in self.index.aspect_table and dec.name not in skipped:
                applied.append(dec)
        if not applied:
            return

        class_name = owner.name if owner is not None else ""
        method_name = target.name
        qualified_name = f"{class_name}.{method_name}" if class_name else method_name
        is_void = self._is_type_name(target.return_type, "void")
        is_realtime = bool(getattr(target, "is_realtime", False))
        stmts = list(target.body.statements)

        for dec in reversed(applied):
            aspect = self.index.aspect_table[dec.name]
            stmts = self._apply_one_aspect(
                stmts,
                dec,
                aspect,
                class_name=class_name,
                method_name=method_name,
                qualified_name=qualified_name,
                return_type=target.return_type,
                is_void=is_void,
                is_realtime=is_realtime,
            )
        target.body = Block(statements=stmts, line=target.body.line, col=target.body.col)

    def _apply_one_aspect(
        self,
        inner_stmts: list,
        dec: Decorator,
        aspect: ClassDecl,
        *,
        class_name: str,
        method_name: str,
        qualified_name: str,
        return_type: TypeExpr,
        is_void: bool,
        is_realtime: bool,
    ) -> list:
        wid = self._next_id
        self._next_id += 1
        pfx = f"_asp_{wid}_"
        line, col = dec.line, dec.col

        field_map: dict[str, str] = {}
        preamble: list = []
        for member in aspect.members:
            if isinstance(member, FieldDecl) and member.access != "class":
                local_name = pfx + member.name
                field_map[member.name] = local_name
                init = (
                    self._rewrite_expr(
                        copy.deepcopy(member.initializer), "", {}, field_map, class_name, method_name, qualified_name
                    )
                    if member.initializer is not None
                    else None
                )
                preamble.append(
                    VarDeclStmt(
                        type=copy.deepcopy(member.type),
                        name=local_name,
                        initializer=init,
                        line=line,
                        col=col,
                        name_line=line,
                        name_col=col,
                    )
                )

        ctor = next((m for m in aspect.members if isinstance(m, MethodDecl) and m.is_constructor), None)
        if ctor is not None:
            param_map: dict[str, str] = {}
            named_args: dict[str, object] = {}
            positional: list = []
            for idx, arg in enumerate(dec.args):
                aname = dec.arg_names[idx] if idx < len(dec.arg_names) else ""
                if aname:
                    named_args[aname] = arg
                else:
                    positional.append(arg)
            pos_idx = 0
            for param in ctor.params:
                arg_local = pfx + "arg_" + param.name
                param_map[param.name] = arg_local
                if param.name in named_args:
                    arg_val = copy.deepcopy(named_args[param.name])
                elif pos_idx < len(positional):
                    arg_val = copy.deepcopy(positional[pos_idx])
                    pos_idx += 1
                elif param.default is not None:
                    arg_val = copy.deepcopy(param.default)
                else:
                    arg_val = None
                preamble.append(
                    VarDeclStmt(
                        type=copy.deepcopy(param.type),
                        name=arg_local,
                        initializer=arg_val,
                        line=line,
                        col=col,
                        name_line=line,
                        name_col=col,
                    )
                )
            if ctor.body is not None:
                ctor_stmts = self._instantiate_hook_stmts(
                    ctor.body.statements,
                    call_param="",
                    param_map=param_map,
                    field_map=field_map,
                    local_pfx=pfx + "ctor_",
                    class_name=class_name,
                    method_name=method_name,
                    qualified_name=qualified_name,
                    end_label=pfx + "ctor_end",
                )
                preamble.extend(ctor_stmts)

        hooks: dict[str, MethodDecl] = {}
        for member in aspect.members:
            if isinstance(member, MethodDecl) and not member.is_constructor and member.name in self._HOOK_NAMES:
                hooks[member.name] = member

        core = inner_stmts
        if "around" in hooks and hooks["around"].body is not None:
            around_hook = hooks["around"]
            call_param = around_hook.params[0].name if around_hook.params else ""
            proceed_label = pfx + "proceed"
            ret_var = pfx + "ret"
            rewritten_core, used_proceed_label = self._rewrite_returns_to_goto(
                core, is_void=is_void, ret_var=ret_var, label=proceed_label
            )
            proceed_body = list(rewritten_core)
            if used_proceed_label:
                proceed_body.append(LabelStmt(name=proceed_label, line=line, col=col))
            proceed_block = Block(statements=proceed_body, line=line, col=col)
            around_stmts = self._instantiate_hook_stmts(
                around_hook.body.statements,
                call_param=call_param,
                param_map={},
                field_map=field_map,
                local_pfx=pfx + "around_",
                class_name=class_name,
                method_name=method_name,
                qualified_name=qualified_name,
                end_label=pfx + "around_end",
                proceed_block=proceed_block,
            )
            if is_void:
                core = around_stmts
            else:
                core = [
                    VarDeclStmt(
                        type=copy.deepcopy(return_type),
                        name=ret_var,
                        initializer=None,
                        line=line,
                        col=col,
                        name_line=line,
                        name_col=col,
                    ),
                    *around_stmts,
                    ReturnStmt(value=Identifier(name=ret_var, line=line, col=col), line=line, col=col),
                ]

        enter_stmts: list = []
        if "enter" in hooks and hooks["enter"].body is not None:
            enter_hook = hooks["enter"]
            enter_stmts = self._instantiate_hook_stmts(
                enter_hook.body.statements,
                call_param=enter_hook.params[0].name if enter_hook.params else "",
                param_map={},
                field_map=field_map,
                local_pfx=pfx + "enter_",
                class_name=class_name,
                method_name=method_name,
                qualified_name=qualified_name,
                end_label=pfx + "enter_end",
            )

        has_on_throw = "onThrow" in hooks and hooks["onThrow"].body is not None
        has_exit = "exit" in hooks and hooks["exit"].body is not None

        exit_stmts: list = []
        if has_exit:
            exit_hook = hooks["exit"]
            exit_stmts = self._instantiate_hook_stmts(
                exit_hook.body.statements,
                call_param=exit_hook.params[0].name if exit_hook.params else "",
                param_map={},
                field_map=field_map,
                local_pfx=pfx + "exit_",
                class_name=class_name,
                method_name=method_name,
                qualified_name=qualified_name,
                end_label=pfx + "exit_end",
            )

        if has_on_throw or has_exit:
            if is_realtime and has_exit and not has_on_throw:
                exit_label = pfx + "exit"
                ret_var = pfx + "ret"
                rewritten_core, used_label = self._rewrite_returns_to_goto(
                    core, is_void=is_void, ret_var=ret_var, label=exit_label
                )
                wrapped: list = []
                if not is_void:
                    wrapped.append(
                        VarDeclStmt(
                            type=copy.deepcopy(return_type),
                            name=ret_var,
                            initializer=None,
                            line=line,
                            col=col,
                            name_line=line,
                            name_col=col,
                        )
                    )
                wrapped.append(Block(statements=rewritten_core, line=line, col=col))
                if used_label:
                    wrapped.append(LabelStmt(name=exit_label, line=line, col=col))
                wrapped.extend(exit_stmts)
                if not is_void:
                    wrapped.append(ReturnStmt(value=Identifier(name=ret_var, line=line, col=col), line=line, col=col))
            else:
                catch_var = ""
                catch_type = None
                catch_block = None
                if has_on_throw:
                    ot_hook = hooks["onThrow"]
                    catch_var = pfx + "err"
                    catch_type = TypeExpr(base="string", line=line, col=col)
                    err_param = ot_hook.params[1].name if len(ot_hook.params) >= 2 else ""
                    ot_stmts = self._instantiate_hook_stmts(
                        ot_hook.body.statements,
                        call_param=ot_hook.params[0].name if ot_hook.params else "",
                        param_map={err_param: catch_var} if err_param else {},
                        field_map=field_map,
                        local_pfx=pfx + "throw_",
                        class_name=class_name,
                        method_name=method_name,
                        qualified_name=qualified_name,
                        end_label=pfx + "throw_end",
                    )
                    ot_stmts.append(ThrowStmt(expr=Identifier(name=catch_var, line=line, col=col), line=line, col=col))
                    catch_block = Block(statements=ot_stmts, line=line, col=col)
                finally_block = Block(statements=exit_stmts, line=line, col=col) if has_exit else None
                wrapped = [
                    TryCatchStmt(
                        try_block=Block(statements=core, line=line, col=col),
                        catch_var=catch_var,
                        catch_type=catch_type,
                        catch_block=catch_block,
                        finally_block=finally_block,
                        line=line,
                        col=col,
                    )
                ]
        else:
            wrapped = core

        return preamble + enter_stmts + wrapped

    def _instantiate_hook_stmts(
        self,
        raw_stmts: list,
        *,
        call_param: str,
        param_map: dict[str, str],
        field_map: dict[str, str],
        local_pfx: str,
        class_name: str,
        method_name: str,
        qualified_name: str,
        end_label: str,
        proceed_block: Block | None = None,
    ) -> list:
        cloned = [copy.deepcopy(s) for s in raw_stmts]
        env = dict(param_map)
        out, used_end = self._rewrite_stmt_list(
            cloned,
            call_param=call_param,
            env=env,
            field_map=field_map,
            local_pfx=local_pfx,
            class_name=class_name,
            method_name=method_name,
            qualified_name=qualified_name,
            end_label=end_label,
            proceed_block=proceed_block,
        )
        if used_end:
            out.append(LabelStmt(name=end_label))
        return out

    def _rewrite_stmt_list(
        self,
        stmts: list,
        *,
        call_param: str,
        env: dict[str, str],
        field_map: dict[str, str],
        local_pfx: str,
        class_name: str,
        method_name: str,
        qualified_name: str,
        end_label: str,
        proceed_block: Block | None,
    ) -> tuple[list, bool]:
        local_env = dict(env)
        used_end = False
        result: list = []
        for stmt in stmts:
            if (
                proceed_block is not None
                and isinstance(stmt, ExprStmt)
                and isinstance(stmt.expr, CallExpr)
                and isinstance(stmt.expr.callee, FieldAccessExpr)
                and isinstance(stmt.expr.callee.obj, Identifier)
                and stmt.expr.callee.obj.name == call_param
                and stmt.expr.callee.field == "proceed"
            ):
                result.append(copy.deepcopy(proceed_block))
                continue
            if isinstance(stmt, ReturnStmt):
                used_end = True
                result.append(GotoStmt(name=end_label, line=stmt.line, col=stmt.col))
                continue
            if isinstance(stmt, VarDeclStmt):
                if stmt.initializer is not None:
                    stmt.initializer = self._rewrite_expr(
                        stmt.initializer, call_param, local_env, field_map, class_name, method_name, qualified_name
                    )
                new_name = local_pfx + stmt.name
                local_env[stmt.name] = new_name
                stmt.name = new_name
                result.append(stmt)
                continue
            if isinstance(stmt, Block):
                sub, sub_end = self._rewrite_stmt_list(
                    stmt.statements,
                    call_param=call_param,
                    env=local_env,
                    field_map=field_map,
                    local_pfx=local_pfx,
                    class_name=class_name,
                    method_name=method_name,
                    qualified_name=qualified_name,
                    end_label=end_label,
                    proceed_block=proceed_block,
                )
                stmt.statements = sub
                used_end = used_end or sub_end
                result.append(stmt)
                continue
            if isinstance(stmt, IfStmt):
                stmt.condition = self._rewrite_expr(
                    stmt.condition, call_param, local_env, field_map, class_name, method_name, qualified_name
                )
                sub, sub_end = self._rewrite_stmt_list(
                    stmt.then_block.statements,
                    call_param=call_param,
                    env=local_env,
                    field_map=field_map,
                    local_pfx=local_pfx,
                    class_name=class_name,
                    method_name=method_name,
                    qualified_name=qualified_name,
                    end_label=end_label,
                    proceed_block=proceed_block,
                )
                stmt.then_block.statements = sub
                used_end = used_end or sub_end
                eb = stmt.else_block
                while eb is not None:
                    if isinstance(eb, ElseBlock):
                        sub2, sub2_end = self._rewrite_stmt_list(
                            eb.body.statements,
                            call_param=call_param,
                            env=local_env,
                            field_map=field_map,
                            local_pfx=local_pfx,
                            class_name=class_name,
                            method_name=method_name,
                            qualified_name=qualified_name,
                            end_label=end_label,
                            proceed_block=proceed_block,
                        )
                        eb.body.statements = sub2
                        used_end = used_end or sub2_end
                        break
                    if isinstance(eb, ElseIf):
                        eb.if_stmt.condition = self._rewrite_expr(
                            eb.if_stmt.condition,
                            call_param,
                            local_env,
                            field_map,
                            class_name,
                            method_name,
                            qualified_name,
                        )
                        sub2, sub2_end = self._rewrite_stmt_list(
                            eb.if_stmt.then_block.statements,
                            call_param=call_param,
                            env=local_env,
                            field_map=field_map,
                            local_pfx=local_pfx,
                            class_name=class_name,
                            method_name=method_name,
                            qualified_name=qualified_name,
                            end_label=end_label,
                            proceed_block=proceed_block,
                        )
                        eb.if_stmt.then_block.statements = sub2
                        used_end = used_end or sub2_end
                        eb = eb.if_stmt.else_block
                    else:
                        break
                result.append(stmt)
                continue
            if isinstance(stmt, WhileStmt):
                stmt.condition = self._rewrite_expr(
                    stmt.condition, call_param, local_env, field_map, class_name, method_name, qualified_name
                )
                sub, sub_end = self._rewrite_stmt_list(
                    stmt.body.statements,
                    call_param=call_param,
                    env=local_env,
                    field_map=field_map,
                    local_pfx=local_pfx,
                    class_name=class_name,
                    method_name=method_name,
                    qualified_name=qualified_name,
                    end_label=end_label,
                    proceed_block=proceed_block,
                )
                stmt.body.statements = sub
                used_end = used_end or sub_end
                result.append(stmt)
                continue
            if isinstance(stmt, DoWhileStmt):
                sub, sub_end = self._rewrite_stmt_list(
                    stmt.body.statements,
                    call_param=call_param,
                    env=local_env,
                    field_map=field_map,
                    local_pfx=local_pfx,
                    class_name=class_name,
                    method_name=method_name,
                    qualified_name=qualified_name,
                    end_label=end_label,
                    proceed_block=proceed_block,
                )
                stmt.body.statements = sub
                used_end = used_end or sub_end
                stmt.condition = self._rewrite_expr(
                    stmt.condition, call_param, local_env, field_map, class_name, method_name, qualified_name
                )
                result.append(stmt)
                continue
            if isinstance(stmt, CForStmt):
                loop_env = dict(local_env)
                if isinstance(stmt.init, ForInitVar):
                    for vd in stmt.init.declarations:
                        if vd.initializer is not None:
                            vd.initializer = self._rewrite_expr(
                                vd.initializer, call_param, loop_env, field_map, class_name, method_name, qualified_name
                            )
                        new_name = local_pfx + vd.name
                        loop_env[vd.name] = new_name
                        vd.name = new_name
                elif isinstance(stmt.init, ForInitExpr):
                    stmt.init.expression = self._rewrite_expr(
                        stmt.init.expression, call_param, loop_env, field_map, class_name, method_name, qualified_name
                    )
                if stmt.condition is not None:
                    stmt.condition = self._rewrite_expr(
                        stmt.condition, call_param, loop_env, field_map, class_name, method_name, qualified_name
                    )
                if stmt.update is not None:
                    stmt.update = self._rewrite_expr(
                        stmt.update, call_param, loop_env, field_map, class_name, method_name, qualified_name
                    )
                sub, sub_end = self._rewrite_stmt_list(
                    stmt.body.statements,
                    call_param=call_param,
                    env=loop_env,
                    field_map=field_map,
                    local_pfx=local_pfx,
                    class_name=class_name,
                    method_name=method_name,
                    qualified_name=qualified_name,
                    end_label=end_label,
                    proceed_block=proceed_block,
                )
                stmt.body.statements = sub
                used_end = used_end or sub_end
                result.append(stmt)
                continue
            if isinstance(stmt, (ForInStmt, ParallelForStmt)):
                stmt.iterable = self._rewrite_expr(
                    stmt.iterable, call_param, local_env, field_map, class_name, method_name, qualified_name
                )
                loop_env = dict(local_env)
                new_v1 = local_pfx + stmt.var_name
                loop_env[stmt.var_name] = new_v1
                stmt.var_name = new_v1
                if getattr(stmt, "var_name2", None):
                    new_v2 = local_pfx + stmt.var_name2
                    loop_env[stmt.var_name2] = new_v2
                    stmt.var_name2 = new_v2
                sub, sub_end = self._rewrite_stmt_list(
                    stmt.body.statements,
                    call_param=call_param,
                    env=loop_env,
                    field_map=field_map,
                    local_pfx=local_pfx,
                    class_name=class_name,
                    method_name=method_name,
                    qualified_name=qualified_name,
                    end_label=end_label,
                    proceed_block=proceed_block,
                )
                stmt.body.statements = sub
                used_end = used_end or sub_end
                result.append(stmt)
                continue
            if isinstance(stmt, TryCatchStmt):
                sub, sub_end = self._rewrite_stmt_list(
                    stmt.try_block.statements,
                    call_param=call_param,
                    env=local_env,
                    field_map=field_map,
                    local_pfx=local_pfx,
                    class_name=class_name,
                    method_name=method_name,
                    qualified_name=qualified_name,
                    end_label=end_label,
                    proceed_block=proceed_block,
                )
                stmt.try_block.statements = sub
                used_end = used_end or sub_end
                if stmt.catch_block is not None:
                    catch_env = dict(local_env)
                    if stmt.catch_var:
                        new_cv = local_pfx + stmt.catch_var
                        catch_env[stmt.catch_var] = new_cv
                        stmt.catch_var = new_cv
                    csub, csub_end = self._rewrite_stmt_list(
                        stmt.catch_block.statements,
                        call_param=call_param,
                        env=catch_env,
                        field_map=field_map,
                        local_pfx=local_pfx,
                        class_name=class_name,
                        method_name=method_name,
                        qualified_name=qualified_name,
                        end_label=end_label,
                        proceed_block=proceed_block,
                    )
                    stmt.catch_block.statements = csub
                    used_end = used_end or csub_end
                if stmt.finally_block is not None:
                    fsub, fsub_end = self._rewrite_stmt_list(
                        stmt.finally_block.statements,
                        call_param=call_param,
                        env=local_env,
                        field_map=field_map,
                        local_pfx=local_pfx,
                        class_name=class_name,
                        method_name=method_name,
                        qualified_name=qualified_name,
                        end_label=end_label,
                        proceed_block=proceed_block,
                    )
                    stmt.finally_block.statements = fsub
                    used_end = used_end or fsub_end
                result.append(stmt)
                continue
            if isinstance(stmt, SwitchStmt):
                stmt.value = self._rewrite_expr(
                    stmt.value, call_param, local_env, field_map, class_name, method_name, qualified_name
                )
                for case in stmt.cases:
                    if case.value is not None:
                        case.value = self._rewrite_expr(
                            case.value, call_param, local_env, field_map, class_name, method_name, qualified_name
                        )
                    csub, csub_end = self._rewrite_stmt_list(
                        case.body,
                        call_param=call_param,
                        env=local_env,
                        field_map=field_map,
                        local_pfx=local_pfx,
                        class_name=class_name,
                        method_name=method_name,
                        qualified_name=qualified_name,
                        end_label=end_label,
                        proceed_block=proceed_block,
                    )
                    case.body = csub
                    used_end = used_end or csub_end
                result.append(stmt)
                continue
            if isinstance(stmt, ExprStmt):
                stmt.expr = self._rewrite_expr(
                    stmt.expr, call_param, local_env, field_map, class_name, method_name, qualified_name
                )
                result.append(stmt)
                continue
            if isinstance(stmt, ThrowStmt):
                stmt.expr = self._rewrite_expr(
                    stmt.expr, call_param, local_env, field_map, class_name, method_name, qualified_name
                )
                result.append(stmt)
                continue
            if isinstance(stmt, (GotoStmt, LabelStmt)):
                stmt.name = local_pfx + stmt.name
                result.append(stmt)
                continue
            result.append(stmt)
        return result, used_end

    def _rewrite_expr(
        self,
        node,
        call_param: str,
        env: dict[str, str],
        field_map: dict[str, str],
        class_name: str,
        method_name: str,
        qualified_name: str,
    ):
        if node is None or isinstance(node, (str, int, float, bool, TypeExpr)):
            return node
        if isinstance(node, list):
            return [
                self._rewrite_expr(item, call_param, env, field_map, class_name, method_name, qualified_name)
                for item in node
            ]
        if isinstance(node, FieldAccessExpr):
            if call_param and isinstance(node.obj, Identifier) and node.obj.name == call_param:
                if node.field == "className":
                    return StringLiteral(value=f'"{class_name}"', line=node.line, col=node.col)
                if node.field == "methodName":
                    return StringLiteral(value=f'"{method_name}"', line=node.line, col=node.col)
                if node.field == "qualifiedName":
                    return StringLiteral(value=f'"{qualified_name}"', line=node.line, col=node.col)
            if isinstance(node.obj, SelfExpr) and node.field in field_map:
                return Identifier(name=field_map[node.field], line=node.line, col=node.col)
            node.obj = self._rewrite_expr(node.obj, call_param, env, field_map, class_name, method_name, qualified_name)
            return node
        if isinstance(node, Identifier):
            if node.name in env:
                node.name = env[node.name]
            return node
        if isinstance(node, FStringLiteral):
            for part in node.parts:
                if isinstance(part, FStringExpr):
                    part.expression = self._rewrite_expr(
                        part.expression, call_param, env, field_map, class_name, method_name, qualified_name
                    )
            return node
        if isinstance(node, LambdaExpr):
            inner_env = {k: v for k, v in env.items() if all(p.name != k for p in node.params)}
            if isinstance(node.body, LambdaExprBody):
                node.body.expression = self._rewrite_expr(
                    node.body.expression, call_param, inner_env, field_map, class_name, method_name, qualified_name
                )
            elif isinstance(node.body, LambdaBlock):
                sub, _ = self._rewrite_stmt_list(
                    node.body.body.statements,
                    call_param=call_param,
                    env=inner_env,
                    field_map=field_map,
                    local_pfx="_aspl_",
                    class_name=class_name,
                    method_name=method_name,
                    qualified_name=qualified_name,
                    end_label="",
                    proceed_block=None,
                )
                node.body.body.statements = sub
            return node
        if is_dataclass(node):
            for f in fields(node):
                if f.name in {"line", "col", "source_file", "name_line", "name_col"}:
                    continue
                val = getattr(node, f.name)
                rewritten = self._rewrite_expr(val, call_param, env, field_map, class_name, method_name, qualified_name)
                if rewritten is not val:
                    setattr(node, f.name, rewritten)
        return node

    def _rewrite_returns_to_goto(self, stmts: list, *, is_void: bool, ret_var: str, label: str) -> tuple[list, bool]:
        used = False
        out: list = []
        for stmt in stmts:
            if isinstance(stmt, ReturnStmt):
                used = True
                if is_void or stmt.value is None:
                    out.append(GotoStmt(name=label, line=stmt.line, col=stmt.col))
                else:
                    out.append(
                        Block(
                            statements=[
                                ExprStmt(
                                    expr=AssignExpr(
                                        target=Identifier(name=ret_var, line=stmt.line, col=stmt.col),
                                        op="=",
                                        value=stmt.value,
                                        line=stmt.line,
                                        col=stmt.col,
                                    ),
                                    line=stmt.line,
                                    col=stmt.col,
                                ),
                                GotoStmt(name=label, line=stmt.line, col=stmt.col),
                            ],
                            line=stmt.line,
                            col=stmt.col,
                        )
                    )
                continue
            if isinstance(stmt, Block):
                sub, u = self._rewrite_returns_to_goto(stmt.statements, is_void=is_void, ret_var=ret_var, label=label)
                stmt.statements = sub
                used = used or u
            elif isinstance(stmt, IfStmt):
                sub, u = self._rewrite_returns_to_goto(
                    stmt.then_block.statements, is_void=is_void, ret_var=ret_var, label=label
                )
                stmt.then_block.statements = sub
                used = used or u
                eb = stmt.else_block
                while eb is not None:
                    if isinstance(eb, ElseBlock):
                        sub2, u2 = self._rewrite_returns_to_goto(
                            eb.body.statements, is_void=is_void, ret_var=ret_var, label=label
                        )
                        eb.body.statements = sub2
                        used = used or u2
                        break
                    if isinstance(eb, ElseIf):
                        sub2, u2 = self._rewrite_returns_to_goto(
                            eb.if_stmt.then_block.statements, is_void=is_void, ret_var=ret_var, label=label
                        )
                        eb.if_stmt.then_block.statements = sub2
                        used = used or u2
                        eb = eb.if_stmt.else_block
                    else:
                        break
            elif isinstance(stmt, (WhileStmt, DoWhileStmt, CForStmt, ForInStmt, ParallelForStmt)):
                sub, u = self._rewrite_returns_to_goto(
                    stmt.body.statements, is_void=is_void, ret_var=ret_var, label=label
                )
                stmt.body.statements = sub
                used = used or u
            elif isinstance(stmt, TryCatchStmt):
                sub, u = self._rewrite_returns_to_goto(
                    stmt.try_block.statements, is_void=is_void, ret_var=ret_var, label=label
                )
                stmt.try_block.statements = sub
                used = used or u
                if stmt.catch_block is not None:
                    csub, cu = self._rewrite_returns_to_goto(
                        stmt.catch_block.statements, is_void=is_void, ret_var=ret_var, label=label
                    )
                    stmt.catch_block.statements = csub
                    used = used or cu
                if stmt.finally_block is not None:
                    fsub, fu = self._rewrite_returns_to_goto(
                        stmt.finally_block.statements, is_void=is_void, ret_var=ret_var, label=label
                    )
                    stmt.finally_block.statements = fsub
                    used = used or fu
            elif isinstance(stmt, SwitchStmt):
                for case in stmt.cases:
                    csub, cu = self._rewrite_returns_to_goto(case.body, is_void=is_void, ret_var=ret_var, label=label)
                    case.body = csub
                    used = used or cu
            elif isinstance(stmt, (GotoStmt, LabelStmt)):
                pass
            out.append(stmt)
        return out, used


class StateAndLambdaLowerer:
    """Lower @state reactive declarations and target-typed/SAM arrow lambdas in Stage 3."""

    _STATE_CELL_METHODS = frozenset(
        {"get", "set", "peek", "subscribe", "subscribeWithId", "unsubscribe", "observerCount", "notify"}
    )
    _COMPOUND_ASSIGN_OPS = MappingProxyType(
        {
            "+=": "+",
            "-=": "-",
            "*=": "*",
            "/=": "/",
            "%=": "%",
            "&=": "&",
            "|=": "|",
            "^=": "^",
            "<<=": "<<",
            ">>=": ">>",
        }
    )
    _FN_PTR_BASES = frozenset({"__fn_ptr", "__realtime_fn_ptr"})

    def __init__(
        self,
        session: AnalysisSession,
        index: DeclarationIndex,
        declarations: DeclarationRegistry,
    ) -> None:
        self.session = session
        self.index = index
        self.declarations = declarations
        self._sam_counter = 0
        self._state_fields: dict[tuple[str, str], TypeExpr] = {}
        self._state_globals: dict[str, tuple[TypeExpr, str]] = {}
        self._synthetic_decls: list = []

    def lower_program(self, program: Program) -> None:
        self._collect_and_rewrite_state_globals(program)
        self._collect_and_rewrite_state_fields(program)
        has_state_decls = bool(self._state_fields or self._state_globals)
        for decl in list(program.declarations):
            if isinstance(decl, ClassDecl) and decl.is_aspect:
                continue
            with self.session.source(getattr(decl, "source_file", None)):
                if isinstance(decl, FunctionDecl) and decl.body is not None:
                    self._lower_callable_body(decl, None, has_state_decls)
                elif isinstance(decl, ClassDecl):
                    for member in decl.members:
                        if isinstance(member, MethodDecl) and member.body is not None:
                            self._lower_callable_body(member, decl, has_state_decls)
                        elif isinstance(member, PropertyDecl):
                            if member.getter_body is not None:
                                self._lower_property_body(member, decl, is_setter=False)
                            if member.setter_body is not None:
                                self._lower_property_body(member, decl, is_setter=True)
        for synth in self._synthetic_decls:
            program.declarations.append(synth)
            if isinstance(synth, ClassDecl):
                self.declarations.register_synthetic_class(synth)
            elif isinstance(synth, FunctionDecl):
                self.declarations.register_synthetic_function(synth)

    @staticmethod
    def _infer_literal_type(expr) -> TypeExpr | None:
        if isinstance(expr, IntLiteral):
            return TypeExpr(base="int", line=expr.line, col=expr.col)
        if isinstance(expr, FloatLiteral):
            base = "float" if expr.raw.endswith(("f", "F")) else "double"
            return TypeExpr(base=base, line=expr.line, col=expr.col)
        if isinstance(expr, BoolLiteral):
            return TypeExpr(base="bool", line=expr.line, col=expr.col)
        if isinstance(expr, (StringLiteral, StringConcat, FStringLiteral)):
            return TypeExpr(base="string", line=expr.line, col=expr.col)
        if isinstance(expr, CharLiteral):
            return TypeExpr(base="char", line=expr.line, col=expr.col)
        return None

    @staticmethod
    def _state_cell_type(inner: TypeExpr, line: int = 0, col: int = 0, *, nullable: bool = False) -> TypeExpr:
        return TypeExpr(
            base="StateCell",
            generic_args=[copy.deepcopy(inner)],
            pointer_depth=1 if nullable else 0,
            is_nullable=nullable,
            line=line,
            col=col,
        )

    @staticmethod
    def _is_state_cell_target(expected: TypeExpr | None) -> bool:
        return expected is not None and expected.base in {"StateCell", "IReactiveSource"}

    @staticmethod
    def _simple_access_path(expr) -> str | None:
        fields_list: list[str] = []
        cur = expr
        while isinstance(cur, FieldAccessExpr):
            if cur.optional:
                return None
            fields_list.append(cur.field)
            cur = cur.obj
        if isinstance(cur, Identifier):
            root = cur.name
        elif isinstance(cur, SelfExpr):
            root = "self"
        else:
            return None
        if not fields_list:
            return root
        fields_list.reverse()
        return root + "." + ".".join(fields_list)

    @classmethod
    def _ternary_branch_narrows_nonnull(cls, cond, branch, truth: bool) -> bool:
        target = cls._simple_access_path(branch)
        if target is None or cond is None:
            return False
        if isinstance(cond, UnaryExpr) and cond.op == "!":
            return cls._ternary_branch_narrows_nonnull(cond.operand, branch, not truth)
        if isinstance(cond, BinaryExpr) and cond.op == "&&" and truth:
            return cls._ternary_branch_narrows_nonnull(cond.left, branch, True) or cls._ternary_branch_narrows_nonnull(
                cond.right, branch, True
            )
        if isinstance(cond, BinaryExpr) and cond.op == "||" and not truth:
            return cls._ternary_branch_narrows_nonnull(cond.left, branch, False) or cls._ternary_branch_narrows_nonnull(
                cond.right, branch, False
            )
        if isinstance(cond, BinaryExpr) and cond.op in ("==", "!=") and (cond.op == "!=") == truth:
            left_null = isinstance(cond.left, NullLiteral) or (
                isinstance(cond.left, Identifier) and cond.left.name == "NULL"
            )
            right_null = isinstance(cond.right, NullLiteral) or (
                isinstance(cond.right, Identifier) and cond.right.name == "NULL"
            )
            if left_null:
                return cls._simple_access_path(cond.right) == target
            if right_null:
                return cls._simple_access_path(cond.left) == target
        return False

    def _collect_and_rewrite_state_globals(self, program: Program) -> None:
        for decl in program.declarations:
            if not isinstance(decl, VarDeclStmt) or not decl.is_state:
                continue
            with self.session.source(getattr(decl, "source_file", None)):
                inner_type = decl.type if decl.type is not None else self._infer_literal_type(decl.initializer)
                if inner_type is None:
                    self.session.error(f"@state variable '{decl.name}' requires an explicit type", decl.line, decl.col)
                    continue
                if decl.initializer is None:
                    self.session.error(f"@state variable '{decl.name}' requires an initializer", decl.line, decl.col)
                    continue
                getter_name = f"btrcStateCell_{decl.name}"
                init_expr = decl.initializer
                cell_type = self._state_cell_type(inner_type, decl.line, decl.col)
                nullable_cell_type = self._state_cell_type(inner_type, decl.line, decl.col, nullable=True)
                decl.type = nullable_cell_type
                decl.initializer = NullLiteral(line=decl.line, col=decl.col)
                decl.is_state = False
                self._state_globals[decl.name] = (copy.deepcopy(inner_type), getter_name)
                if decl.name in self.index.global_declarations:
                    self.index.global_declarations[decl.name] = decl
                # Synthesize: StateCell<T> _state_cell_x() { StateCell<T>? cur = x; if (cur == null) { cur = new StateCell<T>(init); x = cur; } return cur; }
                ln, cl = decl.line, decl.col
                cur_id = Identifier(name="_cur", line=ln, col=cl)
                g_id = Identifier(name=decl.name, line=ln, col=cl)
                getter_fn = FunctionDecl(
                    return_type=copy.deepcopy(cell_type),
                    name=getter_name,
                    params=[],
                    body=Block(
                        statements=[
                            VarDeclStmt(
                                type=copy.deepcopy(nullable_cell_type),
                                name="_cur",
                                initializer=copy.deepcopy(g_id),
                                line=ln,
                                col=cl,
                                name_line=ln,
                                name_col=cl,
                            ),
                            IfStmt(
                                condition=BinaryExpr(
                                    left=copy.deepcopy(cur_id),
                                    op="==",
                                    right=NullLiteral(line=ln, col=cl),
                                    line=ln,
                                    col=cl,
                                ),
                                then_block=Block(
                                    statements=[
                                        VarDeclStmt(
                                            type=copy.deepcopy(cell_type),
                                            name="_fresh",
                                            initializer=NewExpr(
                                                type=copy.deepcopy(cell_type),
                                                args=[init_expr],
                                                arg_names=[""],
                                                line=ln,
                                                col=cl,
                                            ),
                                            line=ln,
                                            col=cl,
                                            name_line=ln,
                                            name_col=cl,
                                        ),
                                        ExprStmt(
                                            expr=AssignExpr(
                                                target=copy.deepcopy(g_id),
                                                op="=",
                                                value=Identifier(name="_fresh", line=ln, col=cl),
                                                line=ln,
                                                col=cl,
                                            ),
                                            line=ln,
                                            col=cl,
                                        ),
                                        ReturnStmt(value=Identifier(name="_fresh", line=ln, col=cl), line=ln, col=cl),
                                    ],
                                    line=ln,
                                    col=cl,
                                ),
                                else_block=None,
                                line=ln,
                                col=cl,
                            ),
                            ReturnStmt(value=copy.deepcopy(cur_id), line=ln, col=cl),
                        ],
                        line=ln,
                        col=cl,
                    ),
                    line=ln,
                    col=cl,
                    name_line=ln,
                    name_col=cl,
                )
                getter_fn.source_file = getattr(decl, "source_file", None)
                self._synthetic_decls.append(getter_fn)

    def _collect_and_rewrite_state_fields(self, program: Program) -> None:
        for decl in program.declarations:
            if not isinstance(decl, ClassDecl) or decl.is_aspect:
                continue
            with self.session.source(getattr(decl, "source_file", None)):
                for member in decl.members:
                    if not isinstance(member, FieldDecl) or not member.is_state:
                        continue
                    inner_type = copy.deepcopy(member.type)
                    cell_type = self._state_cell_type(inner_type, member.line, member.col)
                    self._state_fields[(decl.name, member.name)] = inner_type
                    member.type = cell_type
                    if member.initializer is not None:
                        member.initializer = NewExpr(
                            type=copy.deepcopy(cell_type),
                            args=[member.initializer],
                            arg_names=[""],
                            line=member.line,
                            col=member.col,
                        )
                    member.is_state = False

    @staticmethod
    def _scan_body_needs(body: Block, *, already_has_state: bool) -> tuple[bool, bool]:
        has_state = already_has_state
        has_lambda = False
        stack: list = list(body.statements)
        while stack:
            node = stack.pop()
            if node is None:
                continue
            if isinstance(node, LambdaExpr):
                has_lambda = True
                if has_state:
                    return True, True
            elif isinstance(node, VarDeclStmt) and node.is_state:
                has_state = True
                if has_lambda:
                    return True, True
            if isinstance(node, Block):
                stack.extend(node.statements)
            elif isinstance(node, VarDeclStmt):
                if node.initializer is not None:
                    stack.append(node.initializer)
            elif isinstance(node, ExprStmt):
                stack.append(node.expr)
            elif isinstance(node, ReturnStmt):
                if node.value is not None:
                    stack.append(node.value)
            elif isinstance(node, IfStmt):
                stack.append(node.condition)
                stack.append(node.then_block)
                if node.else_block is not None:
                    stack.append(node.else_block)
            elif isinstance(node, ElseBlock):
                stack.append(node.body)
            elif isinstance(node, ElseIf):
                stack.append(node.if_stmt)
            elif isinstance(node, (WhileStmt, DoWhileStmt)):
                stack.append(node.condition)
                stack.append(node.body)
            elif isinstance(node, CForStmt):
                if isinstance(node.init, ForInitVar):
                    stack.extend(node.init.declarations)
                elif isinstance(node.init, ForInitExpr):
                    stack.append(node.init.expression)
                if node.condition is not None:
                    stack.append(node.condition)
                if node.update is not None:
                    stack.append(node.update)
                stack.append(node.body)
            elif isinstance(node, (ForInStmt, ParallelForStmt)):
                stack.append(node.iterable)
                stack.append(node.body)
            elif isinstance(node, TryCatchStmt):
                stack.append(node.try_block)
                if node.catch_block is not None:
                    stack.append(node.catch_block)
                if node.finally_block is not None:
                    stack.append(node.finally_block)
            elif isinstance(node, SwitchStmt):
                stack.append(node.value)
                for case in node.cases:
                    if case.value is not None:
                        stack.append(case.value)
                    stack.extend(case.body)
            elif isinstance(node, ThrowStmt):
                stack.append(node.expr)
            elif isinstance(node, (GotoStmt, LabelStmt)):
                continue
            elif isinstance(node, CallExpr):
                stack.append(node.callee)
                stack.extend(node.args)
            elif isinstance(node, NewExpr):
                stack.extend(node.args)
            elif isinstance(node, AssignExpr):
                stack.append(node.target)
                stack.append(node.value)
            elif isinstance(node, BinaryExpr):
                stack.append(node.left)
                stack.append(node.right)
            elif isinstance(node, UnaryExpr):
                stack.append(node.operand)
            elif isinstance(node, TernaryExpr):
                stack.append(node.condition)
                stack.append(node.true_expr)
                stack.append(node.false_expr)
            elif isinstance(node, FieldAccessExpr):
                stack.append(node.obj)
            elif isinstance(node, IndexExpr):
                stack.append(node.obj)
                stack.append(node.index)
            elif isinstance(node, CastExpr):
                stack.append(node.expr)
            elif isinstance(node, ListLiteral):
                stack.extend(node.elements)
            elif isinstance(node, MapLiteral):
                for ent in node.entries:
                    stack.append(ent.key)
                    stack.append(ent.value)
            elif isinstance(node, TupleLiteral):
                stack.extend(node.elements)
            elif isinstance(node, FStringLiteral):
                for part in node.parts:
                    if isinstance(part, FStringExpr):
                        stack.append(part.expression)
            elif isinstance(node, (BraceInitializer, CommaExpr)):
                stack.extend(node.elements)
            elif isinstance(node, LambdaExprBody):
                stack.append(node.expression)
            elif isinstance(node, LambdaBlock):
                stack.append(node.body)
        return has_state, has_lambda

    def _lower_callable_body(
        self, callable_: FunctionDecl | MethodDecl, owner: ClassDecl | None, has_state_decls: bool
    ) -> None:
        assert callable_.body is not None
        need_state, need_lambda = self._scan_body_needs(callable_.body, already_has_state=has_state_decls)
        if not need_state and not need_lambda:
            return
        scope_types: dict[str, TypeExpr] = {}
        for param in callable_.params:
            if param.name and param.type is not None:
                scope_types[param.name] = param.type
        owner_type = self._class_type_expr(owner) if owner is not None else None
        is_instance = owner is not None and isinstance(callable_, MethodDecl) and callable_.access != "class"
        if is_instance and owner_type is not None:
            scope_types["self"] = owner_type
        ret_type = callable_.return_type
        if need_state:
            state_vars: dict[str, TypeExpr] = {}
            callable_.body.statements = self._rewrite_state_stmts(
                callable_.body.statements,
                state_vars=state_vars,
                scope_types=dict(scope_types),
                owner=owner,
                expected_return=ret_type,
            )
        if need_lambda:
            enclosing_gparams = list(owner.generic_params) if owner is not None else []
            if isinstance(callable_, MethodDecl) and callable_.generic_params:
                for gp in callable_.generic_params:
                    if gp not in enclosing_gparams:
                        enclosing_gparams.append(gp)
            callable_.body.statements = self._lower_lambda_stmts(
                callable_.body.statements,
                scope_types=dict(scope_types),
                local_names=set(scope_types.keys()),
                owner=owner,
                is_instance=is_instance,
                expected_return=ret_type,
                enclosing_gparams=enclosing_gparams,
                source_file=getattr(owner if owner is not None else callable_, "source_file", None),
            )

    def _lower_property_body(self, prop: PropertyDecl, owner: ClassDecl, *, is_setter: bool) -> None:
        body = prop.setter_body if is_setter else prop.getter_body
        if body is None:
            return
        need_state, need_lambda = self._scan_body_needs(
            body, already_has_state=bool(self._state_fields or self._state_globals)
        )
        if not need_state and not need_lambda:
            return
        scope_types: dict[str, TypeExpr] = {}
        is_instance = prop.access != "class"
        if is_instance:
            scope_types["self"] = self._class_type_expr(owner)
        if is_setter:
            scope_types["value"] = prop.type
        ret_type = TypeExpr(base="void") if is_setter else prop.type
        if need_state:
            body.statements = self._rewrite_state_stmts(
                body.statements,
                state_vars={},
                scope_types=dict(scope_types),
                owner=owner,
                expected_return=ret_type,
            )
        if need_lambda:
            body.statements = self._lower_lambda_stmts(
                body.statements,
                scope_types=dict(scope_types),
                local_names=set(scope_types.keys()),
                owner=owner,
                is_instance=is_instance,
                expected_return=ret_type,
                enclosing_gparams=list(owner.generic_params),
                source_file=getattr(owner, "source_file", None),
            )

    @staticmethod
    def _class_type_expr(cls: ClassDecl) -> TypeExpr:
        return TypeExpr(
            base=cls.name,
            generic_args=[TypeExpr(base=gp) for gp in cls.generic_params],
            line=cls.line,
            col=cls.col,
        )

    # ---- Type resolution helpers (shared by @state pass-through and SAM inference) ----

    def _lookup_class_field_type(
        self, class_name: str, field_name: str, generic_args: list[TypeExpr]
    ) -> TypeExpr | None:
        visited: set[str] = set()
        cur: str | None = class_name
        cur_args = generic_args
        while cur and cur not in visited:
            visited.add(cur)
            info = self.index.class_table.get(cur)
            if info is None:
                break
            subs = {gp: cur_args[i] for i, gp in enumerate(info.generic_params) if i < len(cur_args)}
            fdecl = info.fields.get(field_name) or info.static_fields.get(field_name)
            if fdecl is not None:
                return self._subst_type(fdecl.type, subs)
            pdecl = info.properties.get(field_name) or info.static_properties.get(field_name)
            if pdecl is not None:
                return self._subst_type(pdecl.type, subs)
            if info.parent:
                cur_args = [self._subst_type(a, subs) for a in info.parent_generic_args]
            cur = info.parent
        return None

    def _lookup_method_sig_or_decl(
        self, type_name: str, method_name: str, generic_args: list[TypeExpr]
    ) -> tuple[list[Param], TypeExpr] | None:
        if type_name in self.index.class_table:
            visited: set[str] = set()
            cur: str | None = type_name
            cur_args = generic_args
            while cur and cur not in visited:
                visited.add(cur)
                info = self.index.class_table.get(cur)
                if info is None:
                    break
                subs = {gp: cur_args[i] for i, gp in enumerate(info.generic_params) if i < len(cur_args)}
                m = info.methods.get(method_name)
                if m is not None:
                    if not subs:
                        return m.params, m.return_type
                    params = [
                        Param(
                            type=self._subst_type(p.type, subs) if p.type is not None else None,
                            name=p.name,
                            default=p.default,
                            keep=p.keep,
                            line=p.line,
                            col=p.col,
                        )
                        for p in m.params
                    ]
                    return params, self._subst_type(m.return_type, subs)
                if info.parent:
                    cur_args = [self._subst_type(a, subs) for a in info.parent_generic_args]
                cur = info.parent
        if type_name in self.index.interface_table:
            visited_i: set[str] = set()
            cur_i: str | None = type_name
            while cur_i and cur_i not in visited_i:
                visited_i.add(cur_i)
                iinfo = self.index.interface_table.get(cur_i)
                if iinfo is None:
                    break
                sig = iinfo.methods.get(method_name)
                if sig is not None:
                    return list(sig.params), sig.return_type
                cur_i = iinfo.parent
        return None

    def _subst_type(self, t: TypeExpr, subs: dict[str, TypeExpr]) -> TypeExpr:
        if not subs:
            return t
        if t.base in subs and not t.generic_args:
            rep = copy.deepcopy(subs[t.base])
            rep.pointer_depth += t.pointer_depth
            rep.is_nullable = rep.is_nullable or t.is_nullable
            rep.is_array = rep.is_array or t.is_array
            return rep
        return TypeExpr(
            base=t.base,
            generic_args=[self._subst_type(a, subs) for a in t.generic_args],
            pointer_depth=t.pointer_depth,
            is_array=t.is_array,
            array_size=t.array_size,
            is_const=t.is_const,
            is_nullable=t.is_nullable,
            is_static=t.is_static,
            is_extern=t.is_extern,
            is_volatile=t.is_volatile,
            line=t.line,
            col=t.col,
        )

    def _resolve_typedef(self, t: TypeExpr | None) -> TypeExpr | None:
        seen: set[str] = set()
        cur = t
        while cur is not None and cur.base in self.index.typedef_table and cur.base not in seen:
            seen.add(cur.base)
            target = self.index.typedef_table[cur.base]
            cur = TypeExpr(
                base=target.base,
                generic_args=list(target.generic_args),
                pointer_depth=target.pointer_depth + cur.pointer_depth,
                is_array=target.is_array or cur.is_array,
                is_nullable=target.is_nullable or cur.is_nullable,
                line=cur.line,
                col=cur.col,
            )
        return cur

    def _infer_expr_type(self, expr, scope_types: dict[str, TypeExpr], owner: ClassDecl | None) -> TypeExpr | None:
        if expr is None:
            return None
        lit = self._infer_literal_type(expr)
        if lit is not None:
            return lit
        if isinstance(expr, SelfExpr) and owner is not None:
            return self._class_type_expr(owner)
        if isinstance(expr, Identifier):
            if expr.name in scope_types:
                return scope_types[expr.name]
            g = self.index.global_declarations.get(expr.name)
            if g is not None and getattr(g, "type", None) is not None:
                return g.type
            return None
        if isinstance(expr, NewExpr):
            return expr.type
        if isinstance(expr, CastExpr):
            return expr.target_type
        if isinstance(expr, FieldAccessExpr):
            if isinstance(expr.obj, Identifier) and expr.obj.name in self.index.class_table:
                return self._lookup_class_field_type(expr.obj.name, expr.field, [])
            if isinstance(expr.obj, GenericTypeRef) and expr.obj.type.base in self.index.class_table:
                return self._lookup_class_field_type(expr.obj.type.base, expr.field, expr.obj.type.generic_args)
            recv = self._resolve_typedef(self._infer_expr_type(expr.obj, scope_types, owner))
            if recv is not None and recv.base in self.index.class_table:
                return self._lookup_class_field_type(recv.base, expr.field, recv.generic_args)
            if recv is not None and recv.base in self.index.struct_table:
                member = TypeSystem.record_member(self.index.struct_table[recv.base], expr.field)
                if member is not None:
                    return member.type
            return None
        if isinstance(expr, CallExpr):
            resolved = self._resolve_call_signature(expr.callee, scope_types, owner)
            if resolved is not None:
                return resolved[1]
            return None
        if isinstance(expr, IndexExpr):
            base_t = self._resolve_typedef(self._infer_expr_type(expr.obj, scope_types, owner))
            if base_t is not None:
                if base_t.generic_args and base_t.base in {"Vector", "List", "Array", "Span"}:
                    return base_t.generic_args[0]
                if base_t.is_array:
                    return TypeExpr(
                        base=base_t.base, generic_args=list(base_t.generic_args), pointer_depth=base_t.pointer_depth
                    )
            return None
        if isinstance(expr, TernaryExpr):
            tt = self._infer_expr_type(expr.true_expr, scope_types, owner)
            ft = self._infer_expr_type(expr.false_expr, scope_types, owner)
            if tt is not None and ft is not None:
                if tt.is_nullable and not ft.is_nullable:
                    if self._ternary_branch_narrows_nonnull(expr.condition, expr.true_expr, True):
                        return ft
                    return tt
                if ft.is_nullable and not tt.is_nullable:
                    if self._ternary_branch_narrows_nonnull(expr.condition, expr.false_expr, False):
                        return tt
                    return ft
            return tt or ft
        if isinstance(expr, CommaExpr) and expr.elements:
            return self._infer_expr_type(expr.elements[-1], scope_types, owner)
        if isinstance(expr, ListLiteral) and expr.elements:
            elem_t = self._infer_expr_type(expr.elements[0], scope_types, owner)
            if elem_t is not None:
                return TypeExpr(base="Vector", generic_args=[copy.deepcopy(elem_t)], line=expr.line, col=expr.col)
        return None

    def _resolve_call_signature(
        self, callee, scope_types: dict[str, TypeExpr], owner: ClassDecl | None
    ) -> tuple[list[Param], TypeExpr] | None:
        if isinstance(callee, Identifier):
            if callee.name in scope_types:
                t = self._resolve_typedef(scope_types[callee.name])
                if t is not None and t.base in self._FN_PTR_BASES and t.generic_args:
                    params = [Param(type=copy.deepcopy(pt), name=f"_p{i}") for i, pt in enumerate(t.generic_args[1:])]
                    return params, copy.deepcopy(t.generic_args[0])
            fn = self.index.function_table.get(callee.name)
            if fn is not None:
                return list(fn.params), fn.return_type
            info = self.index.class_table.get(callee.name)
            if info is not None:
                ctor = info.constructor
                params = list(ctor.params) if ctor is not None else []
                return params, TypeExpr(base=callee.name, line=callee.line, col=callee.col)
            return None
        if isinstance(callee, FieldAccessExpr):
            if isinstance(callee.obj, Identifier) and callee.obj.name in self.index.class_table:
                return self._lookup_method_sig_or_decl(callee.obj.name, callee.field, [])
            if isinstance(callee.obj, GenericTypeRef) and callee.obj.type.base in self.index.class_table:
                return self._lookup_method_sig_or_decl(callee.obj.type.base, callee.field, callee.obj.type.generic_args)
            recv = self._resolve_typedef(self._infer_expr_type(callee.obj, scope_types, owner))
            if recv is not None:
                return self._lookup_method_sig_or_decl(recv.base, callee.field, recv.generic_args)
        return None

    @staticmethod
    def _param_for_arg(params: list[Param], arg_index: int, arg_names: list[str]) -> Param | None:
        aname = arg_names[arg_index] if arg_index < len(arg_names) else ""
        if aname:
            for p in params:
                if p.name == aname:
                    return p
            return None
        named_used = {arg_names[i] for i in range(min(arg_index, len(arg_names))) if arg_names[i]}
        pos_count = sum(1 for i in range(arg_index) if i >= len(arg_names) or not arg_names[i])
        seen = 0
        for p in params:
            if p.name in named_used:
                continue
            if seen == pos_count:
                return p
            seen += 1
        return None

    def _sam_method_of(self, expected: TypeExpr | None) -> tuple[str, MethodSig] | None:
        resolved = self._resolve_typedef(expected)
        if resolved is None or resolved.is_array:
            return None
        if resolved.pointer_depth > (1 if resolved.is_nullable else 0):
            return None
        info = self.index.interface_table.get(resolved.base)
        if info is None or info.generic_params:
            return None
        methods: dict[str, MethodSig] = {}
        visited: set[str] = set()
        cur: str | None = resolved.base
        while cur and cur not in visited:
            visited.add(cur)
            cur_info = self.index.interface_table.get(cur)
            if cur_info is None:
                break
            for mname, sig in cur_info.methods.items():
                methods.setdefault(mname, sig)
            cur = cur_info.parent
        if len(methods) != 1:
            return None
        return resolved.base, next(iter(methods.values()))

    # ---- Pass 1: @state AST rewriting ----

    def _is_state_field_access(self, expr, scope_types: dict[str, TypeExpr], owner: ClassDecl | None) -> bool:
        if not isinstance(expr, FieldAccessExpr):
            return False
        recv = self._resolve_typedef(self._infer_expr_type(expr.obj, scope_types, owner))
        if recv is None:
            return False
        visited: set[str] = set()
        cur: str | None = recv.base
        while cur and cur not in visited:
            visited.add(cur)
            if (cur, expr.field) in self._state_fields:
                return True
            info = self.index.class_table.get(cur)
            cur = info.parent if info is not None else None
        return False

    def _state_cell_expr_for_target(
        self, target, state_vars: dict[str, TypeExpr], scope_types: dict[str, TypeExpr], owner: ClassDecl | None
    ):
        """If `target` refers to a @state binding/global/field, return its backing StateCell expression; else None."""
        if isinstance(target, Identifier):
            if target.name in state_vars:
                return Identifier(name=target.name, line=target.line, col=target.col)
            if target.name not in scope_types and target.name in self._state_globals:
                getter_name = self._state_globals[target.name][1]
                return CallExpr(
                    callee=Identifier(name=getter_name, line=target.line, col=target.col),
                    args=[],
                    arg_names=[],
                    line=target.line,
                    col=target.col,
                )
            return None
        if isinstance(target, FieldAccessExpr) and self._is_state_field_access(target, scope_types, owner):
            obj_rewritten = self._rewrite_state_expr(target.obj, state_vars, scope_types, owner, expected=None)
            return FieldAccessExpr(
                obj=obj_rewritten,
                field=target.field,
                arrow=target.arrow,
                optional=target.optional,
                line=target.line,
                col=target.col,
            )
        return None

    @staticmethod
    def _make_cell_call(cell_expr, method: str, args: list, line: int, col: int) -> CallExpr:
        return CallExpr(
            callee=FieldAccessExpr(obj=cell_expr, field=method, arrow=False, line=line, col=col),
            args=args,
            arg_names=["" for _ in args],
            line=line,
            col=col,
        )

    def _rewrite_state_stmts(
        self,
        stmts: list,
        *,
        state_vars: dict[str, TypeExpr],
        scope_types: dict[str, TypeExpr],
        owner: ClassDecl | None,
        expected_return: TypeExpr | None,
    ) -> list:
        local_state = dict(state_vars)
        local_types = dict(scope_types)
        for stmt in stmts:
            if isinstance(stmt, VarDeclStmt):
                if stmt.is_state:
                    inner_type = stmt.type if stmt.type is not None else self._infer_literal_type(stmt.initializer)
                    if inner_type is None:
                        self.session.error(
                            f"@state variable '{stmt.name}' requires an explicit type", stmt.line, stmt.col
                        )
                        stmt.is_state = False
                        continue
                    if stmt.initializer is None:
                        self.session.error(
                            f"@state variable '{stmt.name}' requires an initializer", stmt.line, stmt.col
                        )
                        stmt.is_state = False
                        continue
                    rewritten_init = self._rewrite_state_expr(
                        stmt.initializer, local_state, local_types, owner, expected=inner_type
                    )
                    cell_type = self._state_cell_type(inner_type, stmt.line, stmt.col)
                    stmt.type = cell_type
                    stmt.initializer = NewExpr(
                        type=copy.deepcopy(cell_type),
                        args=[rewritten_init],
                        arg_names=[""],
                        line=stmt.line,
                        col=stmt.col,
                    )
                    stmt.is_state = False
                    local_state[stmt.name] = copy.deepcopy(inner_type)
                    local_types[stmt.name] = copy.deepcopy(cell_type)
                else:
                    if stmt.initializer is not None:
                        stmt.initializer = self._rewrite_state_expr(
                            stmt.initializer, local_state, local_types, owner, expected=stmt.type
                        )
                    local_state.pop(stmt.name, None)
                    inferred = (
                        stmt.type
                        if stmt.type is not None
                        else self._infer_expr_type(stmt.initializer, local_types, owner)
                    )
                    if inferred is not None:
                        local_types[stmt.name] = inferred
            elif isinstance(stmt, ExprStmt):
                stmt.expr = self._rewrite_state_expr(
                    stmt.expr, local_state, local_types, owner, expected=None, statement_pos=True
                )
            elif isinstance(stmt, ReturnStmt):
                if stmt.value is not None:
                    stmt.value = self._rewrite_state_expr(
                        stmt.value, local_state, local_types, owner, expected=expected_return
                    )
            elif isinstance(stmt, Block):
                stmt.statements = self._rewrite_state_stmts(
                    stmt.statements,
                    state_vars=local_state,
                    scope_types=local_types,
                    owner=owner,
                    expected_return=expected_return,
                )
            elif isinstance(stmt, IfStmt):
                stmt.condition = self._rewrite_state_expr(
                    stmt.condition, local_state, local_types, owner, expected=None
                )
                stmt.then_block.statements = self._rewrite_state_stmts(
                    stmt.then_block.statements,
                    state_vars=local_state,
                    scope_types=local_types,
                    owner=owner,
                    expected_return=expected_return,
                )
                eb = stmt.else_block
                while eb is not None:
                    if isinstance(eb, ElseBlock):
                        eb.body.statements = self._rewrite_state_stmts(
                            eb.body.statements,
                            state_vars=local_state,
                            scope_types=local_types,
                            owner=owner,
                            expected_return=expected_return,
                        )
                        break
                    if isinstance(eb, ElseIf):
                        eb.if_stmt.condition = self._rewrite_state_expr(
                            eb.if_stmt.condition, local_state, local_types, owner, expected=None
                        )
                        eb.if_stmt.then_block.statements = self._rewrite_state_stmts(
                            eb.if_stmt.then_block.statements,
                            state_vars=local_state,
                            scope_types=local_types,
                            owner=owner,
                            expected_return=expected_return,
                        )
                        eb = eb.if_stmt.else_block
                    else:
                        break
            elif isinstance(stmt, WhileStmt):
                stmt.condition = self._rewrite_state_expr(
                    stmt.condition, local_state, local_types, owner, expected=None
                )
                stmt.body.statements = self._rewrite_state_stmts(
                    stmt.body.statements,
                    state_vars=local_state,
                    scope_types=local_types,
                    owner=owner,
                    expected_return=expected_return,
                )
            elif isinstance(stmt, DoWhileStmt):
                stmt.body.statements = self._rewrite_state_stmts(
                    stmt.body.statements,
                    state_vars=local_state,
                    scope_types=local_types,
                    owner=owner,
                    expected_return=expected_return,
                )
                stmt.condition = self._rewrite_state_expr(
                    stmt.condition, local_state, local_types, owner, expected=None
                )
            elif isinstance(stmt, CForStmt):
                loop_state = dict(local_state)
                loop_types = dict(local_types)
                if isinstance(stmt.init, ForInitVar):
                    stmt.init.declarations = self._rewrite_state_stmts(
                        stmt.init.declarations,
                        state_vars=loop_state,
                        scope_types=loop_types,
                        owner=owner,
                        expected_return=expected_return,
                    )
                    for vd in stmt.init.declarations:
                        loop_state.pop(vd.name, None)
                        if vd.type is not None:
                            loop_types[vd.name] = vd.type
                elif isinstance(stmt.init, ForInitExpr):
                    stmt.init.expression = self._rewrite_state_expr(
                        stmt.init.expression, loop_state, loop_types, owner, expected=None, statement_pos=True
                    )
                if stmt.condition is not None:
                    stmt.condition = self._rewrite_state_expr(
                        stmt.condition, loop_state, loop_types, owner, expected=None
                    )
                if stmt.update is not None:
                    stmt.update = self._rewrite_state_expr(
                        stmt.update, loop_state, loop_types, owner, expected=None, statement_pos=True
                    )
                stmt.body.statements = self._rewrite_state_stmts(
                    stmt.body.statements,
                    state_vars=loop_state,
                    scope_types=loop_types,
                    owner=owner,
                    expected_return=expected_return,
                )
            elif isinstance(stmt, (ForInStmt, ParallelForStmt)):
                stmt.iterable = self._rewrite_state_expr(stmt.iterable, local_state, local_types, owner, expected=None)
                loop_state = dict(local_state)
                loop_types = dict(local_types)
                loop_state.pop(stmt.var_name, None)
                loop_types.pop(stmt.var_name, None)
                if getattr(stmt, "var_name2", None):
                    loop_state.pop(stmt.var_name2, None)
                    loop_types.pop(stmt.var_name2, None)
                stmt.body.statements = self._rewrite_state_stmts(
                    stmt.body.statements,
                    state_vars=loop_state,
                    scope_types=loop_types,
                    owner=owner,
                    expected_return=expected_return,
                )
            elif isinstance(stmt, TryCatchStmt):
                stmt.try_block.statements = self._rewrite_state_stmts(
                    stmt.try_block.statements,
                    state_vars=local_state,
                    scope_types=local_types,
                    owner=owner,
                    expected_return=expected_return,
                )
                if stmt.catch_block is not None:
                    c_state = dict(local_state)
                    c_types = dict(local_types)
                    if stmt.catch_var:
                        c_state.pop(stmt.catch_var, None)
                        c_types[stmt.catch_var] = stmt.catch_type or TypeExpr(base="string")
                    stmt.catch_block.statements = self._rewrite_state_stmts(
                        stmt.catch_block.statements,
                        state_vars=c_state,
                        scope_types=c_types,
                        owner=owner,
                        expected_return=expected_return,
                    )
                if stmt.finally_block is not None:
                    stmt.finally_block.statements = self._rewrite_state_stmts(
                        stmt.finally_block.statements,
                        state_vars=local_state,
                        scope_types=local_types,
                        owner=owner,
                        expected_return=expected_return,
                    )
            elif isinstance(stmt, SwitchStmt):
                stmt.value = self._rewrite_state_expr(stmt.value, local_state, local_types, owner, expected=None)
                for case in stmt.cases:
                    if case.value is not None:
                        case.value = self._rewrite_state_expr(
                            case.value, local_state, local_types, owner, expected=None
                        )
                    case.body = self._rewrite_state_stmts(
                        case.body,
                        state_vars=local_state,
                        scope_types=local_types,
                        owner=owner,
                        expected_return=expected_return,
                    )
            elif isinstance(stmt, ThrowStmt):
                stmt.expr = self._rewrite_state_expr(stmt.expr, local_state, local_types, owner, expected=None)
            elif isinstance(stmt, (GotoStmt, LabelStmt)):
                pass
        return stmts

    def _rewrite_state_expr(
        self,
        expr,
        state_vars: dict[str, TypeExpr],
        scope_types: dict[str, TypeExpr],
        owner: ClassDecl | None,
        *,
        expected: TypeExpr | None,
        statement_pos: bool = False,
    ):
        if expr is None or isinstance(expr, (str, int, float, bool, TypeExpr)):
            return expr
        if isinstance(expr, AssignExpr):
            cell_expr = self._state_cell_expr_for_target(expr.target, state_vars, scope_types, owner)
            if cell_expr is not None:
                rhs = self._rewrite_state_expr(expr.value, state_vars, scope_types, owner, expected=None)
                if expr.op == "=":
                    return self._make_cell_call(cell_expr, "set", [rhs], expr.line, expr.col)
                bin_op = self._COMPOUND_ASSIGN_OPS.get(expr.op)
                if bin_op is not None:
                    cur_get = self._make_cell_call(copy.deepcopy(cell_expr), "get", [], expr.line, expr.col)
                    computed = BinaryExpr(left=cur_get, op=bin_op, right=rhs, line=expr.line, col=expr.col)
                    return self._make_cell_call(cell_expr, "set", [computed], expr.line, expr.col)
            target_type = self._infer_expr_type(expr.target, scope_types, owner)
            expr.target = self._rewrite_state_expr(expr.target, state_vars, scope_types, owner, expected=None)
            expr.value = self._rewrite_state_expr(expr.value, state_vars, scope_types, owner, expected=target_type)
            return expr
        if isinstance(expr, UnaryExpr) and expr.op in ("++", "--"):
            cell_expr = self._state_cell_expr_for_target(expr.operand, state_vars, scope_types, owner)
            if cell_expr is not None:
                arith_op = "+" if expr.op == "++" else "-"
                inv_op = "-" if expr.op == "++" else "+"
                one = IntLiteral(value=1, raw="1", line=expr.line, col=expr.col)
                cur_get = self._make_cell_call(copy.deepcopy(cell_expr), "get", [], expr.line, expr.col)
                set_call = self._make_cell_call(
                    cell_expr,
                    "set",
                    [BinaryExpr(left=cur_get, op=arith_op, right=one, line=expr.line, col=expr.col)],
                    expr.line,
                    expr.col,
                )
                if expr.prefix or statement_pos:
                    return set_call
                return BinaryExpr(
                    left=set_call,
                    op=inv_op,
                    right=IntLiteral(value=1, raw="1", line=expr.line, col=expr.col),
                    line=expr.line,
                    col=expr.col,
                )
        if isinstance(expr, FieldAccessExpr):
            # Direct StateCell method call on a @state variable/global/field keeps the cell handle!
            if expr.field in self._STATE_CELL_METHODS:
                cell_expr = self._state_cell_expr_for_target(expr.obj, state_vars, scope_types, owner)
                if cell_expr is not None:
                    expr.obj = cell_expr
                    return expr
            # Reading a @state field on an object (e.g. self.volume)
            if self._is_state_field_access(expr, scope_types, owner):
                expr.obj = self._rewrite_state_expr(expr.obj, state_vars, scope_types, owner, expected=None)
                if self._is_state_cell_target(expected):
                    return expr
                return self._make_cell_call(expr, "get", [], expr.line, expr.col)
            expr.obj = self._rewrite_state_expr(expr.obj, state_vars, scope_types, owner, expected=None)
            return expr
        if isinstance(expr, Identifier):
            cell_expr = self._state_cell_expr_for_target(expr, state_vars, scope_types, owner)
            if cell_expr is not None:
                if self._is_state_cell_target(expected):
                    return cell_expr
                return self._make_cell_call(cell_expr, "get", [], expr.line, expr.col)
            return expr
        if isinstance(expr, CallExpr):
            sig = self._resolve_call_signature(expr.callee, scope_types, owner)
            params = sig[0] if sig is not None else []
            expr.callee = self._rewrite_state_expr(expr.callee, state_vars, scope_types, owner, expected=None)
            for idx, arg in enumerate(expr.args):
                param = self._param_for_arg(params, idx, expr.arg_names) if params else None
                expr.args[idx] = self._rewrite_state_expr(
                    arg, state_vars, scope_types, owner, expected=param.type if param is not None else None
                )
            return expr
        if isinstance(expr, NewExpr):
            info = self.index.class_table.get(expr.type.base)
            ctor_params = list(info.constructor.params) if info is not None and info.constructor is not None else []
            if info is not None and info.generic_params and expr.type.generic_args:
                subs = {
                    gp: expr.type.generic_args[i]
                    for i, gp in enumerate(info.generic_params)
                    if i < len(expr.type.generic_args)
                }
                ctor_params = [
                    Param(type=self._subst_type(p.type, subs) if p.type is not None else None, name=p.name)
                    for p in ctor_params
                ]
            for idx, arg in enumerate(expr.args):
                param = self._param_for_arg(ctor_params, idx, expr.arg_names) if ctor_params else None
                expr.args[idx] = self._rewrite_state_expr(
                    arg, state_vars, scope_types, owner, expected=param.type if param is not None else None
                )
            return expr
        if isinstance(expr, LambdaExpr):
            lam_state = {k: v for k, v in state_vars.items() if all(p.name != k for p in expr.params)}
            lam_types = {k: v for k, v in scope_types.items() if all(p.name != k for p in expr.params)}
            for p in expr.params:
                if p.name and p.type is not None and p.type.base != "__infer":
                    lam_types[p.name] = p.type
            if isinstance(expr.body, LambdaExprBody):
                expr.body.expression = self._rewrite_state_expr(
                    expr.body.expression, lam_state, lam_types, owner, expected=expr.return_type
                )
            elif isinstance(expr.body, LambdaBlock):
                expr.body.body.statements = self._rewrite_state_stmts(
                    expr.body.body.statements,
                    state_vars=lam_state,
                    scope_types=lam_types,
                    owner=owner,
                    expected_return=expr.return_type,
                )
            return expr
        if isinstance(expr, FStringLiteral):
            for part in expr.parts:
                if isinstance(part, FStringExpr):
                    part.expression = self._rewrite_state_expr(
                        part.expression, state_vars, scope_types, owner, expected=None
                    )
            return expr
        if isinstance(expr, ListLiteral):
            elem_expected = None
            if expected is not None and expected.base in {"Vector", "List", "Array"} and expected.generic_args:
                elem_expected = expected.generic_args[0]
            expr.elements = [
                self._rewrite_state_expr(el, state_vars, scope_types, owner, expected=elem_expected)
                for el in expr.elements
            ]
            return expr
        if is_dataclass(expr):
            for f in fields(expr):
                if f.name in {"line", "col", "source_file", "name_line", "name_col", "type", "target_type"}:
                    continue
                val = getattr(expr, f.name)
                if isinstance(val, list):
                    setattr(
                        expr,
                        f.name,
                        [self._rewrite_state_expr(item, state_vars, scope_types, owner, expected=None) for item in val],
                    )
                elif is_dataclass(val):
                    setattr(
                        expr,
                        f.name,
                        self._rewrite_state_expr(val, state_vars, scope_types, owner, expected=None),
                    )
        return expr

    # ---- Pass 2: Untyped arrow lambdas + SAM interface conversion ----

    def _lower_lambda_stmts(
        self,
        stmts: list,
        *,
        scope_types: dict[str, TypeExpr],
        local_names: set[str],
        owner: ClassDecl | None,
        is_instance: bool,
        expected_return: TypeExpr | None,
        enclosing_gparams: list[str],
        source_file,
    ) -> list:
        cur_types = dict(scope_types)
        cur_locals = set(local_names)
        for stmt in stmts:
            if isinstance(stmt, VarDeclStmt):
                if stmt.initializer is not None:
                    stmt.initializer = self._lower_lambda_expr(
                        stmt.initializer,
                        expected=stmt.type,
                        scope_types=cur_types,
                        local_names=cur_locals,
                        owner=owner,
                        is_instance=is_instance,
                        enclosing_gparams=enclosing_gparams,
                        source_file=source_file,
                    )
                cur_locals.add(stmt.name)
                inferred = (
                    stmt.type if stmt.type is not None else self._infer_expr_type(stmt.initializer, cur_types, owner)
                )
                if inferred is not None:
                    cur_types[stmt.name] = inferred
            elif isinstance(stmt, ExprStmt):
                stmt.expr = self._lower_lambda_expr(
                    stmt.expr,
                    expected=None,
                    scope_types=cur_types,
                    local_names=cur_locals,
                    owner=owner,
                    is_instance=is_instance,
                    enclosing_gparams=enclosing_gparams,
                    source_file=source_file,
                )
            elif isinstance(stmt, ReturnStmt):
                if stmt.value is not None:
                    stmt.value = self._lower_lambda_expr(
                        stmt.value,
                        expected=expected_return,
                        scope_types=cur_types,
                        local_names=cur_locals,
                        owner=owner,
                        is_instance=is_instance,
                        enclosing_gparams=enclosing_gparams,
                        source_file=source_file,
                    )
            elif isinstance(stmt, Block):
                stmt.statements = self._lower_lambda_stmts(
                    stmt.statements,
                    scope_types=cur_types,
                    local_names=cur_locals,
                    owner=owner,
                    is_instance=is_instance,
                    expected_return=expected_return,
                    enclosing_gparams=enclosing_gparams,
                    source_file=source_file,
                )
            elif isinstance(stmt, IfStmt):
                stmt.condition = self._lower_lambda_expr(
                    stmt.condition,
                    expected=None,
                    scope_types=cur_types,
                    local_names=cur_locals,
                    owner=owner,
                    is_instance=is_instance,
                    enclosing_gparams=enclosing_gparams,
                    source_file=source_file,
                )
                stmt.then_block.statements = self._lower_lambda_stmts(
                    stmt.then_block.statements,
                    scope_types=cur_types,
                    local_names=cur_locals,
                    owner=owner,
                    is_instance=is_instance,
                    expected_return=expected_return,
                    enclosing_gparams=enclosing_gparams,
                    source_file=source_file,
                )
                eb = stmt.else_block
                while eb is not None:
                    if isinstance(eb, ElseBlock):
                        eb.body.statements = self._lower_lambda_stmts(
                            eb.body.statements,
                            scope_types=cur_types,
                            local_names=cur_locals,
                            owner=owner,
                            is_instance=is_instance,
                            expected_return=expected_return,
                            enclosing_gparams=enclosing_gparams,
                            source_file=source_file,
                        )
                        break
                    if isinstance(eb, ElseIf):
                        eb.if_stmt.condition = self._lower_lambda_expr(
                            eb.if_stmt.condition,
                            expected=None,
                            scope_types=cur_types,
                            local_names=cur_locals,
                            owner=owner,
                            is_instance=is_instance,
                            enclosing_gparams=enclosing_gparams,
                            source_file=source_file,
                        )
                        eb.if_stmt.then_block.statements = self._lower_lambda_stmts(
                            eb.if_stmt.then_block.statements,
                            scope_types=cur_types,
                            local_names=cur_locals,
                            owner=owner,
                            is_instance=is_instance,
                            expected_return=expected_return,
                            enclosing_gparams=enclosing_gparams,
                            source_file=source_file,
                        )
                        eb = eb.if_stmt.else_block
                    else:
                        break
            elif isinstance(stmt, (WhileStmt, DoWhileStmt)):
                stmt.condition = self._lower_lambda_expr(
                    stmt.condition,
                    expected=None,
                    scope_types=cur_types,
                    local_names=cur_locals,
                    owner=owner,
                    is_instance=is_instance,
                    enclosing_gparams=enclosing_gparams,
                    source_file=source_file,
                )
                stmt.body.statements = self._lower_lambda_stmts(
                    stmt.body.statements,
                    scope_types=cur_types,
                    local_names=cur_locals,
                    owner=owner,
                    is_instance=is_instance,
                    expected_return=expected_return,
                    enclosing_gparams=enclosing_gparams,
                    source_file=source_file,
                )
            elif isinstance(stmt, CForStmt):
                l_types = dict(cur_types)
                l_locals = set(cur_locals)
                if isinstance(stmt.init, ForInitVar):
                    stmt.init.declarations = self._lower_lambda_stmts(
                        stmt.init.declarations,
                        scope_types=l_types,
                        local_names=l_locals,
                        owner=owner,
                        is_instance=is_instance,
                        expected_return=expected_return,
                        enclosing_gparams=enclosing_gparams,
                        source_file=source_file,
                    )
                    for vd in stmt.init.declarations:
                        l_locals.add(vd.name)
                        if vd.type is not None:
                            l_types[vd.name] = vd.type
                elif isinstance(stmt.init, ForInitExpr):
                    stmt.init.expression = self._lower_lambda_expr(
                        stmt.init.expression,
                        expected=None,
                        scope_types=l_types,
                        local_names=l_locals,
                        owner=owner,
                        is_instance=is_instance,
                        enclosing_gparams=enclosing_gparams,
                        source_file=source_file,
                    )
                if stmt.condition is not None:
                    stmt.condition = self._lower_lambda_expr(
                        stmt.condition,
                        expected=None,
                        scope_types=l_types,
                        local_names=l_locals,
                        owner=owner,
                        is_instance=is_instance,
                        enclosing_gparams=enclosing_gparams,
                        source_file=source_file,
                    )
                if stmt.update is not None:
                    stmt.update = self._lower_lambda_expr(
                        stmt.update,
                        expected=None,
                        scope_types=l_types,
                        local_names=l_locals,
                        owner=owner,
                        is_instance=is_instance,
                        enclosing_gparams=enclosing_gparams,
                        source_file=source_file,
                    )
                stmt.body.statements = self._lower_lambda_stmts(
                    stmt.body.statements,
                    scope_types=l_types,
                    local_names=l_locals,
                    owner=owner,
                    is_instance=is_instance,
                    expected_return=expected_return,
                    enclosing_gparams=enclosing_gparams,
                    source_file=source_file,
                )
            elif isinstance(stmt, (ForInStmt, ParallelForStmt)):
                stmt.iterable = self._lower_lambda_expr(
                    stmt.iterable,
                    expected=None,
                    scope_types=cur_types,
                    local_names=cur_locals,
                    owner=owner,
                    is_instance=is_instance,
                    enclosing_gparams=enclosing_gparams,
                    source_file=source_file,
                )
                l_types = dict(cur_types)
                l_locals = set(cur_locals) | {stmt.var_name}
                if getattr(stmt, "var_name2", None):
                    l_locals.add(stmt.var_name2)
                iter_t = self._resolve_typedef(self._infer_expr_type(stmt.iterable, cur_types, owner))
                if iter_t is not None and iter_t.generic_args and iter_t.base in {"Vector", "List", "Array", "Set"}:
                    l_types[stmt.var_name] = iter_t.generic_args[0]
                stmt.body.statements = self._lower_lambda_stmts(
                    stmt.body.statements,
                    scope_types=l_types,
                    local_names=l_locals,
                    owner=owner,
                    is_instance=is_instance,
                    expected_return=expected_return,
                    enclosing_gparams=enclosing_gparams,
                    source_file=source_file,
                )
            elif isinstance(stmt, TryCatchStmt):
                stmt.try_block.statements = self._lower_lambda_stmts(
                    stmt.try_block.statements,
                    scope_types=cur_types,
                    local_names=cur_locals,
                    owner=owner,
                    is_instance=is_instance,
                    expected_return=expected_return,
                    enclosing_gparams=enclosing_gparams,
                    source_file=source_file,
                )
                if stmt.catch_block is not None:
                    c_types = dict(cur_types)
                    c_locals = set(cur_locals)
                    if stmt.catch_var:
                        c_locals.add(stmt.catch_var)
                        c_types[stmt.catch_var] = stmt.catch_type or TypeExpr(base="string")
                    stmt.catch_block.statements = self._lower_lambda_stmts(
                        stmt.catch_block.statements,
                        scope_types=c_types,
                        local_names=c_locals,
                        owner=owner,
                        is_instance=is_instance,
                        expected_return=expected_return,
                        enclosing_gparams=enclosing_gparams,
                        source_file=source_file,
                    )
                if stmt.finally_block is not None:
                    stmt.finally_block.statements = self._lower_lambda_stmts(
                        stmt.finally_block.statements,
                        scope_types=cur_types,
                        local_names=cur_locals,
                        owner=owner,
                        is_instance=is_instance,
                        expected_return=expected_return,
                        enclosing_gparams=enclosing_gparams,
                        source_file=source_file,
                    )
            elif isinstance(stmt, SwitchStmt):
                stmt.value = self._lower_lambda_expr(
                    stmt.value,
                    expected=None,
                    scope_types=cur_types,
                    local_names=cur_locals,
                    owner=owner,
                    is_instance=is_instance,
                    enclosing_gparams=enclosing_gparams,
                    source_file=source_file,
                )
                for case in stmt.cases:
                    case.body = self._lower_lambda_stmts(
                        case.body,
                        scope_types=cur_types,
                        local_names=cur_locals,
                        owner=owner,
                        is_instance=is_instance,
                        expected_return=expected_return,
                        enclosing_gparams=enclosing_gparams,
                        source_file=source_file,
                    )
            elif isinstance(stmt, ThrowStmt):
                stmt.expr = self._lower_lambda_expr(
                    stmt.expr,
                    expected=None,
                    scope_types=cur_types,
                    local_names=cur_locals,
                    owner=owner,
                    is_instance=is_instance,
                    enclosing_gparams=enclosing_gparams,
                    source_file=source_file,
                )
            elif isinstance(stmt, (GotoStmt, LabelStmt)):
                pass
        return stmts

    def _lower_lambda_expr(
        self,
        expr,
        *,
        expected: TypeExpr | None,
        scope_types: dict[str, TypeExpr],
        local_names: set[str],
        owner: ClassDecl | None,
        is_instance: bool,
        enclosing_gparams: list[str],
        source_file,
    ):
        if expr is None or isinstance(expr, (str, int, float, bool, TypeExpr)):
            return expr
        if isinstance(expr, LambdaExpr):
            return self._convert_lambda(
                expr,
                expected=expected,
                scope_types=scope_types,
                local_names=local_names,
                owner=owner,
                is_instance=is_instance,
                enclosing_gparams=enclosing_gparams,
                source_file=source_file,
            )
        if isinstance(expr, CallExpr):
            sig = self._resolve_call_signature(expr.callee, scope_types, owner)
            params = sig[0] if sig is not None else []
            expr.callee = self._lower_lambda_expr(
                expr.callee,
                expected=None,
                scope_types=scope_types,
                local_names=local_names,
                owner=owner,
                is_instance=is_instance,
                enclosing_gparams=enclosing_gparams,
                source_file=source_file,
            )
            for idx, arg in enumerate(expr.args):
                param = self._param_for_arg(params, idx, expr.arg_names) if params else None
                expr.args[idx] = self._lower_lambda_expr(
                    arg,
                    expected=param.type if param is not None else None,
                    scope_types=scope_types,
                    local_names=local_names,
                    owner=owner,
                    is_instance=is_instance,
                    enclosing_gparams=enclosing_gparams,
                    source_file=source_file,
                )
            return expr
        if isinstance(expr, NewExpr):
            info = self.index.class_table.get(expr.type.base)
            ctor_params = list(info.constructor.params) if info is not None and info.constructor is not None else []
            if info is not None and info.generic_params and expr.type.generic_args:
                subs = {
                    gp: expr.type.generic_args[i]
                    for i, gp in enumerate(info.generic_params)
                    if i < len(expr.type.generic_args)
                }
                ctor_params = [
                    Param(type=self._subst_type(p.type, subs) if p.type is not None else None, name=p.name)
                    for p in ctor_params
                ]
            for idx, arg in enumerate(expr.args):
                param = self._param_for_arg(ctor_params, idx, expr.arg_names) if ctor_params else None
                expr.args[idx] = self._lower_lambda_expr(
                    arg,
                    expected=param.type if param is not None else None,
                    scope_types=scope_types,
                    local_names=local_names,
                    owner=owner,
                    is_instance=is_instance,
                    enclosing_gparams=enclosing_gparams,
                    source_file=source_file,
                )
            return expr
        if isinstance(expr, AssignExpr):
            target_t = self._infer_expr_type(expr.target, scope_types, owner)
            expr.target = self._lower_lambda_expr(
                expr.target,
                expected=None,
                scope_types=scope_types,
                local_names=local_names,
                owner=owner,
                is_instance=is_instance,
                enclosing_gparams=enclosing_gparams,
                source_file=source_file,
            )
            expr.value = self._lower_lambda_expr(
                expr.value,
                expected=target_t,
                scope_types=scope_types,
                local_names=local_names,
                owner=owner,
                is_instance=is_instance,
                enclosing_gparams=enclosing_gparams,
                source_file=source_file,
            )
            return expr
        if isinstance(expr, ListLiteral):
            elem_expected = None
            resolved = self._resolve_typedef(expected)
            if resolved is not None and resolved.base in {"Vector", "List", "Array"} and resolved.generic_args:
                elem_expected = resolved.generic_args[0]
            expr.elements = [
                self._lower_lambda_expr(
                    el,
                    expected=elem_expected,
                    scope_types=scope_types,
                    local_names=local_names,
                    owner=owner,
                    is_instance=is_instance,
                    enclosing_gparams=enclosing_gparams,
                    source_file=source_file,
                )
                for el in expr.elements
            ]
            return expr
        if isinstance(expr, FStringLiteral):
            for part in expr.parts:
                if isinstance(part, FStringExpr):
                    part.expression = self._lower_lambda_expr(
                        part.expression,
                        expected=None,
                        scope_types=scope_types,
                        local_names=local_names,
                        owner=owner,
                        is_instance=is_instance,
                        enclosing_gparams=enclosing_gparams,
                        source_file=source_file,
                    )
            return expr
        if is_dataclass(expr):
            for f in fields(expr):
                if f.name in {"line", "col", "source_file", "name_line", "name_col", "type", "target_type"}:
                    continue
                val = getattr(expr, f.name)
                if isinstance(val, list):
                    setattr(
                        expr,
                        f.name,
                        [
                            self._lower_lambda_expr(
                                item,
                                expected=None,
                                scope_types=scope_types,
                                local_names=local_names,
                                owner=owner,
                                is_instance=is_instance,
                                enclosing_gparams=enclosing_gparams,
                                source_file=source_file,
                            )
                            for item in val
                        ],
                    )
                elif is_dataclass(val):
                    setattr(
                        expr,
                        f.name,
                        self._lower_lambda_expr(
                            val,
                            expected=None,
                            scope_types=scope_types,
                            local_names=local_names,
                            owner=owner,
                            is_instance=is_instance,
                            enclosing_gparams=enclosing_gparams,
                            source_file=source_file,
                        ),
                    )
        return expr

    def _convert_lambda(
        self,
        lam: LambdaExpr,
        *,
        expected: TypeExpr | None,
        scope_types: dict[str, TypeExpr],
        local_names: set[str],
        owner: ClassDecl | None,
        is_instance: bool,
        enclosing_gparams: list[str],
        source_file,
    ):
        resolved_expected = self._resolve_typedef(expected)
        sam = self._sam_method_of(resolved_expected)
        # 1. Target is a function pointer (__fn_ptr / __realtime_fn_ptr): fill untyped params and keep LambdaExpr.
        if (
            resolved_expected is not None
            and resolved_expected.base in self._FN_PTR_BASES
            and resolved_expected.generic_args
        ):
            expected_params = resolved_expected.generic_args[1:]
            if len(lam.params) == len(expected_params):
                for i, p in enumerate(lam.params):
                    if p.type is not None and p.type.base == "__infer":
                        p.type = copy.deepcopy(expected_params[i])
            self._lower_nested_lambda_body(
                lam, scope_types, local_names, owner, is_instance, enclosing_gparams, source_file
            )
            self._check_unresolved_lambda_params(lam)
            return lam

        # 2. Target is a concrete SAM interface: infer untyped params and synthesize adapter class!
        if sam is not None:
            iface_name, sig = sam
            if len(lam.params) != len(sig.params):
                self.session.error(
                    f"Lambda has {len(lam.params)} parameter(s), but '{iface_name}.{sig.name}' expects {len(sig.params)}",
                    lam.line,
                    lam.col,
                )
                return lam
            for i, p in enumerate(lam.params):
                if p.type is not None and p.type.base == "__infer":
                    p.type = copy.deepcopy(sig.params[i].type)
            # Lower any nested lambdas inside this SAM lambda's body first!
            inner_types = dict(scope_types)
            inner_locals = set(local_names)
            for p in lam.params:
                if p.name:
                    inner_locals.add(p.name)
                    if p.type is not None:
                        inner_types[p.name] = p.type
            if isinstance(lam.body, LambdaExprBody):
                lam.body.expression = self._lower_lambda_expr(
                    lam.body.expression,
                    expected=sig.return_type,
                    scope_types=inner_types,
                    local_names=inner_locals,
                    owner=owner,
                    is_instance=is_instance,
                    enclosing_gparams=enclosing_gparams,
                    source_file=source_file,
                )
            elif isinstance(lam.body, LambdaBlock):
                lam.body.body.statements = self._lower_lambda_stmts(
                    lam.body.body.statements,
                    scope_types=inner_types,
                    local_names=inner_locals,
                    owner=owner,
                    is_instance=is_instance,
                    expected_return=sig.return_type,
                    enclosing_gparams=enclosing_gparams,
                    source_file=source_file,
                )
            return self._synthesize_sam_class(
                lam,
                iface_name=iface_name,
                sig=sig,
                scope_types=scope_types,
                local_names=local_names,
                owner=owner,
                is_instance=is_instance,
                enclosing_gparams=enclosing_gparams,
                source_file=source_file,
            )

        # 3. Non-SAM lambda: still walk its body for nested SAM/untyped lambdas, and reject unresolved untyped params.
        self._lower_nested_lambda_body(
            lam, scope_types, local_names, owner, is_instance, enclosing_gparams, source_file
        )
        self._check_unresolved_lambda_params(lam)
        return lam

    def _lower_nested_lambda_body(
        self,
        lam: LambdaExpr,
        scope_types: dict[str, TypeExpr],
        local_names: set[str],
        owner: ClassDecl | None,
        is_instance: bool,
        enclosing_gparams: list[str],
        source_file,
    ) -> None:
        inner_types = dict(scope_types)
        inner_locals = set(local_names)
        for p in lam.params:
            if p.name:
                inner_locals.add(p.name)
                if p.type is not None and p.type.base != "__infer":
                    inner_types[p.name] = p.type
        if isinstance(lam.body, LambdaExprBody):
            lam.body.expression = self._lower_lambda_expr(
                lam.body.expression,
                expected=lam.return_type,
                scope_types=inner_types,
                local_names=inner_locals,
                owner=owner,
                is_instance=is_instance,
                enclosing_gparams=enclosing_gparams,
                source_file=source_file,
            )
        elif isinstance(lam.body, LambdaBlock):
            lam.body.body.statements = self._lower_lambda_stmts(
                lam.body.body.statements,
                scope_types=inner_types,
                local_names=inner_locals,
                owner=owner,
                is_instance=is_instance,
                expected_return=lam.return_type,
                enclosing_gparams=enclosing_gparams,
                source_file=source_file,
            )

    def _check_unresolved_lambda_params(self, lam: LambdaExpr) -> None:
        for p in lam.params:
            if p.type is not None and p.type.base == "__infer":
                self.session.error(
                    f"Cannot infer type for lambda parameter '{p.name}'; specify an explicit type or pass the lambda where a function or interface type is expected",
                    p.line,
                    p.col,
                )

    def _collect_free_captures(
        self,
        lam: LambdaExpr,
        local_names: set[str],
        is_instance: bool,
    ) -> list[str]:
        bound = {p.name for p in lam.params if p.name}
        captures: list[str] = []
        seen: set[str] = set()

        def visit(node, current_bound: set[str]) -> None:
            if node is None or isinstance(node, (str, int, float, bool, TypeExpr)):
                return
            if isinstance(node, list):
                for item in node:
                    visit(item, current_bound)
                return
            if isinstance(node, SelfExpr):
                if is_instance and "self" not in seen:
                    seen.add("self")
                    captures.append("self")
                return
            if isinstance(node, Identifier):
                if node.name not in current_bound and node.name in local_names and node.name not in seen:
                    seen.add(node.name)
                    captures.append(node.name)
                return
            if isinstance(node, VarDeclStmt):
                visit(node.initializer, current_bound)
                current_bound.add(node.name)
                return
            if isinstance(node, Block):
                inner = set(current_bound)
                for s in node.statements:
                    visit(s, inner)
                return
            if isinstance(node, (ForInStmt, ParallelForStmt)):
                visit(node.iterable, current_bound)
                inner = set(current_bound) | {node.var_name}
                if getattr(node, "var_name2", None):
                    inner.add(node.var_name2)
                visit(node.body, inner)
                return
            if isinstance(node, CForStmt):
                inner = set(current_bound)
                if isinstance(node.init, ForInitVar):
                    for vd in node.init.declarations:
                        visit(vd.initializer, inner)
                        inner.add(vd.name)
                elif isinstance(node.init, ForInitExpr):
                    visit(node.init.expression, inner)
                visit(node.condition, inner)
                visit(node.update, inner)
                visit(node.body, inner)
                return
            if isinstance(node, TryCatchStmt):
                visit(node.try_block, current_bound)
                if node.catch_block is not None:
                    inner = set(current_bound)
                    if node.catch_var:
                        inner.add(node.catch_var)
                    visit(node.catch_block, inner)
                visit(node.finally_block, current_bound)
                return
            if isinstance(node, LambdaExpr):
                inner = set(current_bound) | {p.name for p in node.params if p.name}
                visit(node.body, inner)
                return
            if is_dataclass(node):
                for f in fields(node):
                    if f.name not in {"line", "col", "source_file", "name_line", "name_col", "type", "target_type"}:
                        visit(getattr(node, f.name), current_bound)

        visit(lam.body, set(bound))
        return captures

    def _rewrite_captured_refs(self, node, capture_map: dict[str, str], bound: set[str]):
        if node is None or isinstance(node, (str, int, float, bool, TypeExpr)):
            return node
        if isinstance(node, list):
            return [self._rewrite_captured_refs(item, capture_map, bound) for item in node]
        if isinstance(node, SelfExpr) and "self" in capture_map:
            return FieldAccessExpr(
                obj=SelfExpr(line=node.line, col=node.col),
                field=capture_map["self"],
                arrow=False,
                line=node.line,
                col=node.col,
            )
        if isinstance(node, Identifier) and node.name not in bound and node.name in capture_map:
            return FieldAccessExpr(
                obj=SelfExpr(line=node.line, col=node.col),
                field=capture_map[node.name],
                arrow=False,
                line=node.line,
                col=node.col,
            )
        if isinstance(node, VarDeclStmt):
            node.initializer = self._rewrite_captured_refs(node.initializer, capture_map, bound)
            bound.add(node.name)
            return node
        if isinstance(node, Block):
            inner = set(bound)
            node.statements = [self._rewrite_captured_refs(s, capture_map, inner) for s in node.statements]
            return node
        if isinstance(node, (ForInStmt, ParallelForStmt)):
            node.iterable = self._rewrite_captured_refs(node.iterable, capture_map, bound)
            inner = set(bound) | {node.var_name}
            if getattr(node, "var_name2", None):
                inner.add(node.var_name2)
            node.body = self._rewrite_captured_refs(node.body, capture_map, inner)
            return node
        if isinstance(node, CForStmt):
            inner = set(bound)
            if isinstance(node.init, ForInitVar):
                for vd in node.init.declarations:
                    vd.initializer = self._rewrite_captured_refs(vd.initializer, capture_map, inner)
                    inner.add(vd.name)
            elif isinstance(node.init, ForInitExpr):
                node.init.expression = self._rewrite_captured_refs(node.init.expression, capture_map, inner)
            node.condition = self._rewrite_captured_refs(node.condition, capture_map, inner)
            node.update = self._rewrite_captured_refs(node.update, capture_map, inner)
            node.body = self._rewrite_captured_refs(node.body, capture_map, inner)
            return node
        if isinstance(node, TryCatchStmt):
            node.try_block = self._rewrite_captured_refs(node.try_block, capture_map, bound)
            if node.catch_block is not None:
                inner = set(bound)
                if node.catch_var:
                    inner.add(node.catch_var)
                node.catch_block = self._rewrite_captured_refs(node.catch_block, capture_map, inner)
            node.finally_block = self._rewrite_captured_refs(node.finally_block, capture_map, bound)
            return node
        if isinstance(node, LambdaExpr):
            inner = set(bound) | {p.name for p in node.params if p.name}
            node.body = self._rewrite_captured_refs(node.body, capture_map, inner)
            return node
        if is_dataclass(node):
            for f in fields(node):
                if f.name in {"line", "col", "source_file", "name_line", "name_col", "type", "target_type"}:
                    continue
                val = getattr(node, f.name)
                rewritten = self._rewrite_captured_refs(val, capture_map, bound)
                if rewritten is not val:
                    setattr(node, f.name, rewritten)
        return node

    def _synthesize_sam_class(
        self,
        lam: LambdaExpr,
        *,
        iface_name: str,
        sig: MethodSig,
        scope_types: dict[str, TypeExpr],
        local_names: set[str],
        owner: ClassDecl | None,
        is_instance: bool,
        enclosing_gparams: list[str],
        source_file,
    ) -> NewExpr:
        sam_id = self._sam_counter
        self._sam_counter += 1
        sam_name = f"BtrcSam_{sam_id}"
        ln, cl = lam.line, lam.col

        captured_names = self._collect_free_captures(lam, local_names, is_instance)
        capture_map: dict[str, str] = {}
        fields_decls: list[FieldDecl] = []
        ctor_params: list[Param] = []
        ctor_stmts: list = []
        new_args: list = []

        for cap in captured_names:
            cap_type = scope_types.get(cap)
            if cap_type is None:
                self.session.error(
                    f"Cannot determine type of captured variable '{cap}' in callback for '{iface_name}'",
                    ln,
                    cl,
                )
                cap_type = TypeExpr(base="int", line=ln, col=cl)
            field_name = f"cap_{cap}"
            capture_map[cap] = field_name
            fields_decls.append(
                FieldDecl(
                    access="private",
                    type=copy.deepcopy(cap_type),
                    name=field_name,
                    initializer=None,
                    line=ln,
                    col=cl,
                    name_line=ln,
                    name_col=cl,
                )
            )
            ctor_params.append(
                Param(
                    type=copy.deepcopy(cap_type),
                    name=field_name,
                    default=None,
                    keep=False,
                    line=ln,
                    col=cl,
                    name_line=ln,
                    name_col=cl,
                )
            )
            ctor_stmts.append(
                ExprStmt(
                    expr=AssignExpr(
                        target=FieldAccessExpr(
                            obj=SelfExpr(line=ln, col=cl), field=field_name, arrow=False, line=ln, col=cl
                        ),
                        op="=",
                        value=Identifier(name=field_name, line=ln, col=cl),
                        line=ln,
                        col=cl,
                    ),
                    line=ln,
                    col=cl,
                )
            )
            if cap == "self":
                new_args.append(SelfExpr(line=ln, col=cl))
            else:
                new_args.append(Identifier(name=cap, line=ln, col=cl))

        ctor = MethodDecl(
            access="public",
            return_type=TypeExpr(base=sam_name, line=ln, col=cl),
            name=sam_name,
            is_constructor=True,
            params=ctor_params,
            body=Block(statements=ctor_stmts, line=ln, col=cl),
            line=ln,
            col=cl,
            name_line=ln,
            name_col=cl,
        )

        is_void_ret = (
            sig.return_type.base == "void" and sig.return_type.pointer_depth == 0 and not sig.return_type.generic_args
        )
        if isinstance(lam.body, LambdaExprBody):
            if is_void_ret:
                method_stmts = [ExprStmt(expr=lam.body.expression, line=ln, col=cl)]
            else:
                method_stmts = [ReturnStmt(value=lam.body.expression, line=ln, col=cl)]
        else:
            assert isinstance(lam.body, LambdaBlock)
            method_stmts = list(lam.body.body.statements)

        param_bound = {p.name for p in lam.params if p.name}
        if capture_map:
            method_stmts = self._rewrite_captured_refs(method_stmts, capture_map, set(param_bound))

        sam_method = MethodDecl(
            access="public",
            return_type=copy.deepcopy(sig.return_type),
            name=sig.name,
            params=list(lam.params),
            body=Block(statements=method_stmts, line=ln, col=cl),
            is_ui=sig.is_ui,
            keep_return=sig.keep_return,
            line=ln,
            col=cl,
            name_line=ln,
            name_col=cl,
        )

        used_gparams = [gp for gp in enclosing_gparams if self._fields_mention_gparam(fields_decls, gp)]
        sam_class = ClassDecl(
            name=sam_name,
            generic_params=used_gparams,
            members=[*fields_decls, ctor, sam_method],
            interfaces=[iface_name],
            line=ln,
            col=cl,
            name_line=ln,
            name_col=cl,
        )
        sam_class.source_file = source_file
        self._synthetic_decls.append(sam_class)
        if owner is not None:
            self.index.synthetic_class_owners[sam_name] = owner.name

        sam_type = TypeExpr(
            base=sam_name,
            generic_args=[TypeExpr(base=gp, line=ln, col=cl) for gp in used_gparams],
            line=ln,
            col=cl,
        )
        return NewExpr(
            type=sam_type,
            args=new_args,
            arg_names=["" for _ in new_args],
            line=ln,
            col=cl,
        )

    @staticmethod
    def _fields_mention_gparam(field_decls: list[FieldDecl], gp: str) -> bool:
        def mentions(t: TypeExpr | None) -> bool:
            if t is None:
                return False
            if t.base == gp:
                return True
            return any(mentions(a) for a in t.generic_args)

        return any(mentions(f.type) for f in field_decls)


__all__ = [
    "AspectWeaver",
    "DeclarationRegistry",
    "EnumRegistrar",
    "HierarchyValidator",
    "InheritanceResolver",
    "SignatureTypePolicy",
    "SourceMacroDeclarations",
    "StateAndLambdaLowerer",
    "TopLevelRegistrar",
]
