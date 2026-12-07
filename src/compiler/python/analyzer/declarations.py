"""Declaration registration, policy, hierarchy, and body ownership."""

from __future__ import annotations

import sys
from dataclasses import fields, replace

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
    BinaryExpr,
    Block,
    CallExpr,
    CForStmt,
    ClassDecl,
    DoWhileStmt,
    ElseBlock,
    ElseIf,
    EnumDecl,
    ExprStmt,
    FieldDecl,
    ForInitExpr,
    ForInitVar,
    ForInStmt,
    FunctionDecl,
    Identifier,
    IfStmt,
    IndexExpr,
    InterfaceDecl,
    LambdaBlock,
    LambdaExpr,
    LambdaExprBody,
    MethodDecl,
    ParallelForStmt,
    PreprocessorDirective,
    Program,
    PropertyDecl,
    RichEnumDecl,
    StructDecl,
    SwitchStmt,
    TryCatchStmt,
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
        inheritance.resolve(pre_resolved_classes)
        self._disambiguate_function_pointer_statements(program)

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
        if isinstance(declaration.source_file, NativeHeaderSource) and declaration.source_file.resource is not None:
            resource = declaration.source_file.resource
            self.index.native_lifetime_operations.update((resource.retain, resource.release))


__all__ = [
    "DeclarationRegistry",
    "EnumRegistrar",
    "HierarchyValidator",
    "InheritanceResolver",
    "SignatureTypePolicy",
    "SourceMacroDeclarations",
    "TopLevelRegistrar",
]
