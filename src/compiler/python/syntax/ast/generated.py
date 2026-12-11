"""AST node definitions for the btrc language.

Auto-generated from src/language/ast.asdl by tools/compiler_codegen/ast.py.
DO NOT EDIT BY HAND.
"""

from __future__ import annotations

from dataclasses import dataclass
from dataclasses import field as _dc_field
from typing import Optional, Union


@dataclass(kw_only=True)
class Program:
    declarations: list[decl] = _dc_field(default_factory=list)
    doc_comments: list[DocComment] = _dc_field(default_factory=list)


@dataclass(kw_only=True)
class PreprocessorDirective:
    text: str = ""
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)
    source_file: Optional[str] = _dc_field(default=None, compare=False)


@dataclass(kw_only=True)
class ImportDecl:
    spec: import_spec
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)
    source_file: Optional[str] = _dc_field(default=None, compare=False)


@dataclass(kw_only=True)
class ClassDecl:
    name: str = ""
    generic_params: list[str] = _dc_field(default_factory=list)
    generic_value_params: list[GenericParam] = _dc_field(default_factory=list)
    members: list[class_member] = _dc_field(default_factory=list)
    parent: Optional[str] = None
    parent_generic_args: list[TypeExpr] = _dc_field(default_factory=list)
    interfaces: list[str] = _dc_field(default_factory=list)
    is_abstract: bool = False
    must_close: bool = False
    must_close_methods: str = ""
    is_aspect: bool = False
    is_ui: bool = False
    dsp_mode: str = ""
    decorators: list[Decorator] = _dc_field(default_factory=list)
    name_line: int = _dc_field(default=0, compare=False)
    name_col: int = _dc_field(default=0, compare=False)
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)
    source_file: Optional[str] = _dc_field(default=None, compare=False)


@dataclass(kw_only=True)
class InterfaceDecl:
    name: str = ""
    methods: list[MethodSig] = _dc_field(default_factory=list)
    parent: Optional[str] = None
    generic_params: list[str] = _dc_field(default_factory=list)
    generic_value_params: list[GenericParam] = _dc_field(default_factory=list)
    decorators: list[Decorator] = _dc_field(default_factory=list)
    name_line: int = _dc_field(default=0, compare=False)
    name_col: int = _dc_field(default=0, compare=False)
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)
    source_file: Optional[str] = _dc_field(default=None, compare=False)


@dataclass(kw_only=True)
class FunctionDecl:
    return_type: TypeExpr
    name: str = ""
    params: list[Param] = _dc_field(default_factory=list)
    body: Optional[Block] = None
    gpu: Optional[GpuStage] = None
    is_realtime: bool = False
    dsp_mode: str = ""
    is_ui: bool = False
    ui_blocking: bool = False
    ui_effect: str = ""
    is_nothrow: bool = False
    is_noalloc: bool = False
    is_alloc_arena: bool = False
    requires_clauses: list[expr] = _dc_field(default_factory=list)
    ensures_clauses: list[expr] = _dc_field(default_factory=list)
    decorators: list[Decorator] = _dc_field(default_factory=list)
    keep_return: bool = False
    name_line: int = _dc_field(default=0, compare=False)
    name_col: int = _dc_field(default=0, compare=False)
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)
    source_file: Optional[str] = _dc_field(default=None, compare=False)


@dataclass(kw_only=True)
class StructDecl:
    name: str = ""
    fields: list[field_def] = _dc_field(default_factory=list)
    is_forward: bool = False
    is_union: bool = False
    decorators: list[Decorator] = _dc_field(default_factory=list)
    name_line: int = _dc_field(default=0, compare=False)
    name_col: int = _dc_field(default=0, compare=False)
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)
    source_file: Optional[str] = _dc_field(default=None, compare=False)


@dataclass(kw_only=True)
class EnumDecl:
    name: str = ""
    values: list[EnumValue] = _dc_field(default_factory=list)
    decorators: list[Decorator] = _dc_field(default_factory=list)
    name_line: int = _dc_field(default=0, compare=False)
    name_col: int = _dc_field(default=0, compare=False)
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)
    source_file: Optional[str] = _dc_field(default=None, compare=False)


@dataclass(kw_only=True)
class RichEnumDecl:
    name: str = ""
    variants: list[RichEnumVariant] = _dc_field(default_factory=list)
    decorators: list[Decorator] = _dc_field(default_factory=list)
    name_line: int = _dc_field(default=0, compare=False)
    name_col: int = _dc_field(default=0, compare=False)
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)
    source_file: Optional[str] = _dc_field(default=None, compare=False)


