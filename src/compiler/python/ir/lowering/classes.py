"""Cohesive classes IR lowering owner."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import fields, is_dataclass, replace
from typing import TYPE_CHECKING

from src.compiler.python.analyzer.generated_symbols import GeneratedSymbolRegistry
from src.compiler.python.analyzer.program import AnalyzedProgram, ClassInfo
from src.compiler.python.analyzer.storage import StorageModel
from src.compiler.python.analyzer.types import TypeIdentity, TypeSystem
from src.compiler.python.ir.nodes import (
    CType,
    IRAddressOf,
    IRAssign,
    IRBinOp,
    IRBlock,
    IRCall,
    IRCast,
    IRExpr,
    IRExprStmt,
    IRFieldAccess,
    IRFor,
    IRFunctionDecl,
    IRFunctionDef,
    IRFunctionPointerTypedef,
    IRFunctionRef,
    IRGlobalDecl,
    IRIf,
    IRIndex,
    IRInitializerList,
    IRLiteral,
    IRParam,
    IRReturn,
    IRSizeof,
    IRStmt,
    IRStructDef,
    IRStructField,
    IRUnaryOp,
    IRVar,
    IRVarDecl,
)
from src.compiler.python.syntax.ast.generated import (
    AnonymousMember,
    Block,
    BraceInitializer,
    CallExpr,
    ClassDecl,
    ExprStmt,
    FieldDecl,
    Identifier,
    ListLiteral,
    MapLiteral,
    MethodDecl,
    NullLiteral,
    PropertyDecl,
    SelfExpr,
    StructDecl,
    SuperExpr,
    TypeExpr,
)

from .calls import CallableProvenance, CallableSignatureLowerer
from .generics import SpecializedDeclarationView, TypeSubstitution
from .ownership import CycleReturnBoundaryLowerer
from .types import CTypeLowerer

if TYPE_CHECKING:
    from .calls import CallableStorageBoundary, CallLowerer
    from .collections import CollectionLowerer
    from .exceptions import ExceptionLowerer
    from .expressions import ExpressionLowerer
    from .ownership import (
        CycleMetadata,
        ManagedLifetimeLowerer,
        ManagedValueSemantics,
        OwnershipLowerer,
    )
    from .session import LoweringSession
    from .statements import StatementLowerer


class ClassLowerer:
    """Own classes lowering for one run."""

    def __init__(
        self,
        session: LoweringSession,
        analyzed: AnalyzedProgram,
        types: CTypeLowerer,
        signatures: CallableSignatureLowerer,
        type_identity: TypeIdentity,
        expressions: ExpressionLowerer,
        statements: StatementLowerer,
        collections: CollectionLowerer,
        ownership: OwnershipLowerer,
        values: ManagedValueSemantics,
        lifetime: ManagedLifetimeLowerer,
        cycles: CycleMetadata,
        calls: CallLowerer,
        callable_boundaries: CallableStorageBoundary,
        exceptions: ExceptionLowerer,
    ) -> None:
        self._session = session
        self._analyzed = analyzed
        self._types = types
        self._signatures = signatures
        self._type_identity = type_identity
        self._expressions = expressions
        self._statements = statements
        self._collections = collections
        self._ownership = ownership
        self._values = values
        self._lifetime = lifetime
        self._cycles = cycles
        self._calls = calls
        self._callable_boundaries = callable_boundaries
        self._exceptions = exceptions
        self._pack_alignments: dict[int, int | None] = {}
        self._class_shard_loads: list[int] = []

    def reset_shard_loads(self) -> None:
        self._class_shard_loads = []

    @staticmethod
    def method_shard_weight(body) -> int:
        if body is None:
            return 1
        weight = 0
        stack = [body]
        while stack:
            cur = stack.pop()
            weight += 1
            stmts = getattr(cur, "statements", None)
            if stmts:
                stack.extend(stmts)
            cases = getattr(cur, "cases", None)
            if cases:
                stack.extend(cases)
            body_field = getattr(cur, "body", None)
            if isinstance(body_field, list):
                stack.extend(body_field)
            elif body_field is not None:
                stack.append(body_field)
            for attr in ("then_block", "else_block", "if_stmt", "try_block", "catch_block", "finally_block"):
                child = getattr(cur, attr, None)
                if child is not None:
                    stack.append(child)
        return weight

    def lower_declaration(self, declaration):
        return self.emit_class_decl(
            declaration,
        )

    def lower_specialization(self, view: SpecializedDeclarationView[ClassDecl]) -> None:
        self.emit_class_decl(view.declaration)

    def declare_specialization(self, view: SpecializedDeclarationView[ClassDecl]) -> None:
        """Declare every callable for one concrete class before any body lowers."""
        declaration = replace(view.declaration, name=view.symbol, generic_params=[])
        class_info = self._analyzed.class_table.get(view.base_name)
        selected_callables = view.selected_callables
        reachability = self._session.stdlib_reachability
        if reachability is not None:
            selected_callables = reachability.selected_callables(
                view.declaration, selected_callables, self._inherited_methods(class_info)
            )
        if class_info is not None:
            self.emit_class_callable_declarations(
                declaration,
                class_info,
                selected_callables,
            )

    def configure_pack_alignments(self, alignments: dict[int, int]) -> None:
        """Install the translation unit's resolved pragma-pack layout."""
        self._pack_alignments = dict(alignments)

    def emit_interface(self, name: str) -> None:
        """Emit typed dispatch over an unchanged managed receiver identity."""
        info = self._analyzed.interface_table[name]
        if info.generic_params:
            return
        table_name = f"__btrc_interface_{len(name)}_{name}"
        fields = []
        for method in info.methods.values():
            result = CType(text=self._types.render(method.return_type))
            parameters = [self._signatures.lower_source_param(param) for param in method.params]
            signature = f"{table_name}_{method.name}_fn"
            self._session.module.function_pointer_typedefs.append(
                IRFunctionPointerTypedef(
                    name=signature,
                    return_type=result,
                    param_types=[CType(text="void*"), *[param.c_type for param in parameters]],
                )
            )
            fields.append(IRStructField(c_type=CType(text=signature), name=method.name))
            function_name = f"{name}_{method.name}"
            dispatch_parameters = [IRParam(c_type=CType(text=f"{name}*"), name="self"), *parameters]
            self._session.module.function_decls.append(
                IRFunctionDecl(name=function_name, return_type=result, params=dispatch_parameters, is_static=True)
            )
            lookup = IRCall(
                callee="__btrc_interface_methods",
                args=[IRVar(name="self"), IRLiteral(text=f'"{name}"')],
                helper_ref="__btrc_interface_methods",
            )
            table = IRVarDecl(
                c_type=CType(text=f"const struct {table_name}*"),
                name="__btrc_methods",
                init=IRCast(target_type=CType(text=f"const struct {table_name}*"), expr=lookup),
            )
            call = IRCall(
                callee=IRFieldAccess(obj=IRVar(name="__btrc_methods"), field=method.name, arrow=True),
                args=[IRVar(name="self"), *[IRVar(name=param.name) for param in parameters]],
            )
            # Interface dispatch is part of a library's linkable surface, like
            # the class methods it reaches: the stdlib archive exports it rather
            # than shipping an unused static definition.
            self._session.module.function_defs.append(
                IRFunctionDef(
                    name=function_name,
                    return_type=result,
                    params=dispatch_parameters,
                    body=IRBlock(stmts=self._exceptions.forward(call, str(result), (table,))),
                    is_static=True,
                    archive_export=True,
                    # D11: its guard reads one effect atom per interface method.
                    role=("interface_dispatch"),
                )
            )
        if fields:
            self._session.module.struct_defs.append(IRStructDef(name=table_name, fields=fields))

    def emit_interface_bindings(self, emitted_name: str, info: ClassInfo) -> int:
        """One sparse, sorted dispatch directory per concrete class, not per value."""
        if info.is_abstract:
            return 0
        entries = []
        for name, interface in sorted(self._analyzed.interface_table.items()):
            if interface.generic_params or not self._types.is_subclass(info.name, name):
                continue
            methods = []
            for method in interface.methods.values():
                result = CType(text=self._types.render(method.return_type))
                parameters = [self._signatures.lower_source_param(param) for param in method.params]
                thunk_name = (
                    f"__btrc_interface_impl_{len(emitted_name)}_{emitted_name}_{len(name)}_{name}_{method.name}"
                )
                thunk_parameters = [IRParam(c_type=CType(text="void*"), name="__btrc_receiver"), *parameters]
                self._session.module.function_decls.append(
                    IRFunctionDecl(name=thunk_name, return_type=result, params=thunk_parameters, is_static=True)
                )
                call = IRCall(
                    callee=f"{emitted_name}_{method.name}",
                    args=[
                        IRCast(target_type=CType(text=f"{emitted_name}*"), expr=IRVar(name="__btrc_receiver")),
                        *[IRVar(name=param.name) for param in parameters],
                    ],
                )
                self._session.module.function_defs.append(
                    IRFunctionDef(
                        name=thunk_name,
                        return_type=result,
                        params=thunk_parameters,
                        body=IRBlock(stmts=self._exceptions.forward(call, str(result))),
                        is_static=True,
                        # D11: every implementation feeds its dispatcher's atom.
                        implements=(f"{name}_{method.name}"),
                    )
                )
                methods.append(IRFunctionRef(name=thunk_name))
            table_name = f"__btrc_interface_table_{len(emitted_name)}_{emitted_name}_{name}"
            self._session.module.global_decls.append(
                IRGlobalDecl(
                    c_type=CType(
                        text=f"const struct __btrc_interface_{len(name)}_{name}" if methods else "const unsigned char"
                    ),
                    name=table_name,
                    init=IRInitializerList(elements=methods) if methods else IRLiteral(text="0"),
                    is_static=True,
                )
            )
            entries.append(
                IRInitializerList(elements=[IRLiteral(text=f'"{name}"'), IRAddressOf(expr=IRVar(name=table_name))])
            )
        if entries:
            self._session.module.global_decls.append(
                IRGlobalDecl(
                    c_type=CType(text="const __btrc_interface_entry"),
                    name=f"__btrc_interfaces_{emitted_name}",
                    init=IRInitializerList(elements=entries),
                    is_unsized_array=True,
                    is_static=True,
                )
            )
        return len(entries)

    def emit_constructor(self, decl: ClassDecl, cls_info: ClassInfo) -> None:
        """Emit ``Class_init`` and allocating ``Class_new`` functions."""
        name = decl.name
        constructor = cls_info.constructor
        init_provenance = CallableProvenance(
            self._analyzed, self._session, self._types, self._signatures, self._expressions
        )
        init_constructor_params = [
            init_provenance.lower_source_param(param) for param in (constructor.params if constructor else [])
        ]
        init_params = [IRParam(c_type=CType(text=f"{name}*"), name="self"), *init_constructor_params]
        with self._exceptions.generated_frame():
            init_stmts = self._constructor_initialization(decl, cls_info, name, constructor, init_provenance)
            self._exceptions.close_generated(init_stmts)
        self._session.module.function_defs.append(
            IRFunctionDef(
                name=f"{name}_init",
                return_type=CType(text="void"),
                params=init_params,
                body=IRBlock(stmts=init_stmts),
                is_static=self._specialized_linkage(),
            )
        )
        new_provenance = CallableProvenance(
            self._analyzed, self._session, self._types, self._signatures, self._expressions
        )
        new_constructor_params = [
            new_provenance.lower_source_param(param) for param in (constructor.params if constructor else [])
        ]
        self_declaration = IRVarDecl(
            c_type=CType(text=f"{name}*"),
            name="self",
            init=IRCast(
                target_type=CType(text=f"{name}*"),
                expr=IRCall(
                    callee="__btrc_safe_calloc",
                    args=[IRLiteral(text="1"), IRSizeof(operand=CType(text=name))],
                    helper_ref="__btrc_safe_calloc",
                ),
            ),
        )
        self._session.require_helper("__btrc_safe_calloc")
        with self._exceptions.generated_frame() as frame:
            if frame is not None:
                # A partially constructed object is a slot its pad abandons (section 2.5).
                self._lifetime.declare_direct_slot(self_declaration, "__btrc_arc_abandon")
            cleanup_before, cleanup_after = self._expressions.constructor_cleanup_guard(self_declaration)
            new_stmts = [
                self_declaration,
                *cleanup_before,
                IRExprStmt(
                    expr=IRCall(
                        callee=f"{name}_init",
                        args=[IRVar(name="self"), *(IRVar(name=param.name) for param in new_constructor_params)],
                    )
                ),
                *cleanup_after,
                IRReturn(value=IRVar(name="self")),
            ]
            self._exceptions.close_generated(new_stmts)
        self._session.module.function_defs.append(
            IRFunctionDef(
                name=f"{name}_new",
                return_type=CType(text=f"{name}*"),
                params=new_constructor_params,
                body=IRBlock(stmts=new_stmts),
                is_static=self._specialized_linkage(),
            )
        )

    def _parent_symbol(self, cls_info: ClassInfo) -> str:
        """Resolve the emitted C struct/prefix symbol for ``cls_info``'s direct parent."""
        parent_name = cls_info.parent
        if not parent_name:
            return ""
        parent_info = self._analyzed.class_table.get(parent_name)
        if parent_info is None or not parent_info.generic_params:
            return parent_name
        specialization = self._session.active_specialization
        class_args = (
            specialization.type_arguments
            if specialization is not None and specialization.base_name == cls_info.name
            else ()
        )
        parent_args = self._type_identity.parent_arguments_of(cls_info, class_args)
        if len(parent_args) == len(parent_info.generic_params):
            return self._type_identity.specialization_symbol(parent_name, parent_args)
        return parent_name

    def _ancestor_specialization_view(
        self, cls_info: ClassInfo, owner_name: str
    ) -> SpecializedDeclarationView[ClassDecl] | None:
        """Build a temporary specialization view for a generic ancestor body/initializer."""
        if not owner_name or owner_name == cls_info.name:
            return None
        owner_info = self._analyzed.class_table.get(owner_name)
        if owner_info is None or not owner_info.generic_params:
            return None
        specialization = self._session.active_specialization
        class_args = (
            specialization.type_arguments
            if specialization is not None and specialization.base_name == cls_info.name
            else ()
        )
        ancestor_sub = self._type_identity.ancestor_substitution(
            cls_info.name, class_args, owner_name, self._analyzed.class_table
        )
        if len(ancestor_sub) != len(owner_info.generic_params):
            return None
        owner_args = tuple(ancestor_sub[param] for param in owner_info.generic_params)
        symbol = self._type_identity.specialization_symbol(owner_name, owner_args)
        return SpecializedDeclarationView(
            declaration=ClassDecl(name=owner_name),
            substitution=TypeSubstitution(ancestor_sub, self._analyzed.typedef_table, self._type_identity),
            symbol=symbol,
            base_name=owner_name,
            type_arguments=owner_args,
            selected_callables=frozenset(),
            owner_name=owner_name,
            owner_symbol=symbol,
        )

    @staticmethod
    def _constructor_has_super_call(constructor: MethodDecl | None) -> bool:
        if constructor is None or constructor.body is None:
            return False
        pending: list[object] = [constructor.body]
        seen: set[int] = set()
        while pending:
            node = pending.pop()
            if node is None or isinstance(node, (str, bytes, int, float, bool)):
                continue
            if isinstance(node, (list, tuple)):
                pending.extend(node)
                continue
            if not is_dataclass(node) or id(node) in seen:
                continue
            seen.add(id(node))
            if isinstance(node, CallExpr) and isinstance(node.callee, SuperExpr):
                return True
            for f in fields(node):
                pending.append(getattr(node, f.name))
        return False

    def _emit_field_initializer_stmts(
        self, initialized_fields, name, constructor, init_provenance, cls_info
    ) -> list[IRStmt]:
        if not initialized_fields:
            return []
        if self._parameters_shadow_field_initializers(constructor, initialized_fields):
            # A field initializer reads class scope, but in ``_init`` a
            # same-named constructor parameter would shadow the name it means.
            # Run the initializers in a function that has no such parameter.
            helper = f"__btrc_{name}_field_initializers"
            with self._exceptions.generated_frame():
                field_stmts = self._field_initializers(initialized_fields, init_provenance, cls_info)
                self._exceptions.close_generated(field_stmts)
            self._session.module.function_defs.append(
                IRFunctionDef(
                    name=helper,
                    return_type=CType(text="void"),
                    params=[IRParam(c_type=CType(text=f"{name}*"), name="self")],
                    body=IRBlock(stmts=field_stmts),
                    is_static=self._specialized_linkage(),
                )
            )
            return [IRExprStmt(expr=IRCall(callee=helper, args=[IRVar(name="self")]))]
        return self._field_initializers(initialized_fields, init_provenance, cls_info)

    def _constructor_initialization(self, decl, cls_info, name, constructor, init_provenance) -> list[IRStmt]:
        """``Class_init``'s body: the ARC header, the field initializers, then the constructor's own body."""
        init_stmts = self._ownership.arc_header_initialization(name)
        has_super_call = self._constructor_has_super_call(constructor)
        own_fields = {member.name for member in decl.members if isinstance(member, FieldDecl)}
        inherited = (
            []
            if has_super_call
            else [field for field_name, field in cls_info.fields.items() if field_name not in own_fields]
        )
        initialized_fields = [
            member
            for member in [*inherited, *decl.members]
            if isinstance(member, FieldDecl) and member.access != "class" and member.initializer
        ]
        leading_super = bool(
            has_super_call
            and constructor is not None
            and constructor.body is not None
            and constructor.body.statements
            and isinstance(constructor.body.statements[0], ExprStmt)
            and isinstance(constructor.body.statements[0].expr, CallExpr)
            and isinstance(constructor.body.statements[0].expr.callee, SuperExpr)
        )
        if leading_super and constructor is not None and constructor.body is not None:
            self._session.function_declarations = []
            self._session.current_return_c_type = "void"
            local_bindings = ["self", *(parameter.name for parameter in constructor.params)]
            init_stmts.extend(
                self._statements.lower_block(
                    Block(statements=[constructor.body.statements[0]]),
                    init_provenance,
                    local_bindings=local_bindings,
                    callable_bindings=constructor.params,
                ).stmts
            )
            init_stmts.extend(
                self._emit_field_initializer_stmts(initialized_fields, name, constructor, init_provenance, cls_info)
            )
            if len(constructor.body.statements) > 1:
                init_stmts.extend(
                    self._statements.lower_block(
                        Block(statements=constructor.body.statements[1:]),
                        init_provenance,
                        local_bindings=local_bindings,
                        callable_bindings=constructor.params,
                    ).stmts
                )
            return init_stmts
        init_stmts.extend(
            self._emit_field_initializer_stmts(initialized_fields, name, constructor, init_provenance, cls_info)
        )
        if constructor and constructor.body:
            self._session.function_declarations = []
            self._session.current_return_c_type = "void"
            init_stmts.extend(
                self._statements.lower_block(
                    constructor.body,
                    init_provenance,
                    local_bindings=["self", *(parameter.name for parameter in constructor.params)],
                    callable_bindings=constructor.params,
                ).stmts
            )
        return init_stmts

    def _field_initializers(self, initialized_fields, init_provenance, cls_info: ClassInfo) -> list[IRStmt]:
        """The statements that store each field initializer's value in ``self``."""
        field_stmts = []
        for member in initialized_fields:
            field_owner = cls_info.field_owners.get(member.name, cls_info.name)
            resolved_type = self._types.resolve_active_type(member.type) or member.type
            ancestor_view = self._ancestor_specialization_view(cls_info, field_owner)
            member_for_lower = replace(member, type=resolved_type) if ancestor_view is not None else member
            if ancestor_view is not None:
                with self._session.specialization(ancestor_view):
                    field_stmts.extend(self._lower_one_field_initializer(member_for_lower, init_provenance))
            else:
                field_stmts.extend(self._lower_one_field_initializer(member_for_lower, init_provenance))
        return field_stmts

    def _lower_one_field_initializer(self, member, init_provenance) -> list[IRStmt]:
        field_stmts = []
        self._callable_boundaries.reject_persistent_escape(
            member.type,
            member.initializer,
            "field storage",
            init_provenance,
        )
        target = IRFieldAccess(obj=IRVar(name="self"), field=member.name, arrow=True)
        with self._expressions.hosted_result_request(
            member.initializer,
            member.type,
            init_provenance,
        ):
            lowered_initializer = self._lower_field_init(member, init_provenance)
        prepared = self._expressions.prepare_lowered_value(
            member.initializer,
            member.type,
            lowered_initializer,
            init_provenance,
        )
        value = prepared.value
        value = self._types.upcast_class_pointer(member.type, prepared.effective_type, value)
        if getattr(member, "is_weak", False):
            if not isinstance(member.initializer, NullLiteral):
                self._session.require_helper("btrc_weak_store")
                if prepared.owned:
                    init_name = self._session.fresh_temp("__btrc_weak_init")
                    field_stmts.append(
                        IRVarDecl(c_type=CType(text=self._types.render(member.type)), name=init_name, init=value)
                    )
                    init_var = IRVar(name=init_name)
                    field_stmts.append(
                        IRExprStmt(
                            expr=IRCall(
                                callee="btrc_weak_store",
                                args=[IRAddressOf(expr=target), IRCast(target_type=CType(text="void*"), expr=init_var)],
                                helper_ref="btrc_weak_store",
                            )
                        )
                    )
                    field_stmts.append(IRExprStmt(expr=self._lifetime.release_value(init_var, member.type)))
                else:
                    field_stmts.append(
                        IRExprStmt(
                            expr=IRCall(
                                callee="btrc_weak_store",
                                args=[IRAddressOf(expr=target), IRCast(target_type=CType(text="void*"), expr=value)],
                                helper_ref="btrc_weak_store",
                            )
                        )
                    )
            return field_stmts
        if self._values.is_arc(member.type):
            field_stmts.append(
                IRExprStmt(
                    expr=self._lifetime.replace_edge_value(
                        target, value, member.type, IRVar(name="self"), adopt=prepared.owned
                    )
                )
            )
        elif self._values.tuple_has_managed_leaves(member.type):
            scalar_leaves, managed_leaves = self._values.tuple_leaves(member.type)
            init_name = self._session.fresh_temp("__btrc_tuple_init")
            field_stmts.append(
                IRVarDecl(c_type=CType(text=self._types.render(member.type)), name=init_name, init=value)
            )
            init_var = IRVar(name=init_name)
            for path, _leaf_type in scalar_leaves:
                field_stmts.append(
                    IRAssign(
                        target=self._tuple_slot(target, path),
                        value=self._tuple_slot(init_var, path),
                    )
                )
            for path, leaf_type in managed_leaves:
                leaf_slot = self._tuple_slot(target, path)
                leaf_value = self._tuple_slot(init_var, path)
                if self._values.is_arc(leaf_type):
                    field_stmts.append(
                        IRExprStmt(
                            expr=self._lifetime.replace_edge_value(
                                leaf_slot, leaf_value, leaf_type, IRVar(name="self"), adopt=False
                            )
                        )
                    )
                else:
                    field_stmts.append(IRAssign(target=leaf_slot, value=leaf_value))
                    field_stmts.append(
                        IRExprStmt(expr=self._lifetime.retain_edge_value(leaf_slot, leaf_type, IRVar(name="self")))
                    )
        else:
            field_stmts.append(IRAssign(target=target, value=value))
        if self._is_managed_field(member) and (not self._values.is_arc(member.type)):
            edge_effect = (
                self._lifetime.adopt_edge_value(target, member.type, IRVar(name="self"))
                if prepared.owned
                else self._lifetime.retain_edge_value(target, member.type, IRVar(name="self"))
            )
            field_stmts.append(IRExprStmt(expr=edge_effect))
        return field_stmts

    def _parameters_shadow_field_initializers(self, constructor, initialized) -> bool:
        """Whether a constructor parameter shares a name an initializer spells."""
        if constructor is None or self._session.foreign_body:
            return False
        parameters = {parameter.name for parameter in constructor.params}
        names: set[str] = set()
        for field in initialized:
            self._collect_spelled_names(field.initializer, names)
        return not parameters.isdisjoint(names)

    @classmethod
    def _collect_spelled_names(cls, node, names: set[str]) -> None:
        """Collect every identifier spelled in ``node``, at any depth."""
        if isinstance(node, list):
            for item in node:
                cls._collect_spelled_names(item, names)
            return
        if isinstance(node, Identifier):
            names.add(node.name)
            return
        if isinstance(node, (SelfExpr, SuperExpr)):
            names.add("self")
            return
        if not is_dataclass(node):
            return
        for node_field in fields(node):
            if node_field.name not in {"line", "col", "source_file"}:
                cls._collect_spelled_names(getattr(node, node_field.name), names)

    def _lower_field_init(self, field: FieldDecl, provenance: CallableProvenance):
        initializer = field.initializer
        field_type = self._types.canonical_type(field.type)
        is_empty = (
            (isinstance(initializer, BraceInitializer) and (not initializer.elements))
            or (isinstance(initializer, ListLiteral) and (not initializer.elements))
            or (isinstance(initializer, MapLiteral) and (not initializer.entries))
        )
        if is_empty and field_type and self._types.is_generic_class_type(field_type):
            mangled = self._type_identity.specialization_symbol(field_type.base, field_type.generic_args)
            empty = IRCall(callee=f"{mangled}_new", args=[])
            self._lifetime.record_value_type(empty, f"{mangled}*")
            return empty
        return self._expressions.lower_expr(
            initializer,
            provenance,
        )

    def _is_managed_field(self, field: FieldDecl) -> bool:
        return self._values.is_managed(field.type)

    def emit_class_callable_declarations(
        self,
        declaration: ClassDecl,
        class_info: ClassInfo,
        selected_callables: frozenset[tuple[str, str]] | None = None,
    ) -> None:
        """Register declarations for a class's own and inherited callables."""
        functions = [
            IRFunctionDecl(
                name=f"{declaration.name}_destroy",
                return_type=CType(text="void"),
                params=[IRParam(c_type=CType(text="void*"), name="object")],
                is_static=self._specialized_linkage(),
            ),
            *self.class_callable_declarations(declaration, class_info, selected_callables),
        ]
        for function in functions:
            self._session.declare_function_once(function)

    def class_callable_declarations(
        self,
        declaration: ClassDecl,
        class_info: ClassInfo,
        selected_callables: frozenset[tuple[str, str]] | None = None,
    ) -> list[IRFunctionDecl]:
        """Describe every callable prototype exposed by one concrete class."""
        if selected_callables is None and self._session.stdlib_reachability is not None:
            selected_callables = self._session.stdlib_reachability.selected_callables(
                declaration, None, self._inherited_methods(class_info)
            )
        name = declaration.name
        constructor_params = self._parameters(
            class_info.constructor.params if class_info.constructor else [],
            self._signatures,
        )
        declarations = [
            IRFunctionDecl(
                name=f"{name}_init",
                return_type=CType(text="void"),
                params=[IRParam(c_type=CType(text=f"{name}*"), name="self")] + constructor_params,
                is_static=self._specialized_linkage(),
            ),
            IRFunctionDecl(
                name=f"{name}_new",
                return_type=CType(text=f"{name}*"),
                params=list(constructor_params),
                is_static=self._specialized_linkage(),
            ),
        ]
        for member in declaration.members:
            if (
                isinstance(member, MethodDecl)
                and (not member.is_constructor)
                and (member.name != "__del__")
                and (not member.generic_params)
                and member.gpu is None
                and (selected_callables is None or ("method", member.name) in selected_callables)
            ):
                params = []
                if member.access != "class":
                    params.append(IRParam(c_type=CType(text=f"{name}*"), name="self"))
                params.extend(self._parameters(member.params, self._signatures))
                declarations.append(
                    IRFunctionDecl(
                        name=f"{name}_{member.name}",
                        return_type=CType(text=self._types.render(member.return_type)),
                        params=params,
                        is_static=self._specialized_linkage(),
                    )
                )
            elif isinstance(member, PropertyDecl):
                declarations.extend(self._property_declarations(name, member, self._signatures, selected_callables))
        declarations.extend(
            self._inherited_method_declarations(
                name,
                declaration,
                class_info,
                self._signatures,
                selected_callables,
            )
        )
        declarations.extend(
            self._inherited_property_declarations(
                name,
                declaration,
                class_info,
                self._signatures,
                selected_callables,
            )
        )
        return declarations

    @staticmethod
    def _parameters(parameters, signatures: CallableSignatureLowerer) -> list[IRParam]:
        return [signatures.lower_source_param(parameter) for parameter in parameters]

    def _property_declarations(
        self,
        class_name: str,
        declaration: PropertyDecl,
        signatures: CallableSignatureLowerer,
        selected_callables: frozenset[tuple[str, str]] | None = None,
    ) -> list[IRFunctionDecl]:
        prop_type = CType(text=self._types.render(declaration.type))
        is_static_prop = declaration.access == "class"
        self_params = [] if is_static_prop else [IRParam(c_type=CType(text=f"{class_name}*"), name="self")]
        result = []
        if declaration.has_getter and (selected_callables is None or ("get", declaration.name) in selected_callables):
            result.append(
                IRFunctionDecl(
                    name=f"{class_name}_get_{declaration.name}",
                    return_type=prop_type,
                    params=list(self_params),
                    is_static=self._specialized_linkage(),
                )
            )
        if declaration.has_setter and (selected_callables is None or ("set", declaration.name) in selected_callables):
            result.append(
                IRFunctionDecl(
                    name=f"{class_name}_set_{declaration.name}",
                    return_type=CType(text="void"),
                    params=[
                        *self_params,
                        signatures.lower_named_source_type_param(declaration.type, prop_type, "value"),
                    ],
                    is_static=self._specialized_linkage(),
                )
            )
        return result

    def _inherited_property_declarations(
        self,
        class_name: str,
        declaration: ClassDecl,
        class_info: ClassInfo,
        signatures: CallableSignatureLowerer,
        selected_callables: frozenset[tuple[str, str]] | None = None,
    ) -> list[IRFunctionDecl]:
        parent = self._analyzed.class_table.get(class_info.parent) if class_info.parent else None
        if parent is None:
            return []
        own = {member.name for member in declaration.members if isinstance(member, PropertyDecl)}
        result = []
        for name, prop in class_info.properties.items():
            if name not in own:
                result.extend(self._property_declarations(class_name, prop, signatures, selected_callables))
        return result

    def _inherited_method_declarations(
        self,
        class_name: str,
        declaration: ClassDecl,
        class_info: ClassInfo,
        signatures: CallableSignatureLowerer,
        selected_callables: frozenset[tuple[str, str]] | None = None,
    ) -> list[IRFunctionDecl]:
        if not class_info.parent or class_info.parent not in self._analyzed.class_table:
            return []
        declarations = []
        seen = {member.name for member in declaration.members if isinstance(member, MethodDecl)}
        for method_name, method in class_info.methods.items():
            if method_name in seen or method_name == "__del__" or method.is_constructor or method.generic_params:
                continue
            seen.add(method_name)
            if selected_callables is not None and ("method", method_name) not in selected_callables:
                continue
            params = []
            if method.access != "class":
                params.append(IRParam(c_type=CType(text=f"{class_name}*"), name="self"))
            params.extend(self._parameters(method.params, signatures))
            declarations.append(
                IRFunctionDecl(
                    name=f"{class_name}_{method_name}",
                    return_type=CType(text=self._types.render(method.return_type)),
                    params=params,
                    is_static=self._specialized_linkage(),
                )
            )
        return declarations

    def _class_is_ui(self, cls_info: ClassInfo) -> bool:
        seen: set[str] = set()
        current: ClassInfo | None = cls_info
        while current is not None and current.name not in seen:
            seen.add(current.name)
            if current.is_ui:
                return True
            dtor = current.methods.get("__del__")
            if dtor is not None and dtor.is_ui:
                return True
            current = self._analyzed.class_table.get(current.parent) if current.parent else None
        return False

    def _class_needs_weak_detach(self, cls_info: ClassInfo) -> bool:
        targets = self._analyzed.weak_target_bases
        if not targets:
            return False
        seen: set[str] = set()
        pending: list[str] = [cls_info.name]
        while pending:
            cur = pending.pop()
            if cur in seen:
                continue
            seen.add(cur)
            if cur in targets:
                return True
            info = self._analyzed.class_table.get(cur)
            if info is not None:
                if info.parent:
                    pending.append(info.parent)
                pending.extend(info.interfaces)
            else:
                iface = self._analyzed.interface_table.get(cur)
                if iface is not None and iface.parent:
                    pending.append(iface.parent)
        return False

    def emit_destructor(self, decl: ClassDecl, cls_info: ClassInfo) -> str | None:
        """Emit ClassName_destroy(self) which frees internal resources."""
        name = decl.name
        is_ui_class = self._class_is_ui(cls_info)
        needs_weak_detach = self._class_needs_weak_detach(cls_info)
        dtor = cls_info.methods.get("__del__")
        hook = None
        if dtor and dtor.body:
            # The hook copies the body of the nearest `__del__`, an ancestor's
            # when the class has none of its own.
            # `source_file` is a declaration attribute the frontend also stamps
            # on class members; a member lowered without the frontend has none.
            self._session.consult_source(getattr(dtor, "source_file", None))
            dtor_owner = cls_info.method_owners.get("__del__", cls_info.name)
            ancestor_view = self._ancestor_specialization_view(cls_info, dtor_owner)
            dtor_self_symbol = (
                None
                if dtor_owner == cls_info.name
                else (ancestor_view.owner_symbol if ancestor_view is not None else dtor_owner)
            )
            provenance = CallableProvenance(
                self._analyzed, self._session, self._types, self._signatures, self._expressions
            )
            self._session.function_declarations = []
            previous_return_type = self._session.current_return_type
            previous_return_c_type = self._session.current_return_c_type
            previous_return_owned = self._session.current_return_owned
            self._session.current_return_c_type = "void"
            self._session.current_return_type = None
            # Its retains take the try form under error returns (section 2.8).
            self._session.destructor_body = True
            try:
                if ancestor_view is not None:
                    with self._session.specialization(ancestor_view):
                        lowered_dtor = self._statements.lower_block(
                            dtor.body,
                            provenance,
                            local_bindings=["self"],
                        )
                else:
                    lowered_dtor = self._statements.lower_block(
                        dtor.body,
                        provenance,
                        local_bindings=["self"],
                    )
                hook = ClassLowerer.build_destructor_hook(name, lowered_dtor, self_type_name=dtor_self_symbol)
            finally:
                self._session.destructor_body = False
                self._session.current_return_type = previous_return_type
                self._session.current_return_c_type = previous_return_c_type
                self._session.current_return_owned = previous_return_owned
            hook.role = "destructor_hook"
            self._session.module.function_defs.append(hook)
        body_stmts: list[IRStmt] = [
            IRVarDecl(
                c_type=CType(text=f"{name}*"),
                name="self",
                init=IRCast(target_type=CType(text=f"{name}*"), expr=IRVar(name="object")),
            )
        ]
        if is_ui_class and hook is not None:
            self._session.require_helper("__btrc_arc_hook_guard")
            suppress_field = IRFieldAccess(
                obj=IRFieldAccess(obj=IRVar(name="self"), field="__arc", arrow=True),
                field="suppress_hook",
                arrow=False,
            )
            body_stmts.append(
                IRIf(
                    condition=IRBinOp(left=suppress_field, op="==", right=IRLiteral(text="0")),
                    then_block=IRBlock(
                        stmts=[
                            IRExprStmt(
                                expr=IRCall(
                                    callee="__btrc_arc_hook_guard",
                                    args=[
                                        IRFunctionRef(name=hook.name),
                                        IRVar(name="object"),
                                        IRLiteral(text="NULL"),
                                        IRLiteral(text="0"),
                                    ],
                                    helper_ref="__btrc_arc_hook_guard",
                                )
                            )
                        ]
                    ),
                )
            )
        if needs_weak_detach and not is_ui_class:
            self._session.require_helper("__btrc_weak_detach")
            body_stmts.append(
                IRExprStmt(
                    expr=IRCall(
                        callee="__btrc_weak_detach",
                        args=[IRVar(name="object")],
                        helper_ref="__btrc_weak_detach",
                    )
                )
            )
        # A destroy function's retains would take the try form too (section
        # 2.8); its field releases make none (D10).
        self._session.destructor_body = True
        try:
            for fname, fd in cls_info.instance_storage:
                if getattr(fd, "is_weak", False):
                    self._session.require_helper("btrc_weak_store")
                    body_stmts.append(
                        IRExprStmt(
                            expr=IRCall(
                                callee="btrc_weak_store",
                                args=[
                                    IRAddressOf(expr=IRFieldAccess(obj=IRVar(name="self"), field=fname, arrow=True)),
                                    IRLiteral(text="NULL"),
                                ],
                                helper_ref="btrc_weak_store",
                            )
                        )
                    )
                    continue
                resolved_ft = fd.type
                if self._session.active_specialization is not None:
                    resolved_ft = self._session.active_specialization.substitution.resolve(resolved_ft) or resolved_ft
                if resolved_ft is not None and resolved_ft.is_array and resolved_ft.array_size is not None:
                    elem_t = TypeSystem.strip_outer_storage(resolved_ft, array=True)
                    _, tuple_managed = self._values.tuple_leaves(elem_t)
                    if self._values.is_managed(elem_t) or tuple_managed:
                        idx_name = self._session.fresh_temp("__btrc_arr_i")
                        slot = IRIndex(
                            obj=IRFieldAccess(obj=IRVar(name="self"), field=fname, arrow=True),
                            index=IRVar(name=idx_name),
                        )
                        dest_prov = CallableProvenance(
                            self._analyzed, self._session, self._types, self._signatures, self._expressions
                        )
                        bound_expr = self._expressions.lower_expr(resolved_ft.array_size, dest_prov)
                        if self._values.is_managed(elem_t):
                            loop_stmts = [self._emit_slot_release(slot, elem_t)]
                        else:
                            loop_stmts = [
                                self._emit_slot_release(self._tuple_slot(slot, path), leaf_type)
                                for path, leaf_type in tuple_managed
                            ]
                        body_stmts.append(
                            IRFor(
                                init=IRVarDecl(c_type=CType(text="int"), name=idx_name, init=IRLiteral(text="0")),
                                condition=IRBinOp(left=IRVar(name=idx_name), op="<", right=bound_expr),
                                update=IRUnaryOp(op="++", operand=IRVar(name=idx_name), prefix=False),
                                body=IRBlock(stmts=loop_stmts),
                            )
                        )
                        continue
                _, tuple_managed = self._values.tuple_leaves(resolved_ft)
                if tuple_managed:
                    base_slot = IRFieldAccess(obj=IRVar(name="self"), field=fname, arrow=True)
                    for path, leaf_type in tuple_managed:
                        body_stmts.append(self._emit_slot_release(self._tuple_slot(base_slot, path), leaf_type))
                    continue
                if self._values.is_managed(fd.type):
                    body_stmts.append(
                        self._emit_field_release(
                            fname,
                            fd.type,
                        )
                    )
        finally:
            self._session.destructor_body = False
        body_stmts.append(IRExprStmt(expr=IRCall(callee="free", args=[IRVar(name="self")])))
        if is_ui_class:
            impl_name = f"{name}_destroy_impl"
            self._session.module.function_defs.append(
                IRFunctionDef(
                    name=impl_name,
                    return_type=CType(text="void"),
                    params=[IRParam(c_type=CType(text="void*"), name="object")],
                    body=IRBlock(stmts=body_stmts),
                    is_static=True,
                    role=("destroy"),
                )
            )
            trampoline_stmts: list[IRStmt] = []
            if needs_weak_detach:
                self._session.require_helper("__btrc_weak_detach")
                trampoline_stmts.append(
                    IRExprStmt(
                        expr=IRCall(
                            callee="__btrc_weak_detach",
                            args=[IRVar(name="object")],
                            helper_ref="__btrc_weak_detach",
                        )
                    )
                )
            self._session.require_helper("btrc_destroy_on_ui_thread")
            trampoline_stmts.append(
                IRExprStmt(
                    expr=IRCall(
                        callee="btrc_destroy_on_ui_thread",
                        args=[IRFunctionRef(name=impl_name), IRVar(name="object")],
                        helper_ref="btrc_destroy_on_ui_thread",
                    )
                )
            )
            self._session.module.function_defs.append(
                IRFunctionDef(
                    name=f"{name}_destroy",
                    return_type=CType(text="void"),
                    params=[IRParam(c_type=CType(text="void*"), name="object")],
                    body=IRBlock(stmts=trampoline_stmts),
                    is_static=self._specialized_linkage(),
                    role=("destroy"),
                )
            )
            return None
        self._session.module.function_defs.append(
            IRFunctionDef(
                name=f"{name}_destroy",
                return_type=CType(text="void"),
                params=[IRParam(c_type=CType(text="void*"), name="object")],
                body=IRBlock(stmts=body_stmts),
                is_static=self._specialized_linkage(),
                role=("destroy"),
            )
        )
        return GeneratedSymbolRegistry.destructor_hook_symbol(name) if hook is not None else None

    def emit_method(self, decl: ClassDecl, method: MethodDecl):
        """Emit ClassName_methodname(self, ...) as a free function."""
        provenance = CallableProvenance(self._analyzed, self._session, self._types, self._signatures, self._expressions)
        name = decl.name
        is_static = method.access == "class"
        collection_instance_method = not is_static and self._collections.owns_persistent_element_edges(
            self._session.current_class_name
        )
        specialization = self._session.active_specialization
        collection_type = (
            TypeExpr(
                base=self._session.current_class_name,
                generic_args=list(specialization.type_arguments),
            )
            if collection_instance_method and specialization is not None
            else None
        )
        params = []
        if not is_static:
            params.append(IRParam(c_type=CType(text=f"{name}*"), name="self"))
        for p in method.params:
            params.append(provenance.lower_source_param(p))
        ret_type = self._types.render(method.return_type) if method.return_type else "void"
        function = IRFunctionDef(
            name=f"{name}_{method.name}",
            return_type=CType(text=ret_type),
            params=params,
            is_static=self._specialized_linkage(),
            is_realtime=method.is_realtime,
        )
        body = IRBlock()
        batched_release = False
        if method.body:
            self._session.function_declarations = []
            previous_return_type = self._session.current_return_type
            previous_return_c_type = self._session.current_return_c_type
            previous_return_owned = self._session.current_return_owned
            previous_realtime = self._session.realtime_body
            self._session.current_return_c_type = ret_type
            self._session.current_return_type = method.return_type
            self._session.current_return_owned = True
            self._session.realtime_body = method.is_realtime
            try:
                edge_owner = "self" if collection_instance_method else None
                with (
                    self._session.persistent_edge_scope(edge_owner),
                    self._session.explicit_release_scope(
                        collection_instance_method and method.access == "public"
                    ) as release_batch,
                ):
                    body = self._statements.lower_block(
                        method.body,
                        provenance,
                        local_bindings=["self", *(parameter.name for parameter in method.params)],
                        callable_bindings=method.params,
                    )
                    batched_release = release_batch.deferred
            finally:
                self._session.realtime_body = previous_realtime
                self._session.current_return_type = previous_return_type
                self._session.current_return_c_type = previous_return_c_type
                self._session.current_return_owned = previous_return_owned
        function.body = body
        if collection_type is not None:
            self._collections.protect_collection_boundary(
                function,
                collection_type,
                self._types.resolve_active_type(method.return_type),
                batched_release=batched_release,
            )
        if batched_release:
            CycleReturnBoundaryLowerer.install_batched_release_boundary(function)
        self._session.module.function_defs.append(function)

    def emit_inherited_methods(
        self,
        decl: ClassDecl,
        cls_info: ClassInfo,
        own_methods: set[str],
        selected_callables: frozenset[tuple[str, str]] | None = None,
    ):
        """Emit wrapper functions for inherited methods not overridden."""
        if not cls_info.parent or cls_info.parent not in self._analyzed.class_table:
            return
        parent_symbol = self._parent_symbol(cls_info)
        for mname, method in cls_info.methods.items():
            if mname in own_methods or mname == "__del__" or method.is_constructor or method.generic_params:
                continue
            if selected_callables is not None and ("method", mname) not in selected_callables:
                continue
            if method.is_abstract or method.body is None:
                continue
            own_methods.add(mname)
            provenance = CallableProvenance(
                self._analyzed, self._session, self._types, self._signatures, self._expressions
            )
            params = []
            call_args = []
            if method.access != "class":
                params.append(IRParam(c_type=CType(text=f"{decl.name}*"), name="self"))
                call_args.append(IRCast(target_type=CType(text=f"{parent_symbol}*"), expr=IRVar(name="self")))
            for p in method.params:
                params.append(provenance.lower_source_param(p))
                call_args.append(IRVar(name=provenance.source_binding_c_name(p.name)))
            ret_type = self._types.render(method.return_type) if method.return_type else "void"
            call = IRCall(callee=f"{parent_symbol}_{mname}", args=call_args)
            body = IRBlock(stmts=self._exceptions.forward(call, ret_type))
            self._session.module.function_defs.append(
                IRFunctionDef(
                    name=f"{decl.name}_{mname}",
                    return_type=CType(text=ret_type),
                    params=params,
                    body=body,
                    is_static=self._specialized_linkage(),
                )
            )

    @staticmethod
    def _tuple_slot(base: IRExpr, path: tuple[str, ...]) -> IRExpr:
        slot = base
        for member in path:
            slot = IRFieldAccess(obj=slot, field=member, arrow=False)
        return slot

    def _emit_slot_release(self, slot: IRExpr, field_type) -> IRBlock:
        """Release one internal class slot without a reentrant collector flush."""
        if self._values.is_arc(field_type):
            return IRBlock(
                stmts=[
                    IRExprStmt(
                        expr=self._lifetime.replace_edge_value(
                            slot, IRLiteral(text="NULL"), field_type, IRVar(name="self"), adopt=False
                        )
                    )
                ]
            )
        old_name = self._session.fresh_temp("__btrc_destroy_field")
        return IRBlock(
            stmts=[
                IRVarDecl(c_type=CType(text=self._types.render(field_type)), name=old_name, init=slot),
                IRExprStmt(expr=self._lifetime.unlink_edge_value(IRVar(name=old_name), field_type, IRVar(name="self"))),
                IRAssign(target=slot, value=IRLiteral(text="NULL")),
                IRExprStmt(expr=self._lifetime.release_edge_value(IRVar(name=old_name), field_type)),
            ]
        )

    def _emit_field_release(self, field_name: str, field_type) -> IRBlock:
        """Release one internal field without a reentrant collector flush."""
        return self._emit_slot_release(IRFieldAccess(obj=IRVar(name="self"), field=field_name, arrow=True), field_type)

    def emit_property(
        self,
        declaration: ClassDecl,
        prop: PropertyDecl,
        selected_callables: frozenset[tuple[str, str]] | None = None,
    ) -> None:
        """Emit getter/setter functions for one declared property."""
        name = declaration.name
        prop_type = self._types.render(prop.type) if prop.type else "int"
        is_static_prop = prop.access == "class"
        backing = f"{name}__prop_{prop.name}" if is_static_prop else f"_prop_{prop.name}"
        self_params = [] if is_static_prop else [IRParam(c_type=CType(text=f"{name}*"), name="self")]
        if prop.has_getter and (selected_callables is None or ("get", prop.name) in selected_callables):
            provenance = CallableProvenance(
                self._analyzed, self._session, self._types, self._signatures, self._expressions
            )
            body = self._getter_body(
                prop,
                backing,
                prop_type,
                provenance,
            )
            self._session.module.function_defs.append(
                IRFunctionDef(
                    name=f"{name}_get_{prop.name}",
                    return_type=CType(text=prop_type),
                    params=list(self_params),
                    body=body,
                    is_static=self._specialized_linkage(),
                )
            )
        if prop.has_setter and (selected_callables is None or ("set", prop.name) in selected_callables):
            provenance = CallableProvenance(
                self._analyzed, self._session, self._types, self._signatures, self._expressions
            )
            value_name = provenance.source_binding_c_name("value")
            body = self._setter_body(
                prop,
                backing,
                value_name,
                provenance,
            )
            self._session.module.function_defs.append(
                IRFunctionDef(
                    name=f"{name}_set_{prop.name}",
                    return_type=CType(text="void"),
                    params=[
                        *self_params,
                        provenance.lower_named_source_type_param(prop.type, prop_type, "value"),
                    ],
                    body=body,
                    is_static=self._specialized_linkage(),
                )
            )

    def emit_inherited_properties(
        self,
        declaration: ClassDecl,
        class_info: ClassInfo,
        own_properties: set[str],
        selected_callables: frozenset[tuple[str, str]] | None = None,
    ) -> None:
        """Expose direct-parent property accessors with child-typed wrappers."""
        parent_name = class_info.parent
        parent = self._analyzed.class_table.get(parent_name) if parent_name else None
        if parent is None:
            return
        parent_symbol = self._parent_symbol(class_info)
        cast_self = IRCast(target_type=CType(text=f"{parent_symbol}*"), expr=IRVar(name="self"))
        for name, prop in class_info.properties.items():
            if name in own_properties:
                continue
            prop_type = CType(text=self._types.render(prop.type))
            if prop.has_getter and (selected_callables is None or ("get", name) in selected_callables):
                self._session.module.function_defs.append(
                    IRFunctionDef(
                        name=f"{declaration.name}_get_{name}",
                        return_type=prop_type,
                        params=[IRParam(c_type=CType(text=f"{declaration.name}*"), name="self")],
                        body=IRBlock(
                            stmts=self._exceptions.forward(
                                IRCall(callee=f"{parent_symbol}_get_{name}", args=[cast_self]), str(prop_type)
                            )
                        ),
                        is_static=self._specialized_linkage(),
                    )
                )
            if prop.has_setter and (selected_callables is None or ("set", name) in selected_callables):
                provenance = CallableProvenance(
                    self._analyzed, self._session, self._types, self._signatures, self._expressions
                )
                value_name = provenance.source_binding_c_name("value")
                self._session.module.function_defs.append(
                    IRFunctionDef(
                        name=f"{declaration.name}_set_{name}",
                        return_type=CType(text="void"),
                        params=[
                            IRParam(c_type=CType(text=f"{declaration.name}*"), name="self"),
                            provenance.lower_named_source_type_param(prop.type, prop_type, "value"),
                        ],
                        body=IRBlock(
                            stmts=self._exceptions.forward(
                                IRCall(callee=f"{parent_symbol}_set_{name}", args=[cast_self, IRVar(name=value_name)]),
                                "void",
                            )
                        ),
                        is_static=self._specialized_linkage(),
                    )
                )

    def _getter_body(
        self,
        prop,
        backing,
        prop_type,
        provenance: CallableProvenance,
    ):
        is_static_prop = prop.access == "class"
        if prop.getter_body is None:
            if is_static_prop:
                return IRBlock(stmts=[IRReturn(value=IRVar(name=backing))])
            return IRBlock(stmts=[IRReturn(value=IRFieldAccess(obj=IRVar(name="self"), field=backing, arrow=True))])
        previous_return_type = self._session.current_return_type
        previous_return_c_type = self._session.current_return_c_type
        previous_return_owned = self._session.current_return_owned
        self._session.function_declarations = []
        self._session.current_return_c_type = prop_type
        self._session.current_return_type = prop.type
        self._session.current_return_owned = True
        previous_backing = self._session.current_property_backing
        self._session.current_property_backing = prop.name if StorageModel.property_needs_backing(prop) else None
        try:
            body = self._statements.lower_block(
                prop.getter_body,
                provenance,
                local_bindings=[] if is_static_prop else ["self"],
            )
        finally:
            self._session.current_property_backing = previous_backing
            self._session.current_return_type = previous_return_type
            self._session.current_return_c_type = previous_return_c_type
            self._session.current_return_owned = previous_return_owned
        return body

    def _setter_body(
        self,
        prop,
        backing,
        value_name,
        provenance: CallableProvenance,
    ):
        is_static_prop = prop.access == "class"
        if prop.setter_body is None:
            if is_static_prop:
                target = IRVar(name=backing)
                if self._values.is_managed(prop.type):
                    old_name = self._session.fresh_temp("__btrc_property_old")
                    stmts = [
                        IRVarDecl(c_type=CType(text=self._types.render(prop.type)), name=old_name, init=target),
                        IRExprStmt(expr=self._lifetime.retain_value(IRVar(name=value_name), prop.type)),
                        IRAssign(target=target, value=IRVar(name=value_name)),
                        IRExprStmt(expr=self._lifetime.release_value(IRVar(name=old_name), prop.type)),
                    ]
                    flush = self._lifetime.poll_released_values(prop.type)
                    if flush is not None:
                        stmts.append(IRExprStmt(expr=flush))
                    return IRBlock(stmts=stmts)
                return IRBlock(stmts=[IRAssign(target=target, value=IRVar(name=value_name))])
            if self._values.is_managed(prop.type):
                target = IRFieldAccess(obj=IRVar(name="self"), field=backing, arrow=True)
                if self._values.is_arc(prop.type):
                    stmts = [
                        IRExprStmt(
                            expr=self._lifetime.replace_edge_value(
                                target, IRVar(name=value_name), prop.type, IRVar(name="self"), adopt=False
                            )
                        )
                    ]
                else:
                    old_name = self._session.fresh_temp("__btrc_property_old")
                    stmts = [
                        IRVarDecl(c_type=CType(text=self._types.render(prop.type)), name=old_name, init=target),
                        IRExprStmt(
                            expr=self._lifetime.unlink_edge_value(IRVar(name=old_name), prop.type, IRVar(name="self"))
                        ),
                        IRExprStmt(
                            expr=self._lifetime.retain_edge_value(IRVar(name=value_name), prop.type, IRVar(name="self"))
                        ),
                        IRAssign(target=target, value=IRVar(name=value_name)),
                        IRExprStmt(
                            expr=self._lifetime.release_edge_value(
                                IRVar(name=old_name), prop.type, replacement=IRVar(name=value_name)
                            )
                        ),
                    ]
                flush = self._lifetime.poll_released_values(prop.type)
                if flush is not None:
                    stmts.append(IRExprStmt(expr=flush))
                return IRBlock(stmts=stmts)
            return IRBlock(
                stmts=[
                    IRAssign(
                        target=IRFieldAccess(obj=IRVar(name="self"), field=backing, arrow=True),
                        value=IRVar(name=value_name),
                    )
                ]
            )
        previous_return_type = self._session.current_return_type
        previous_return_c_type = self._session.current_return_c_type
        self._session.function_declarations = []
        self._session.current_return_c_type = "void"
        self._session.current_return_type = None
        previous_backing = self._session.current_property_backing
        self._session.current_property_backing = prop.name if StorageModel.property_needs_backing(prop) else None
        try:
            body = self._statements.lower_block(
                prop.setter_body,
                provenance,
                local_bindings=["value"] if is_static_prop else ["self", "value"],
                callable_bindings=[("value", prop.type)],
            )
        finally:
            self._session.current_property_backing = previous_backing
            self._session.current_return_type = previous_return_type
            self._session.current_return_c_type = previous_return_c_type
        return body

    def emit_static_fields(self, declaration: ClassDecl) -> None:
        for member in declaration.members:
            if (
                isinstance(member, PropertyDecl)
                and member.access == "class"
                and StorageModel.property_needs_backing(member)
            ):
                self._session.module.global_decls.append(
                    IRGlobalDecl(
                        c_type=CType(text=self._types.render(member.type)),
                        name=f"{declaration.name}__prop_{member.name}",
                        init=None,
                        is_static=True,
                        is_volatile=self._types.volatile_qualifies_object(member.type),
                        effective_is_volatile=self._types.effective_outer_volatile(member.type),
                    )
                )
                continue
            if not isinstance(member, FieldDecl) or member.access != "class":
                continue
            field = member
            if getattr(field, "is_weak", False):
                self._session.module.global_decls.append(
                    IRGlobalDecl(
                        c_type=CType(text="void*"),
                        name=f"{declaration.name}_{field.name}",
                        init=IRLiteral(text="NULL"),
                        is_static=True,
                    )
                )
                continue
            provenance = CallableProvenance(
                self._analyzed, self._session, self._types, self._signatures, self._expressions
            )
            field_type, array_size = self._static_field_type(
                field,
                provenance,
            )
            initializer = field.initializer
            if initializer is not None:
                self._callable_boundaries.reject_persistent_escape(
                    field.type,
                    initializer,
                    "class field storage",
                    provenance,
                )
            init = (
                self._expressions.lower_static_initializer(
                    initializer,
                    provenance,
                )
                if initializer is not None
                else None
            )
            self._session.module.global_decls.append(
                IRGlobalDecl(
                    c_type=CType(text=self._types.render(field_type)),
                    name=f"{declaration.name}_{field.name}",
                    init=init,
                    array_size=array_size,
                    is_static=True,
                    is_volatile=self._types.volatile_qualifies_object(field.type),
                    effective_is_volatile=self._types.effective_outer_volatile(field.type),
                )
            )

    def _static_field_type(self, field, provenance: CallableProvenance):
        if not field.type.is_array:
            return (field.type, None)
        from src.compiler.python.analyzer.types import TypeSystem

        field_type = TypeSystem.strip_outer_storage(field.type, array=True)
        if field.type.array_size is not None:
            return (
                field_type,
                self._expressions.lower_expr(
                    field.type.array_size,
                    provenance,
                ),
            )
        if isinstance(field.initializer, (BraceInitializer, ListLiteral)):
            return (field_type, self._expressions.array_initializer_extent(field.type, field.initializer))
        extent = self._expressions.string_array_extent(field.initializer)
        if extent is not None:
            return (field_type, extent)
        return (field.type, None)

    def lower_instance_storage_field(
        self,
        name,
        field_type,
        provenance: CallableProvenance,
    ) -> IRStructField:
        """Preserve a fixed source array as embedded class-instance storage."""
        if field_type is not None and field_type.is_array and (field_type.array_size is not None):
            element_type = TypeSystem.strip_outer_storage(field_type, array=True)
            return IRStructField(
                c_type=CType(text=self._types.render(element_type)),
                name=name,
                array_size=self._expressions.lower_expr(
                    field_type.array_size,
                    provenance,
                ),
                is_volatile=self._types.volatile_qualifies_object(field_type),
                effective_is_volatile=self._types.effective_outer_volatile(field_type),
            )
        return IRStructField(
            c_type=CType(text=self._types.render(field_type)),
            name=name,
            is_volatile=self._types.volatile_qualifies_object(field_type),
            effective_is_volatile=self._types.effective_outer_volatile(field_type),
        )

    def emit_class_visitor(
        self,
        emitted_name: str,
        concrete_type: TypeExpr,
        storage: Iterable[tuple[str, object]],
    ) -> None:
        """Emit ``NAME_visit(object, fn)`` for one cyclable representation."""
        self._cycles.register_visitor(emitted_name)
        self._collections.ensure_cycle_callback_alias()
        visitor_name = self._cycles.visitor_symbol(emitted_name)
        params = [
            IRParam(c_type=CType(text="void*"), name="object"),
            IRParam(c_type=CType(text="__btrc_field_visit_fn"), name="fn"),
            IRParam(c_type=CType(text="void*"), name="context"),
        ]
        self._session.module.function_decls.append(
            IRFunctionDecl(name=visitor_name, return_type=CType(text="void"), params=list(params), is_static=True)
        )
        body = [
            IRVarDecl(
                c_type=CType(text=f"{emitted_name}*"),
                name="self",
                init=IRCast(target_type=CType(text=f"{emitted_name}*"), expr=IRVar(name="object")),
            )
        ]
        collection_visits = self._collections.cycle_storage_visit_stmts(
            concrete_type,
            IRVar(name="self"),
        )
        visited = bool(collection_visits)
        if collection_visits is not None:
            body.extend(collection_visits)
        else:
            specialization = self._session.active_specialization
            for field_name, field_decl in storage:
                if getattr(field_decl, "is_weak", False):
                    continue
                field_type = getattr(field_decl, "type", None)
                if field_type is None:
                    continue
                if specialization is not None:
                    field_type = specialization.substitution.resolve(field_type)
                if field_type is None:
                    continue
                field = IRFieldAccess(obj=IRVar(name="self"), field=field_name, arrow=True)
                if field_type.is_array and field_type.array_size is not None:
                    elem_t = TypeSystem.strip_outer_storage(field_type, array=True)
                    idx_name = self._session.fresh_temp("__btrc_visit_i")
                    elem_visits = self._collections.slot_visit_stmts(
                        elem_t,
                        IRIndex(obj=field, index=IRVar(name=idx_name)),
                    )
                    if elem_visits:
                        vis_prov = CallableProvenance(
                            self._analyzed, self._session, self._types, self._signatures, self._expressions
                        )
                        bound_expr = self._expressions.lower_expr(field_type.array_size, vis_prov)
                        body.append(
                            IRFor(
                                init=IRVarDecl(c_type=CType(text="int"), name=idx_name, init=IRLiteral(text="0")),
                                condition=IRBinOp(left=IRVar(name=idx_name), op="<", right=bound_expr),
                                update=IRUnaryOp(op="++", operand=IRVar(name=idx_name), prefix=False),
                                body=IRBlock(stmts=elem_visits),
                            )
                        )
                        visited = True
                    continue
                field_visits = self._collections.slot_visit_stmts(
                    field_type,
                    field,
                )
                visited = visited or bool(field_visits)
                body.extend(field_visits)
        if not visited:
            body.extend(
                [
                    IRExprStmt(expr=IRCast(target_type=CType(text="void"), expr=IRVar(name="self"))),
                    IRExprStmt(expr=IRCast(target_type=CType(text="void"), expr=IRVar(name="fn"))),
                    IRExprStmt(expr=IRCast(target_type=CType(text="void"), expr=IRVar(name="context"))),
                ]
            )
        self._session.module.function_defs.append(
            IRFunctionDef(
                name=visitor_name,
                return_type=CType(text="void"),
                params=params,
                body=IRBlock(stmts=body),
                is_static=True,
                archive_export=True,
                # Its traversal callback is the runtime's own visitor, which
                # cannot raise: never guarded (D12).
                role=("visit"),
            )
        )

    def emit_struct_decl(self, decl: StructDecl):
        """Emit a plain struct (not class) definition."""
        if decl.is_forward:
            return
        provenance = CallableProvenance(self._analyzed, self._session, self._types, self._signatures, self._expressions)
        fields = self._record_fields(decl, provenance)
        self._session.module.struct_defs.append(
            IRStructDef(
                name=decl.name,
                fields=fields,
                pack_alignment=self._pack_alignments.get(id(decl)),
                is_union=decl.is_union,
            )
        )

    def _record_fields(self, record, provenance: CallableProvenance) -> list[IRStructField]:
        fields = []
        for f in TypeSystem.record_declarators(record):
            if isinstance(f, AnonymousMember):
                fields.append(
                    IRStructField(
                        c_type=CType(text=TypeSystem.record_keyword(f)),
                        name="",
                        record_fields=self._record_fields(f, provenance),
                    )
                )
                continue
            flexible = TypeSystem.is_flexible_array_member(f)
            if f.type and f.type.is_array and (f.type.array_size or flexible):
                base_type = TypeSystem.strip_outer_storage(f.type, array=True)
                fields.append(
                    IRStructField(
                        c_type=CType(text=self._types.render(base_type)),
                        name=f.name,
                        array_size=(None if flexible else self._expressions.lower_expr(f.type.array_size, provenance)),
                        is_unsized_array=flexible,
                        is_volatile=self._types.volatile_qualifies_object(f.type),
                        effective_is_volatile=self._types.effective_outer_volatile(f.type),
                    )
                )
            else:
                fields.append(
                    IRStructField(
                        c_type=CType(text=self._types.render(f.type)),
                        name=f.name,
                        is_volatile=self._types.volatile_qualifies_object(f.type),
                        effective_is_volatile=self._types.effective_outer_volatile(f.type),
                    )
                )
        return fields

    def emit_class_decl(self, decl: ClassDecl):
        """Emit a class: struct + constructor + destructor + methods."""
        source_declaration = decl
        source_name = decl.name
        cls_info = self._analyzed.class_table.get(source_name)
        if not cls_info:
            return
        specialization = self._session.active_specialization
        selected_callables = specialization.selected_callables if specialization is not None else None
        reachability = self._session.stdlib_reachability
        if reachability is not None:
            selected_callables = reachability.selected_callables(
                source_declaration, selected_callables, self._inherited_methods(cls_info)
            )
        if specialization is not None and specialization.declaration is decl:
            decl = replace(decl, name=specialization.symbol, generic_params=[])
        self._session.current_class = cls_info
        self._session.current_class_name = source_name
        sharded = specialization is None and self._session.declarations_elsewhere and self._session.shard_count > 1
        primary_shard = (
            specialization is not None or not self._session.declarations_elsewhere or self._session.shard_index == 0
        )
        if primary_shard:
            self._emit_class_struct(
                decl,
                cls_info,
                source_declaration,
            )
            self.emit_static_fields(
                decl,
            )
            self.emit_class_callable_declarations(
                decl,
                cls_info,
                selected_callables,
            )
            self.emit_constructor(
                decl,
                cls_info,
            )
            destructor_hook = self.emit_destructor(
                decl,
                cls_info,
            )
            visitor_name = None
            specialized_type = TypeExpr(
                base=source_name,
                generic_args=list(specialization.type_arguments) if specialization is not None else [],
            )
            if self._cycles.type_needs_visitor(specialized_type, set()):
                self.emit_class_visitor(
                    decl.name,
                    specialized_type,
                    cls_info.instance_storage,
                )
                visitor_name = self._cycles.visitor_symbol(decl.name)
            interface_count = self.emit_interface_bindings(decl.name, cls_info)
            self._ownership.emit_arc_descriptor(decl.name, visitor_name, destructor_hook, interface_count)
        own_methods = set()
        own_properties = set()
        sharded_methods: list[MethodDecl] = []
        sharded_weights: list[int] = []
        for member in decl.members:
            if isinstance(member, MethodDecl) and (not member.is_constructor) and (member.name != "__del__"):
                own_methods.add(member.name)
                if (
                    not member.generic_params
                    and (not member.is_abstract)
                    and (member.body is not None)
                    # An entry point's body is never compiled to C (section 2.9).
                    and member.gpu is None
                    and (selected_callables is None or ("method", member.name) in selected_callables)
                ):
                    if not sharded:
                        self.emit_method(
                            decl,
                            member,
                        )
                    else:
                        sharded_methods.append(member)
                        sharded_weights.append(ClassLowerer.method_shard_weight(member.body))
            elif isinstance(member, PropertyDecl):
                if primary_shard:
                    self.emit_property(
                        decl,
                        member,
                        selected_callables,
                    )
                own_properties.add(member.name)
        if sharded:
            if len(self._class_shard_loads) != self._session.shard_count:
                self._class_shard_loads = [0] * self._session.shard_count
            self._class_shard_loads[0] += 25
        if sharded and sharded_methods:
            count = len(sharded_methods)
            order = list(range(count))
            for outer in range(1, count):
                key_idx = order[outer]
                key_weight = sharded_weights[key_idx]
                inner = outer - 1
                while inner >= 0 and sharded_weights[order[inner]] < key_weight:
                    order[inner + 1] = order[inner]
                    inner -= 1
                order[inner + 1] = key_idx
            assigned = [0] * count
            for idx in order:
                best_bin = 0
                best_load = self._class_shard_loads[0]
                for b in range(1, self._session.shard_count):
                    if self._class_shard_loads[b] < best_load:
                        best_load = self._class_shard_loads[b]
                        best_bin = b
                assigned[idx] = best_bin
                self._class_shard_loads[best_bin] = best_load + sharded_weights[idx]
            for idx, member in enumerate(sharded_methods):
                if assigned[idx] == self._session.shard_index:
                    self.emit_method(decl, member)
        if primary_shard:
            if cls_info.parent and cls_info.parent in self._analyzed.class_table:
                self.emit_inherited_methods(
                    decl,
                    cls_info,
                    own_methods,
                    selected_callables,
                )
            self.emit_inherited_properties(
                decl,
                cls_info,
                own_properties,
                selected_callables,
            )
        self._session.current_class = None
        self._session.current_class_name = ""

    def _inherited_methods(self, class_info: ClassInfo | None) -> list[MethodDecl]:
        """Every ancestor's methods, nearest ancestor first."""
        methods: list[MethodDecl] = []
        parent_name = class_info.parent if class_info is not None else None
        while parent_name and parent_name in self._analyzed.class_table:
            parent_info = self._analyzed.class_table[parent_name]
            methods.extend(parent_info.methods.values())
            parent_name = parent_info.parent
        return methods

    def _specialized_linkage(self) -> bool:
        """Whether the active class instance has translation-unit-local linkage."""
        return self._session.active_specialization is not None

    def _emit_class_struct(
        self,
        decl: ClassDecl,
        cls_info: ClassInfo,
        source_declaration: ClassDecl,
    ) -> None:
        """Emit the struct definition for a class."""
        provenance = CallableProvenance(self._analyzed, self._session, self._types, self._signatures, self._expressions)
        fields: list[IRStructField] = []
        fields.append(self._ownership.arc_header_field())
        for storage_name, member in cls_info.instance_storage:
            if getattr(member, "is_weak", False):
                fields.append(IRStructField(c_type=CType(text="void*"), name=storage_name))
            else:
                fields.append(
                    self.lower_instance_storage_field(
                        storage_name,
                        member.type,
                        provenance,
                    )
                )
        self._session.module.struct_defs.append(
            IRStructDef(
                name=decl.name,
                fields=fields,
                pack_alignment=self._pack_alignments.get(id(source_declaration)),
            )
        )

    @staticmethod
    def build_destructor_hook(owner_name: str, body: IRBlock, *, self_type_name: str | None = None) -> IRFunctionDef:
        """Build the isolated function containing a source ``__del__`` body."""
        self_c_type = f"{self_type_name or owner_name}*"
        return IRFunctionDef(
            name=GeneratedSymbolRegistry.destructor_hook_symbol(owner_name),
            return_type=CType(text="void"),
            params=[IRParam(c_type=CType(text="void*"), name="object")],
            body=IRBlock(
                stmts=[
                    IRVarDecl(
                        c_type=CType(text=self_c_type),
                        name="self",
                        init=IRCast(target_type=CType(text=self_c_type), expr=IRVar(name="object")),
                    ),
                    IRExprStmt(expr=IRCast(target_type=CType(text="void"), expr=IRVar(name="self"))),
                    *body.stmts,
                ]
            ),
            is_static=True,
            archive_export=True,
        )