@dataclass(kw_only=True)
class TypedefDecl:
    original: TypeExpr
    alias: str = ""
    name_line: int = _dc_field(default=0, compare=False)
    name_col: int = _dc_field(default=0, compare=False)
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)
    source_file: Optional[str] = _dc_field(default=None, compare=False)


@dataclass(kw_only=True)
class AnnotationDecl:
    name: str = ""
    forbids: list[str] = _dc_field(default_factory=list)
    requires_caller: list[str] = _dc_field(default_factory=list)
    name_line: int = _dc_field(default=0, compare=False)
    name_col: int = _dc_field(default=0, compare=False)
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)
    source_file: Optional[str] = _dc_field(default=None, compare=False)


@dataclass(kw_only=True)
class Decorator:
    name: str = ""
    args: list[expr] = _dc_field(default_factory=list)
    arg_names: list[str] = _dc_field(default_factory=list)
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class GpuStage:
    kind: str = ""
    workgroup: list[expr] = _dc_field(default_factory=list)
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class LibraryGlob:
    recursive: bool = False


@dataclass(kw_only=True)
class LibraryModules:
    names: list[str] = _dc_field(default_factory=list)


@dataclass(kw_only=True)
class PackagePath:
    segments: list[str] = _dc_field(default_factory=list)


@dataclass(kw_only=True)
class RelativePath:
    path: str = ""


@dataclass(kw_only=True)
class QuotedPath:
    path: str = ""


@dataclass(kw_only=True)
class TypeExpr:
    base: str = ""
    generic_args: list[TypeExpr] = _dc_field(default_factory=list)
    pointer_depth: int = 0
    is_array: bool = False
    is_register: bool = False
    is_auto: bool = False
    array_size: Optional[expr] = None
    elements: list[expr] = _dc_field(default_factory=list)
    is_const: bool = False
    is_nullable: bool = False
    nullable_outer_depth: int = 0
    is_static: bool = False
    is_extern: bool = False
    is_volatile: bool = False
    array_pointer_depth: int = 0
    generic_value: Optional[expr] = None
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class GenericParam:
    name: str = ""
    value_type: Optional[TypeExpr] = None
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class Param:
    type: TypeExpr
    name: str = ""
    default: Optional[expr] = None
    keep: bool = False
    vertex_input: str = ""
    specialize: bool = False
    name_line: int = _dc_field(default=0, compare=False)
    name_col: int = _dc_field(default=0, compare=False)
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class FieldDecl:
    access: str = ""
    is_private_static: bool = False
    type: TypeExpr
    name: str = ""
    initializer: Optional[expr] = None
    is_state: bool = False
    is_weak: bool = False
    decorators: list[Decorator] = _dc_field(default_factory=list)
    name_line: int = _dc_field(default=0, compare=False)
    name_col: int = _dc_field(default=0, compare=False)
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class MethodDecl:
    access: str = ""
    is_private_static: bool = False
    return_type: TypeExpr
    name: str = ""
    is_constructor: bool = False
    generic_params: list[str] = _dc_field(default_factory=list)
    generic_value_params: list[GenericParam] = _dc_field(default_factory=list)
    params: list[Param] = _dc_field(default_factory=list)
    body: Optional[Block] = None
    gpu: Optional[GpuStage] = None
    is_realtime: bool = False
    dsp_mode: str = ""
    is_ui: bool = False
    ui_blocking: bool = False
    ui_effect: str = ""
    is_nothrow: bool = False
    is_noalloc: bool = False
    is_alloc_arena: bool = False
    requires_clauses: list[expr] = _dc_field(default_factory=list)
    ensures_clauses: list[expr] = _dc_field(default_factory=list)
    decorators: list[Decorator] = _dc_field(default_factory=list)
    is_abstract: bool = False
    is_override: bool = False
    keep_return: bool = False
    name_line: int = _dc_field(default=0, compare=False)
    name_col: int = _dc_field(default=0, compare=False)
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class PropertyDecl:
    access: str = ""
    is_private_static: bool = False
    type: TypeExpr
    name: str = ""
    has_getter: bool = False
    has_setter: bool = False
    getter_body: Optional[Block] = None
    setter_body: Optional[Block] = None
    decorators: list[Decorator] = _dc_field(default_factory=list)
    name_line: int = _dc_field(default=0, compare=False)
    name_col: int = _dc_field(default=0, compare=False)
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class MethodSig:
    return_type: TypeExpr
    name: str = ""
    params: list[Param] = _dc_field(default_factory=list)
    is_ui: bool = False
    decorators: list[Decorator] = _dc_field(default_factory=list)
    keep_return: bool = False
    name_line: int = _dc_field(default=0, compare=False)
    name_col: int = _dc_field(default=0, compare=False)
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class EnumValue:
    name: str = ""
    value: Optional[expr] = None
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class RichEnumVariant:
    name: str = ""
    params: list[Param] = _dc_field(default_factory=list)
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class FieldDef:
    type: TypeExpr
    name: str = ""
    value: Optional[expr] = None
    is_position: bool = False
    is_flat: bool = False
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class AnonymousMember:
    is_union: bool = False
    fields: list[field_def] = _dc_field(default_factory=list)
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class Block:
    statements: list[stmt] = _dc_field(default_factory=list)
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class VarDeclStmt:
    type: Optional[TypeExpr] = None
    name: str = ""
    initializer: Optional[expr] = None
    is_state: bool = False
    is_weak: bool = False
    name_line: int = _dc_field(default=0, compare=False)
    name_col: int = _dc_field(default=0, compare=False)
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class ReturnStmt:
    value: Optional[expr] = None
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class IfStmt:
    condition: expr
    then_block: Block
    else_block: Optional[if_else] = None
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class WhileStmt:
    condition: expr
    body: Block
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class DoWhileStmt:
    body: Block
    condition: expr
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class ForInStmt:
    var_name: str = ""
    var_name2: Optional[str] = None
    iterable: expr
    body: Block
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class CForStmt:
    init: Optional[for_init] = None
    condition: Optional[expr] = None
    update: Optional[expr] = None
    body: Block
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class ParallelForStmt:
    var_name: str = ""
    iterable: expr
    body: Block
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class SwitchStmt:
    value: expr
    cases: list[CaseClause] = _dc_field(default_factory=list)
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class BreakStmt:
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class ContinueStmt:
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class ExprStmt:
    expr: expr
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class DeleteStmt:
    expr: expr
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class TryCatchStmt:
    try_block: Block
    catch_var: str = ""
    catch_type: Optional[TypeExpr] = None
    catch_block: Optional[Block] = None
    finally_block: Optional[Block] = None
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class ThrowStmt:
    expr: expr
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class KeepStmt:
    expr: expr
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class ReleaseStmt:
    expr: expr
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class GotoStmt:
    name: str = ""
    name_line: int = _dc_field(default=0, compare=False)
    name_col: int = _dc_field(default=0, compare=False)
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class LabelStmt:
    name: str = ""
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class ElseBlock:
    body: Block


@dataclass(kw_only=True)
class ElseIf:
    if_stmt: stmt


@dataclass(kw_only=True)
class ForInitVar:
    declarations: list[stmt] = _dc_field(default_factory=list)


@dataclass(kw_only=True)
class ForInitExpr:
    expression: expr


@dataclass(kw_only=True)
class CaseClause:
    value: Optional[expr] = None
    body: list[stmt] = _dc_field(default_factory=list)
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class IntLiteral:
    value: int = 0
    raw: str = ""
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class FloatLiteral:
    value: float = 0.0
    raw: str = ""
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class StringLiteral:
    value: str = ""
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class CharLiteral:
    value: str = ""
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class BoolLiteral:
    value: bool = False
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class NullLiteral:
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class Identifier:
    name: str = ""
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class SelfExpr:
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class SuperExpr:
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class BinaryExpr:
    left: expr
    op: str = ""
    right: expr
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class UnaryExpr:
    op: str = ""
    operand: expr
    prefix: bool = False
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class CallExpr:
    callee: expr
    args: list[expr] = _dc_field(default_factory=list)
    arg_names: list[str] = _dc_field(default_factory=list)
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class IndexExpr:
    obj: expr
    index: expr
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class FieldAccessExpr:
    obj: expr
    field: str = ""
    arrow: bool = False
    optional: bool = False
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class CastExpr:
    target_type: TypeExpr
    expr: expr
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class SizeofExpr:
    operand: sizeof_operand
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class TernaryExpr:
    condition: expr
    true_expr: expr
    false_expr: expr
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class AssignExpr:
    target: expr
    op: str = ""
    value: expr
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class ListLiteral:
    elements: list[expr] = _dc_field(default_factory=list)
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class MapLiteral:
    entries: list[MapEntry] = _dc_field(default_factory=list)
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class BraceInitializer:
    elements: list[expr] = _dc_field(default_factory=list)
    entries: list[Designation] = _dc_field(default_factory=list)
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class FStringLiteral:
    parts: list[fstring_part] = _dc_field(default_factory=list)
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class NewExpr:
    type: TypeExpr
    args: list[expr] = _dc_field(default_factory=list)
    arg_names: list[str] = _dc_field(default_factory=list)
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class TupleLiteral:
    elements: list[expr] = _dc_field(default_factory=list)
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class LambdaExpr:
    return_type: Optional[TypeExpr] = None
    params: list[Param] = _dc_field(default_factory=list)
    body: lambda_body
    captures: list[Capture] = _dc_field(default_factory=list)
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class SpawnExpr:
    fn: expr
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class StringConcat:
    parts: list[expr] = _dc_field(default_factory=list)
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class CommaExpr:
    elements: list[expr] = _dc_field(default_factory=list)
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class CompoundLiteral:
    target_type: TypeExpr
    initializer: expr
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class GenericTypeRef:
    type: TypeExpr
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class SizeofType:
    type: TypeExpr


@dataclass(kw_only=True)
class SizeofExprOp:
    expr: expr


@dataclass(kw_only=True)
class MapEntry:
    key: expr
    value: expr


@dataclass(kw_only=True)
class FStringText:
    text: str = ""


@dataclass(kw_only=True)
class FStringExpr:
    expression: expr


@dataclass(kw_only=True)
class LambdaBlock:
    body: Block


@dataclass(kw_only=True)
class LambdaExprBody:
    expression: expr


@dataclass(kw_only=True)
class Capture:
    name: str = ""
    type: TypeExpr


@dataclass(kw_only=True)
class Designation:
    parts: list[designator] = _dc_field(default_factory=list)


@dataclass(kw_only=True)
class FieldDesignator:
    field: str = ""
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class IndexDesignator:
    index: expr
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


@dataclass(kw_only=True)
class DocComment:
    text: str = ""
    is_module: bool = False
    target_line: int = 0
    target_col: int = 0
    line: int = _dc_field(default=0, compare=False)
    col: int = _dc_field(default=0, compare=False)


# --- Union type aliases for sum types ---

decl = Union[PreprocessorDirective, ImportDecl, ClassDecl, InterfaceDecl, FunctionDecl, StructDecl, EnumDecl, RichEnumDecl, TypedefDecl, AnnotationDecl]
import_spec = Union[LibraryGlob, LibraryModules, PackagePath, RelativePath, QuotedPath]
class_member = Union[FieldDecl, MethodDecl, PropertyDecl]
field_def = Union[FieldDef, AnonymousMember]
stmt = Union[VarDeclStmt, ReturnStmt, IfStmt, WhileStmt, DoWhileStmt, ForInStmt, CForStmt, ParallelForStmt, SwitchStmt, BreakStmt, ContinueStmt, ExprStmt, DeleteStmt, TryCatchStmt, ThrowStmt, KeepStmt, ReleaseStmt, GotoStmt, LabelStmt]
if_else = Union[ElseBlock, ElseIf]
for_init = Union[ForInitVar, ForInitExpr]
expr = Union[IntLiteral, FloatLiteral, StringLiteral, CharLiteral, BoolLiteral, NullLiteral, Identifier, SelfExpr, SuperExpr, BinaryExpr, UnaryExpr, CallExpr, IndexExpr, FieldAccessExpr, CastExpr, SizeofExpr, TernaryExpr, AssignExpr, ListLiteral, MapLiteral, BraceInitializer, FStringLiteral, NewExpr, TupleLiteral, LambdaExpr, SpawnExpr, StringConcat, CommaExpr, CompoundLiteral, GenericTypeRef]
sizeof_operand = Union[SizeofType, SizeofExprOp]
fstring_part = Union[FStringText, FStringExpr]
lambda_body = Union[LambdaBlock, LambdaExprBody]
designator = Union[FieldDesignator, IndexDesignator]


# --- Product type aliases ---
# These alias lowercase ASDL names to the PascalCase class names

program = Program
decorator = Decorator
gpu_stage = GpuStage
type_expr = TypeExpr
generic_param = GenericParam
param = Param
method_sig = MethodSig
enum_value = EnumValue
rich_enum_variant = RichEnumVariant
block = Block
case_clause = CaseClause
map_entry = MapEntry
capture = Capture
designation = Designation
doc_comment = DocComment
