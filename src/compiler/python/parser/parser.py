"""Complete stateful recursive-descent parser for the btrc language."""

from __future__ import annotations

import copy
import dataclasses
import re
from collections.abc import Sequence
from types import MappingProxyType

from src.compiler.python.syntax.ast.generated import (
    AnnotationDecl,
    AnonymousMember,
    AssignExpr,
    BinaryExpr,
    Block,
    BoolLiteral,
    BraceInitializer,
    BreakStmt,
    CallExpr,
    CaseClause,
    CastExpr,
    CForStmt,
    CharLiteral,
    ClassDecl,
    CommaExpr,
    ContinueStmt,
    Decorator,
    DeleteStmt,
    Designation,
    DocComment,
    DoWhileStmt,
    ElseBlock,
    ElseIf,
    EnumDecl,
    EnumValue,
    ExprStmt,
    FieldAccessExpr,
    FieldDecl,
    FieldDef,
    FieldDesignator,
    FloatLiteral,
    ForInitExpr,
    ForInitVar,
    ForInStmt,
    FStringExpr,
    FStringLiteral,
    FStringText,
    FunctionDecl,
    GenericParam,
    GenericTypeRef,
    GotoStmt,
    GpuStage,
    Identifier,
    IfStmt,
    ImportDecl,
    IndexDesignator,
    IndexExpr,
    InterfaceDecl,
    IntLiteral,
    KeepStmt,
    LabelStmt,
    LambdaBlock,
    LambdaExpr,
    LambdaExprBody,
    LibraryGlob,
    LibraryModules,
    ListLiteral,
    MapEntry,
    MapLiteral,
    MethodDecl,
    MethodSig,
    NewExpr,
    NullLiteral,
    PackagePath,
    ParallelForStmt,
    Param,
    PreprocessorDirective,
    Program,
    PropertyDecl,
    QuotedPath,
    RelativePath,
    ReleaseStmt,
    ReturnStmt,
    RichEnumDecl,
    RichEnumVariant,
    SelfExpr,
    SizeofExpr,
    SizeofExprOp,
    SizeofType,
    SpawnExpr,
    StringConcat,
    StringLiteral,
    StructDecl,
    SuperExpr,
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

from ..lexer.lexer import Lexer, LiteralDecoder
from ..syntax.operators import BINARY_PRECEDENCE
from ..syntax.tokens import TYPE_KEYWORDS, Token, TokenKind, TokenVocabulary

# C parameter-list refusals (docs/design/c-compatibility.md, item (a)).
VOID_PARAMETER_LIST = "A 'void' parameter must be the only one, unnamed and unqualified: write '(void)'"
GPU_STAGE_REQUIRED = "'@gpu' requires a stage: write '@gpu(compute)', '@gpu(vertex)', '@gpu(pixel)' or '@gpu(stage)'"
GPU_WORKGROUP_COMPUTE_ONLY = "only '@gpu(compute)' accepts a 'workgroup' clause"
GPU_WORKGROUP_CLAUSE = "Expected 'workgroup = [...]' in '@gpu(compute, ...)'"
GPU_WORKGROUP_EXTENTS = "'@gpu(compute)' workgroup must have one to three positive integer constants"
FIELD_ANNOTATION_PLACEMENT = "'{}' is only allowed on a struct field"
SPECIALIZE_PLACEMENT = "'@specialize' is only allowed on a scalar or enum parameter of a GPU entry point"
VERTEX_INPUT_PLACEMENT = "'@vertex_input' is only allowed on a parameter of a '@gpu(vertex)' function"
UI_CLAUSE_ERROR = "'@ui' only accepts '(blocking)'"
UI_INTERFACE_BLOCKING = "'@ui(blocking)' is not allowed on interface method signatures; write '@ui'"
BLOCKING_CATEGORIES = MappingProxyType(
    {
        "blocking_io": "blocking_io",
        "gpu_wait": "gpu_wait",
        "thread_wait": "thread_wait",
        "heavy_compute": "heavy_compute",
        "process_spawn": "process_spawn",
        "io": "blocking_io",
        "gpuWait": "gpu_wait",
        "threadWait": "thread_wait",
        "compute": "heavy_compute",
        "spawn": "process_spawn",
    }
)
BLOCKING_CATEGORY_ERROR = (
    "'@blocking' requires one of: blocking_io, gpu_wait, thread_wait, heavy_compute, process_spawn"
)
UNNAMED_PARAMETER = "Parameter name required: only a function prototype without a body may omit it"
UNNAMED_KEEP_PARAMETER = "A 'keep' parameter requires a name"
UNNAMED_DEFAULT_PARAMETER = "An unnamed parameter cannot have a default value"
# C function-pointer declarator refusals (C row 7, docs/design/c-compatibility.md).
FUNCTION_POINTER_RETURN = (
    "A function returning a function pointer needs a typedef: write 'typedef R (*Name)(...);' and return 'Name'"
)
VARIADIC_FUNCTION_POINTER = "A variadic function-pointer type is not supported until variadic definitions (C row 14)"
FUNCTION_POINTER_POINTER = (
    "A pointer to a function pointer needs a typedef: write 'typedef R (*Name)(...);' and use 'Name*'"
)
QUALIFIED_FUNCTION_POINTER = (
    "A qualified function pointer needs a typedef: write 'typedef R (*Name)(...);' and use 'const Name'"
)
ABSTRACT_FUNCTION_POINTER_ARRAY = (
    "An array of function pointers needs a name: write 'typedef R (*Name)(...);' and use 'Name[n]'"
)
FUNCTION_POINTER_ARRAY_TYPEDEF = (
    "A typedef cannot name an array of function pointers: write 'typedef R (*Name)(...);' and declare 'Name ops[n]'"
)
FUNCTION_TYPE_TYPEDEF = "A function type typedef is not supported: write 'typedef R (*Name)(...);' for the pointer"
NULLABLE_DECLARATORS = "A nullable declaration declares one variable: write one declaration per nullable variable"
VAR_DECLARATORS = "'var' declares one variable: write one 'var' declaration per variable"
FUNCTION_BESIDE_DECLARATORS = "Function '{}' must be declared on its own, not beside other declarators"
# Union member spellings (C row 9, docs/design/c-compatibility.md "r09 unions").
UNION_ARRAY_SPELLING = "Union field '{}' cannot use the 'T[] name' spelling; declare a pointer as 'T* {}'"
UNTAGGED_TYPEDEF_RECORD = (
    "An untagged {0} in a typedef needs a plain declarator to name it; add a tag (typedef {0} Name {{ ... }} *Alias;)"
)
STRUCT_ARRAY_SPELLING = (
    "Struct field '{0}' cannot use the 'T[] name' spelling; "
    "declare a flexible array member as 'T {0}[]' or a pointer as 'T* {0}'"
)


class ParseError(Exception):
    def __init__(self, message: str, line: int, col: int):
        self.line = line
        self.col = col
        super().__init__(f"{message} at {line}:{col}")


class DirectivePlacementError(ParseError):
    """A preprocessor directive anywhere but at file scope (B1)."""

    _NAME = re.compile(r"#[ \t\f\v]*([A-Za-z_][A-Za-z0-9_]*)?")

    @classmethod
    def at(cls, token: Token) -> DirectivePlacementError:
        match = cls._NAME.match(token.value)
        name = (match.group(1) or "") if match is not None else ""
        return cls(f"Preprocessor directive '#{name}' must be at file scope", token.line, token.col)


@dataclasses.dataclass
class RecordParseContext:
    """A typedef's record name may follow its body; retain the first refusal until then."""

    keyword: str
    diagnostic: tuple[str, int, int] | None = None


@dataclasses.dataclass
class AnnotationBundle:
    """Collected annotations preceding a declaration, member, or variable."""

    gpu: GpuStage | None = None
    is_realtime: bool = False
    dsp_mode: str = ""
    is_ui: bool = False
    ui_blocking: bool = False
    ui_effect: str = ""
    is_nothrow: bool = False
    is_noalloc: bool = False
    is_alloc_arena: bool = False
    requires_clauses: list = dataclasses.field(default_factory=list)
    ensures_clauses: list = dataclasses.field(default_factory=list)
    must_close: bool = False
    must_close_methods: str = ""
    is_aspect: bool = False
    is_state: bool = False
    has_effect_decl: bool = False
    effect_forbids: list[str] = dataclasses.field(default_factory=list)
    effect_requires_caller: list[str] = dataclasses.field(default_factory=list)
    decorators: list[Decorator] = dataclasses.field(default_factory=list)

    def has_function_annotations(self) -> bool:
        return (
            self.gpu is not None
            or self.is_realtime
            or bool(self.dsp_mode)
            or self.is_ui
            or bool(self.ui_effect)
            or self.is_nothrow
            or self.is_noalloc
            or self.is_alloc_arena
            or bool(self.requires_clauses)
            or bool(self.ensures_clauses)
        )

    def has_non_class_annotations(self) -> bool:
        return (
            self.gpu is not None
            or self.is_realtime
            or self.dsp_mode in {"elementwise", "per_track"}
            or self.ui_blocking
            or bool(self.ui_effect)
            or self.is_nothrow
            or self.is_noalloc
            or self.is_alloc_arena
            or bool(self.requires_clauses)
            or bool(self.ensures_clauses)
        )

    def first_function_annotation_name(self) -> str:
        if self.gpu is not None:
            return "@gpu"
        if self.is_realtime:
            return "@realtime"
        if self.dsp_mode:
            return "@dsp" if self.dsp_mode == "graph" else f"@dsp({self.dsp_mode})"
        if self.is_ui:
            return "@ui"
        if self.ui_effect:
            return "@blocking"
        if self.is_nothrow:
            return "@nothrow"
        if self.is_noalloc:
            return "@noalloc"
        if self.is_alloc_arena:
            return "@alloc"
        if self.requires_clauses:
            return "@requires"
        if self.ensures_clauses:
            return "@ensures"
        return ""


class Parser:
    """Own one complete recursive-descent parse invocation."""

    def __init__(self, tokens: list[Token], doc_comments: Sequence[Token] = ()):
        # ``doc_comments`` is the lexer's side list (``Lexer.doc_comments``).
        # A parse without it yields a program with no documentation.
        self.tokens = tokens
        self.pos = 0
        self._doc_comments = tuple(doc_comments)
        self._doc_cursor = 0
        self._group_arrows: dict[int, bool] = {}
        self._groups_with_comma: set[int] = set()
        self._stop_at_gt: bool = False
        self._doc_targets: dict[int, tuple[int, int]] = {}
        # Parameters annotated '@vertex_input' that no '@gpu(vertex)'
        # declaration has claimed yet.
        self._annotated_gpu_params: list[Param] = []

    def parse(self):
        decls = []
        while not self._at_end():
            try:
                doc = self._doc_before()
                items = self._parse_top_level_items()
                self._document(doc, items)
                decls.extend(items)
            except ParseError as error:
                # A directive the parser met anywhere but at an item start is
                # out of place, whatever the item's own error would say (B1).
                current = self._peek()
                if current.type == TokenKind.PREPROCESSOR and not isinstance(error, DirectivePlacementError):
                    raise DirectivePlacementError.at(current) from error
                raise
            if self._annotated_gpu_params:
                stray = self._annotated_gpu_params[0]
                raise ParseError(
                    SPECIALIZE_PLACEMENT if stray.specialize else VERTEX_INPUT_PLACEMENT, stray.line, stray.col
                )
        return Program(declarations=decls, doc_comments=self._resolved_doc_comments())

    # ---- Documentation comments (docs/design/doc-comments.md) ----

    def _doc_before(self) -> int:
        """The index of the ``///`` block written directly before the current token, or -1.

        Every block before the current token leaves the queue; one separated
        from it by another token documents nothing.
        """
        start = self._peek()
        previous = self.tokens[self.pos - 1] if self.pos > 0 else None
        found = -1
        while self._doc_cursor < len(self._doc_comments):
            block = self._doc_comments[self._doc_cursor]
            if (block.line, block.col) >= (start.line, start.col):
                break
            follows_previous = previous is None or (previous.line, previous.col) < (block.line, block.col)
            if block.type is TokenKind.DOC_COMMENT and follows_previous:
                found = self._doc_cursor
            self._doc_cursor += 1
        return found

    def _document(self, doc: int, declarations: list) -> None:
        """Give block ``doc`` to the first of the declarations one item produced."""
        if doc < 0 or not declarations:
            return
        first = declarations[0]
        if isinstance(first, (PreprocessorDirective, ImportDecl)):
            return
        self._doc_targets[doc] = (first.line, first.col)

    def _resolved_doc_comments(self) -> list[DocComment]:
        resolved = []
        for index, block in enumerate(self._doc_comments):
            target_line, target_col = self._doc_targets.get(index, (0, 0))
            resolved.append(
                DocComment(
                    text=block.value,
                    is_module=block.type is TokenKind.MODULE_DOC_COMMENT,
                    target_line=target_line,
                    target_col=target_col,
                    line=block.line,
                    col=block.col,
                )
            )
        return resolved

    # ---- Token helpers ----

    def _peek(self, offset: int = 0) -> Token:
        pos = self.pos + offset
        if pos < len(self.tokens):
            return self.tokens[pos]
        return self.tokens[-1]  # EOF

    def _advance(self) -> Token:
        tok = self.tokens[self.pos]
        if tok.type == TokenKind.PREPROCESSOR:
            raise DirectivePlacementError.at(tok)
        self.pos += 1
        return tok

    def _member_name(self) -> Token:
        token = self._peek()
        if token.type == TokenKind.IDENT or TokenVocabulary.canonical().keywords.get(token.value) == token.type:
            return self._advance()
        return self._expect(TokenKind.IDENT, "field name")

    def _at_end(self) -> bool:
        return self._peek().type == TokenKind.EOF

    def _check(self, *types: TokenKind) -> bool:
        return self._peek().type in types

    def _match(self, *types: TokenKind) -> Token | None:
        if self._peek().type in types:
            return self._advance()
        return None

    def _expect(self, token_type: TokenKind, msg: str = "") -> Token:
        tok = self._peek()
        if tok.type == token_type:
            if token_type == TokenKind.IDENT:
                self._refuse_deferred_c_specifier(tok)
            return self._advance()
        if token_type == TokenKind.IDENT and self._is_reserved_name(self.pos):
            raise ParseError(f"'{tok.value}' is a reserved word and cannot be used as a name", tok.line, tok.col)
        expected = msg or token_type.name
        raise ParseError(f"Expected {expected}, got {tok.type.name} '{tok.value}'", tok.line, tok.col)

    def _is_reserved_name(self, position: int) -> bool:
        """Whether a grammar keyword sits where a declarator name belongs."""
        token = self.tokens[position] if position < len(self.tokens) else self.tokens[-1]
        if TokenVocabulary.canonical().keywords.get(token.value) != token.type:
            return False
        return self._token_kind_at(position + 1) in self._DECLARATOR_NAME_FOLLOWERS

    def _refuse_deferred_c_specifier(self, token: Token) -> None:
        if (
            token.type == TokenKind.AUTO
            and self._peek(1).type == TokenKind.IDENT
            and self._peek(2).type == TokenKind.EQ
        ):
            raise ParseError(
                "'auto' is C11's storage class, not type inference; write 'var x = ...' or give a type",
                token.line,
                token.col,
            )
        if token.type == TokenKind.IDENT and token.value in self._DEFERRED_C_SPECIFIERS:
            raise ParseError(self._DEFERRED_C_SPECIFIERS[token.value], token.line, token.col)

    def _error(self, msg: str) -> ParseError:
        tok = self._peek()
        return ParseError(msg, tok.line, tok.col)

    def _parse_arg_list(self) -> tuple[list, list[str]]:
        """Parse call/constructor arguments plus optional names.

        `foo(a, b = 1)` records args as [a, 1] and arg_names as ["", "b"].
        Parenthesized assignment expressions still work as positional args:
        `foo((b = 1))`.
        """
        args = []
        arg_names = []
        if self._check(TokenKind.RPAREN):
            return args, arg_names

        while True:
            name = ""
            if self._check(TokenKind.IDENT) and self._peek(1).type == TokenKind.EQ:
                name = self._advance().value
                self._advance()
            args.append(self._parse_expr())
            arg_names.append(name)
            if not self._match(TokenKind.COMMA):
                break
        return args, arg_names

    # ---- Helpers for >> splitting in generic context ----

    def _expect_gt(self) -> Token:
        """Expect a '>' — handles splitting '>>' and '>>=' tokens."""
        tok = self._peek()
        if tok.type == TokenKind.GT:
            return self._advance()
        if tok.type == TokenKind.GT_GT:
            self._advance()
            synthetic = Token(TokenKind.GT, ">", tok.line, tok.col + 1)
            self.tokens.insert(self.pos, synthetic)
            return Token(TokenKind.GT, ">", tok.line, tok.col)
        if tok.type == TokenKind.GT_EQ:
            self._advance()
            synthetic = Token(TokenKind.EQ, "=", tok.line, tok.col + 1)
            self.tokens.insert(self.pos, synthetic)
            return Token(TokenKind.GT, ">", tok.line, tok.col)
        if tok.type == TokenKind.GT_GT_EQ:
            self._advance()
            synthetic = Token(TokenKind.GT_EQ, ">=", tok.line, tok.col + 1)
            self.tokens.insert(self.pos, synthetic)
            return Token(TokenKind.GT, ">", tok.line, tok.col)
        raise ParseError(f"Expected '>', got {tok.type.name} '{tok.value}'", tok.line, tok.col)

    # ---- Type-expression lookahead ----

    _QUALIFIERS = frozenset(
        {
            TokenKind.CONST,
            TokenKind.STATIC,
            TokenKind.EXTERN,
            TokenKind.AUTO,
            TokenKind.REGISTER,
            TokenKind.VOLATILE,
        }
    )
    _SIMPLE_BASES = frozenset(
        {
            TokenKind.VOID,
            TokenKind.INT,
            TokenKind.FLOAT,
            TokenKind.DOUBLE,
            TokenKind.CHAR,
            TokenKind.BOOL,
            TokenKind.STRING,
            TokenKind.IDENT,
        }
    )
    # A keyword followed by one of these was written as a declarator name.
    _DECLARATOR_NAME_FOLLOWERS = frozenset(
        {
            TokenKind.EQ,
            TokenKind.SEMICOLON,
            TokenKind.LBRACKET,
            TokenKind.COMMA,
            TokenKind.RPAREN,
            TokenKind.LPAREN,
        }
    )
    # C11 type specifiers btrc defers (C row 24). They lex as identifiers, so
    # each is refused where a type, name or expression would begin.
    _DEFERRED_C_SPECIFIERS = MappingProxyType(
        {
            "_Atomic": "C11 '_Atomic' is not supported; use btrc's Atomic<T> for atomic storage",
            "_Complex": "C11 '_Complex' is not supported; btrc has no complex types",
        }
    )
    _GENERIC_FOLLOWS = frozenset(
        {
            TokenKind.IDENT,
            TokenKind.STAR,
            TokenKind.LPAREN,
            TokenKind.RPAREN,
            TokenKind.LBRACKET,
            TokenKind.RBRACKET,
            TokenKind.COMMA,
            TokenKind.GT,
            TokenKind.GT_GT,
            TokenKind.SEMICOLON,
            TokenKind.LBRACE,
            TokenKind.EQ,
            TokenKind.QUESTION,
            TokenKind.DOT,
            TokenKind.IMPLEMENTS,
            TokenKind.FUNCTION,
            TokenKind.EOF,
        }
    )

    def _token_kind_at(self, position: int) -> TokenKind:
        if position < len(self.tokens):
            return self.tokens[position].type
        return TokenKind.EOF

    def _scan_angle_group(self, position: int) -> int | None:
        """Return the position after a balanced ``<...>`` group."""

        if self._token_kind_at(position) != TokenKind.LT:
            return None
        depth = 1
        position += 1
        paren_depth = 0
        while position < len(self.tokens):
            token_kind = self._token_kind_at(position)
            if token_kind == TokenKind.LPAREN:
                paren_depth += 1
            elif token_kind == TokenKind.RPAREN:
                if paren_depth == 0:
                    return None
                paren_depth -= 1
            elif paren_depth == 0 and token_kind == TokenKind.LT:
                depth += 1
            elif paren_depth == 0 and token_kind == TokenKind.GT:
                depth -= 1
            elif paren_depth == 0 and token_kind == TokenKind.GT_GT:
                depth -= 2
            elif token_kind in (
                TokenKind.SEMICOLON,
                TokenKind.LBRACE,
                TokenKind.RBRACE,
                TokenKind.EOF,
            ):
                return None
            position += 1
            if paren_depth == 0 and depth <= 0:
                return position
        return None

    def _scan_generic_start(self, position: int) -> bool:
        """Whether the ``<`` at *position* is a generic argument list."""

        end = self._scan_angle_group(position)
        return end is not None and self._token_kind_at(end) in self._GENERIC_FOLLOWS

    def _is_generic_type_ref_start(self, position: int) -> bool:
        """Whether the ``<`` at *position* opens a specialized class qualifier before ``.``."""

        end = self._scan_angle_group(position)
        return end is not None and self._token_kind_at(end) == TokenKind.DOT

    def _scan_integer_base(self, position: int) -> int | None:
        token_kind = self._token_kind_at(position)
        if token_kind in (TokenKind.UNSIGNED, TokenKind.SIGNED):
            position += 1
            token_kind = self._token_kind_at(position)
            if token_kind in (TokenKind.INT, TokenKind.CHAR):
                return position + 1
            if token_kind == TokenKind.SHORT:
                position += 1
                return position + 1 if self._token_kind_at(position) == TokenKind.INT else position
            if token_kind == TokenKind.LONG:
                position += 1
                if self._token_kind_at(position) == TokenKind.LONG:
                    position += 1
                return position + 1 if self._token_kind_at(position) == TokenKind.INT else position
            return position
        if token_kind == TokenKind.SHORT:
            position += 1
            return position + 1 if self._token_kind_at(position) == TokenKind.INT else position
        if token_kind == TokenKind.LONG:
            position += 1
            if self._token_kind_at(position) == TokenKind.DOUBLE:
                return position + 1
            if self._token_kind_at(position) == TokenKind.LONG:
                position += 1
            return position + 1 if self._token_kind_at(position) == TokenKind.INT else position
        return None

    def _scan_tuple_type(self, position: int) -> int | None:
        if self._token_kind_at(position) != TokenKind.LPAREN:
            return None
        self._inspect_group(position)
        if id(self.tokens[position]) not in self._groups_with_comma:
            return None
        position = self._scan_type_expr(position + 1)
        if position is None or self._token_kind_at(position) != TokenKind.COMMA:
            return None
        while self._token_kind_at(position) == TokenKind.COMMA:
            position = self._scan_type_expr(position + 1)
            if position is None:
                return None
        if self._token_kind_at(position) != TokenKind.RPAREN:
            return None
        return position + 1

    def _scan_type_expr(self, position: int) -> int | None:
        """Return the first token after a type expression, or ``None``.

        This recognizer shares the parser's token stream and never produces AST
        nodes. Declaration, cast, lambda, and generic disambiguation therefore
        use one bounded lookahead owned by the stateful parser.
        """

        while self._token_kind_at(position) in self._QUALIFIERS:
            position += 1

        base_end = self._scan_integer_base(position)
        if base_end is not None:
            position = base_end
        elif self._token_kind_at(position) in (TokenKind.STRUCT, TokenKind.ENUM, TokenKind.UNION):
            if self._token_kind_at(position + 1) != TokenKind.IDENT:
                return None
            position += 2
        elif self._token_kind_at(position) in self._SIMPLE_BASES:
            position += 1
        elif self._token_kind_at(position) == TokenKind.LPAREN:
            tuple_end = self._scan_tuple_type(position)
            if tuple_end is None:
                return None
            position = tuple_end
        else:
            return None

        if self._token_kind_at(position) == TokenKind.LT and self._scan_generic_start(position):
            position = self._scan_angle_group(position)
            assert position is not None
        if (
            self._token_kind_at(position) == TokenKind.LBRACKET
            and self._token_kind_at(position + 1) == TokenKind.RBRACKET
        ):
            position += 2
        while self._token_kind_at(position) == TokenKind.STAR:
            position += 1
        if self._token_kind_at(position) == TokenKind.QUESTION:
            position += 1
        return position

    def _is_type_start(self, tok) -> bool:
        """Check if a token could start a type expression."""
        if tok.type == TokenKind.VAR:
            return True
        if tok.type in TYPE_KEYWORDS:
            return True
        if tok.type == TokenKind.IDENT:
            return True
        return tok.type == TokenKind.LPAREN and self._scan_tuple_type(self.pos) is not None

    def _parse_type_expr(self) -> TypeExpr:
        tok = self._peek()
        self._refuse_deferred_c_specifier(tok)
        line, col = tok.line, tok.col

        # Read declaration specifiers before the base type.
        has_const = False
        has_static = False
        has_extern = False
        has_volatile = False
        has_auto = False
        has_register = False
        while self._peek().type in self._QUALIFIERS:
            qt = self._peek().type
            if qt == TokenKind.CONST:
                has_const = True
            elif qt == TokenKind.STATIC:
                has_static = True
            elif qt == TokenKind.EXTERN:
                has_extern = True
            elif qt == TokenKind.VOLATILE:
                has_volatile = True
            elif qt == TokenKind.AUTO:
                if has_auto:
                    raise self._error("Duplicate storage class 'auto'")
                has_auto = True
            elif qt == TokenKind.REGISTER:
                if has_register:
                    raise self._error("Duplicate storage class 'register'")
                has_register = True
            self._advance()

        generic_args = []
        if self._check(TokenKind.UNSIGNED, TokenKind.SIGNED, TokenKind.LONG, TokenKind.SHORT):
            base = self._parse_integer_base_type()
        elif self._check(TokenKind.STRUCT):
            self._advance()
            base = "struct " + self._expect(TokenKind.IDENT, "struct name").value
        elif self._check(TokenKind.ENUM):
            self._advance()
            base = "enum " + self._expect(TokenKind.IDENT, "enum name").value
        elif self._check(TokenKind.UNION):
            self._advance()
            base = "union " + self._expect(TokenKind.IDENT, "union name").value
        elif self._check(TokenKind.LPAREN):
            base = "Tuple"
            generic_args = self._parse_tuple_type_args()
        else:
            self._refuse_deferred_c_specifier(self._peek())
            base_tok = self._advance()
            base = base_tok.value

        # CFunction is the public, exact C-callback spelling. RealtimeFunction
        # has the same one-word C representation but retains a distinct
        # semantic base so only statically proven @realtime roots can create it.
        if base == "CFunction":
            base = "__fn_ptr"
        elif base == "RealtimeFunction":
            base = "__realtime_fn_ptr"
        elif base == "_Bool":
            # C11's spelling of the boolean type (D20); int-to-bool stays refused.
            base = "bool"

        # Generic arguments
        if self._check(TokenKind.LT) and self._is_generic_start():
            self._advance()
            generic_args.append(self._parse_generic_arg())
            while self._match(TokenKind.COMMA):
                generic_args.append(self._parse_generic_arg())
            self._expect_gt()
        # ReadOnlySpan<T> is the spelling of Span<const T>: one borrowed view
        # type, so every span rule applies to both spellings.
        if base == "ReadOnlySpan" and len(generic_args) == 1:
            base = "Span"
            generic_args[0].is_const = True

        # Array suffix []
        is_array = False
        if self._check(TokenKind.LBRACKET) and self._peek(1).type == TokenKind.RBRACKET:
            self._advance()
            self._advance()
            is_array = True

        # Pointer
        pointer_depth = 0
        while self._match(TokenKind.STAR):
            pointer_depth += 1

        # Nullable: T? is sugar for T* (adds one pointer level)
        is_nullable = False
        if self._match(TokenKind.QUESTION):
            pointer_depth += 1
            is_nullable = True

        return TypeExpr(
            base=base,
            generic_args=generic_args,
            pointer_depth=pointer_depth,
            is_array=is_array,
            is_const=has_const,
            is_nullable=is_nullable,
            is_static=has_static,
            is_extern=has_extern,
            is_volatile=has_volatile,
            is_auto=has_auto,
            is_register=has_register,
            line=line,
            col=col,
        )

    def _parse_integer_base_type(self) -> str:
        """Parse one of btrc's C-compatible integer type spellings."""
        parts = [self._advance().value]
        first = parts[0]
        if first in ("signed", "unsigned"):
            if self._check(TokenKind.INT, TokenKind.CHAR):
                parts.append(self._advance().value)
            elif self._check(TokenKind.SHORT):
                parts.append(self._advance().value)
                if self._check(TokenKind.INT):
                    parts.append(self._advance().value)
            elif self._check(TokenKind.LONG):
                parts.append(self._advance().value)
                if self._check(TokenKind.LONG):
                    parts.append(self._advance().value)
                if self._check(TokenKind.INT):
                    parts.append(self._advance().value)
        elif first == "short":
            if self._check(TokenKind.INT):
                parts.append(self._advance().value)
        else:  # long, long int, long long [int], or long double
            if self._check(TokenKind.LONG):
                parts.append(self._advance().value)
                if self._check(TokenKind.INT):
                    parts.append(self._advance().value)
            elif self._check(TokenKind.INT, TokenKind.DOUBLE):
                parts.append(self._advance().value)
        return " ".join(parts)

    def _is_tuple_type_start(self) -> bool:
        """Check if ( starts a tuple type like (int, int)."""
        return self._scan_tuple_type(self.pos) is not None

    def _parse_tuple_type_args(self) -> list[TypeExpr]:
        """Parse tuple type: (type, type, ...)"""
        self._expect(TokenKind.LPAREN)
        types = [self._parse_type_expr()]
        self._expect(TokenKind.COMMA)
        types.append(self._parse_type_expr())
        while self._match(TokenKind.COMMA):
            types.append(self._parse_type_expr())
        self._expect(TokenKind.RPAREN)
        return types

    def _is_generic_start(self) -> bool:
        """Look ahead to determine if '<' starts generic args or is a comparison."""
        return self._scan_generic_start(self.pos)

    def _parse_declarator_array_suffix(self, type_expr: TypeExpr) -> None:
        """Parse the one array dimension representable by ``TypeExpr``."""
        if not self._check(TokenKind.LBRACKET):
            return
        if type_expr.is_array:
            raise self._error("Multi-dimensional arrays require an AST/IR representation for every dimension")
        self._advance()
        if self._check(TokenKind.RBRACKET):
            self._advance()
        else:
            type_expr.array_size = self._parse_expr()
            self._expect(TokenKind.RBRACKET)
        type_expr.is_array = True
        if type_expr.is_nullable:
            type_expr.nullable_outer_depth += 1
        if self._check(TokenKind.LBRACKET):
            raise self._error("Multi-dimensional arrays require an AST/IR representation for every dimension")

    def _parse_declarator_name(self, type_expr: TypeExpr, what: str) -> tuple[Token, TypeExpr]:
        """Parse a declarator after its specifier: a name with an optional
        array suffix, or a named function-pointer declarator."""
        if self._is_function_pointer_declarator(self.pos):
            name_tok, type_expr = self._parse_function_pointer_declarator(type_expr, name=True)
            assert name_tok is not None
            return name_tok, type_expr
        name_tok = self._expect(TokenKind.IDENT, what)
        self._parse_declarator_array_suffix(type_expr)
        return name_tok, type_expr

    # ---- Function-pointer declarators (C row 7) ----

    def _is_function_pointer_declarator(self, position: int) -> bool:
        return self._token_kind_at(position) == TokenKind.LPAREN and self._token_kind_at(position + 1) == TokenKind.STAR

    def _scan_group(self, position: int) -> int | None:
        """Return the position after the balanced bracket group at ``position``."""
        depth = 0
        while position < len(self.tokens):
            token_kind = self._token_kind_at(position)
            if token_kind in (TokenKind.LPAREN, TokenKind.LBRACKET, TokenKind.LBRACE):
                depth += 1
            elif token_kind in (TokenKind.RPAREN, TokenKind.RBRACKET, TokenKind.RBRACE):
                depth -= 1
                if depth == 0:
                    return position + 1
            elif token_kind == TokenKind.EOF:
                return None
            position += 1
        return None

    def _scan_function_pointer_declarator(self, position: int, *, name: bool) -> int | None:
        """Return the token after ``(*name[n])(...)``, or ``None``.

        ``name`` says whether the declarator names something or is abstract
        (``(*)(...)`` in a cast or ``sizeof``). The shapes refused with a
        targeted diagnostic, a function returning a function pointer
        (``(*get(void))(int)``), scan too, so the parser reaches the refusal.
        """
        if not self._is_function_pointer_declarator(position):
            return None
        position += 1
        while self._token_kind_at(position) in (TokenKind.STAR, TokenKind.CONST, TokenKind.VOLATILE):
            position += 1
        if (self._token_kind_at(position) == TokenKind.IDENT) != name:
            return None
        if name:
            position += 1
        while self._token_kind_at(position) in (TokenKind.LBRACKET, TokenKind.LPAREN):
            position = self._scan_group(position)
            if position is None:
                return None
        if self._token_kind_at(position) != TokenKind.RPAREN or self._token_kind_at(position + 1) != TokenKind.LPAREN:
            return None
        return self._scan_group(position + 1)

    def _scan_abstract_type(self, position: int) -> int | None:
        """Scan a cast or ``sizeof`` type: a type expression, optionally
        followed by an abstract function-pointer declarator."""
        type_end = self._scan_type_expr(position)
        if type_end is not None and self._is_function_pointer_declarator(type_end):
            return self._scan_function_pointer_declarator(type_end, name=False)
        return type_end

    def _parse_abstract_type(self) -> TypeExpr:
        type_expr = self._parse_type_expr()
        if self._is_function_pointer_declarator(self.pos):
            _, type_expr = self._parse_function_pointer_declarator(type_expr, name=False)
        return type_expr

    def _parse_function_pointer_declarator(
        self, result: TypeExpr, *, name: bool | None, array_suffix: bool = True
    ) -> tuple[Token | None, TypeExpr]:
        """Parse ``(*name[n])(params)`` after its result type.

        It is C's spelling of ``CFunction<result, params...>``, so it builds
        that ``TypeExpr``; the array suffix applies to the pointer. ``name`` is
        ``True`` where a name is required, ``False`` for an abstract
        declarator, ``None`` for a parameter, where either is allowed. Storage
        classes move from the result to the declared pointer. A pointer to a
        function pointer and a qualified function pointer are refused: a
        typedef spells both, and a typedef passes ``array_suffix`` false
        because its alias cannot name an array.
        """
        self._expect(TokenKind.LPAREN)
        self._expect(TokenKind.STAR)
        if self._check(TokenKind.STAR):
            raise self._error(FUNCTION_POINTER_POINTER)
        if self._check(TokenKind.CONST, TokenKind.VOLATILE):
            raise self._error(QUALIFIED_FUNCTION_POINTER)
        name_tok = None
        if name is True or (name is None and self._check(TokenKind.IDENT)):
            name_tok = self._expect(TokenKind.IDENT)
        function_type = TypeExpr(
            base="__fn_ptr",
            generic_args=[result],
            is_static=result.is_static,
            is_extern=result.is_extern,
            is_register=result.is_register,
            is_auto=result.is_auto,
            line=result.line,
            col=result.col,
        )
        result.is_static = False
        result.is_extern = False
        result.is_register = False
        result.is_auto = False
        if self._check(TokenKind.LPAREN):
            raise self._error(FUNCTION_POINTER_RETURN)
        if name_tok is None and self._check(TokenKind.LBRACKET):
            raise self._error(ABSTRACT_FUNCTION_POINTER_ARRAY)
        if not array_suffix and self._check(TokenKind.LBRACKET):
            raise self._error(FUNCTION_POINTER_ARRAY_TYPEDEF)
        self._parse_declarator_array_suffix(function_type)
        self._expect(TokenKind.RPAREN)
        function_type.generic_args.extend(self._parse_function_pointer_params())
        return name_tok, function_type

    def _parse_function_pointer_params(self) -> list[TypeExpr]:
        """Parse a pointee's parameter-type list; names are documentation only."""
        self._expect(TokenKind.LPAREN)
        params: list[TypeExpr] = []
        if self._check(TokenKind.VOID) and self._peek(1).type == TokenKind.RPAREN:
            self._advance()
        while not self._check(TokenKind.RPAREN) or params:
            if self._check(TokenKind.DOT):
                raise self._error(VARIADIC_FUNCTION_POINTER)
            tok = self._peek()
            param = self._parse_type_expr()
            if self._is_function_pointer_declarator(self.pos):
                _, param = self._parse_function_pointer_declarator(param, name=None)
            else:
                if self._is_plain_void(param):
                    raise ParseError(VOID_PARAMETER_LIST, tok.line, tok.col)
                if self._check(TokenKind.IDENT):
                    self._expect(TokenKind.IDENT)
                self._parse_declarator_array_suffix(param)
                if param.is_array:
                    # C11 6.7.6.3p7: an array parameter is a pointer.
                    param.is_array = False
                    param.array_size = None
                    param.pointer_depth += 1
            params.append(param)
            if not self._match(TokenKind.COMMA):
                break
        self._expect(TokenKind.RPAREN)
        return params

    @staticmethod
    def _is_plain_void(type_expr: TypeExpr) -> bool:
        """A ``void`` parameter type; ``void (*f)(...)`` is a function pointer's result."""
        return type_expr.base == "void" and type_expr.pointer_depth == 0 and not type_expr.generic_args

    def _is_function_pointer_declaration(self, declarator: int, *, allow_comma_expr: bool = False) -> bool:
        """Decide a statement ``T (*name)(...)`` per D20.

        The rule is syntactic, so every parse of a file agrees, whatever
        else was parsed with it. It declares when ``T`` is not a bare
        identifier (a built-in or qualified type), an initializer follows
        (a call result is never assignable), or another declarator follows
        outside a C-``for`` header. A bare identifier head with ``;`` declares
        when the parenthesized list is unmistakably a parameter-type list;
        otherwise the statement parses as an expression and semantic analysis
        disambiguates it against in-scope type names.
        """
        end = self._scan_function_pointer_declarator(declarator, name=True)
        if end is None:
            return False
        if self._token_kind_at(end) == TokenKind.EQ:
            return True
        if self._token_kind_at(end) == TokenKind.COMMA and not allow_comma_expr:
            return True
        if self._token_kind_at(end) not in (TokenKind.SEMICOLON, TokenKind.COMMA):
            return False
        if not self._is_bare_type_name(self.pos, declarator):
            return True
        params = self._scan_group(declarator)
        assert params is not None
        return self._is_parameter_type_list(params)

    def _is_bare_type_name(self, start: int, end: int) -> bool:
        """Whether ``start:end`` is an identifier with only ``*`` after it,
        a type spelling that an expression could also have."""
        if self._token_kind_at(start) != TokenKind.IDENT:
            return False
        return all(self._token_kind_at(position) == TokenKind.STAR for position in range(start + 1, end))

    def _is_parameter_type_list(self, position: int) -> bool:
        """Whether the ``(...)`` at ``position`` can only be a parameter-type list.

        ``(void)`` qualifies, as does a list with an element an expression
        cannot spell: a built-in or qualified type, generic arguments, a
        trailing ``*``/``[]``, an abstract ``(*)``, or an identifier followed
        by a name.
        """
        if (
            self._token_kind_at(position + 1) == TokenKind.VOID
            and self._token_kind_at(position + 2) == TokenKind.RPAREN
        ):
            return True
        position += 1
        while self._token_kind_at(position) not in (TokenKind.RPAREN, TokenKind.EOF):
            type_end = self._scan_type_expr(position)
            if type_end is None:
                return False
            if not self._is_bare_type_name(position, type_end):
                return True
            if type_end > position + 1 and self._token_kind_at(type_end) in (TokenKind.COMMA, TokenKind.RPAREN):
                return True
            if (
                self._token_kind_at(type_end) == TokenKind.LBRACKET
                and self._token_kind_at(type_end + 1) == TokenKind.RBRACKET
            ):
                return True
            if self._is_function_pointer_declarator(type_end) and self._token_kind_at(type_end + 2) == TokenKind.RPAREN:
                return True
            if type_end == position + 1 and self._token_kind_at(type_end) == TokenKind.IDENT:
                return True
            position = self._scan_list_element_end(type_end)
            if self._token_kind_at(position) == TokenKind.COMMA:
                position += 1
        return False

    def _scan_list_element_end(self, position: int) -> int:
        """Return the position of the ``,`` or ``)`` that ends a list element."""
        while self._token_kind_at(position) not in (TokenKind.COMMA, TokenKind.RPAREN, TokenKind.EOF):
            if self._token_kind_at(position) in (TokenKind.LPAREN, TokenKind.LBRACKET, TokenKind.LBRACE):
                group_end = self._scan_group(position)
                if group_end is None:
                    return len(self.tokens)
                position = group_end
            else:
                position += 1
        return position

    def _parse_declarators(
        self,
        type_expr: TypeExpr,
        name_tok: Token,
        start: Token,
        *,
        specifier: TypeExpr,
        initializers: bool = True,
        array_suffixes: bool = True,
        function_pointer_array_suffixes: bool = True,
    ) -> list[VarDeclStmt]:
        """Parse a declaration's declarators, the first one's name and suffix already read.

        ``type_expr`` is the first declarator's type: the specifier plus its
        ``*``s and array suffix, or its function-pointer type. ``specifier``
        (``_declarator_specifier``) is the type before any declarator, keeping
        btrc's ``T[]`` spelling, which belongs to it. Each later declarator
        binds its own ``*``s, array suffix or function-pointer declarator, and
        initializer to a deep copy of the specifier (C11 6.7.6, PLAN.md D20),
        so ``int *p, v;`` makes ``v`` an ``int`` and ``int v, (*f)(int);``
        makes ``f`` a ``CFunction<int, int>``. Initializers parse in source order. The
        declarators come back as ``VarDeclStmt`` records for the caller to
        splice; field, member and typedef callers re-shape them.
        """
        initializer = self._parse_expr() if initializers and self._match(TokenKind.EQ) else None
        declarators = [
            VarDeclStmt(
                type=type_expr,
                name=name_tok.value,
                initializer=initializer,
                line=start.line,
                col=start.col,
                name_line=name_tok.line,
                name_col=name_tok.col,
            )
        ]
        if not self._check(TokenKind.COMMA):
            return declarators
        if type_expr.is_nullable or specifier.is_nullable:
            raise self._error(NULLABLE_DECLARATORS)
        while self._match(TokenKind.COMMA):
            declarator_start = self._peek()
            declarator_type = copy.deepcopy(specifier)
            while self._match(TokenKind.STAR):
                declarator_type.pointer_depth += 1
            if self._is_function_pointer_declarator(self.pos):
                function_name, declarator_type = self._parse_function_pointer_declarator(
                    declarator_type, name=True, array_suffix=array_suffixes and function_pointer_array_suffixes
                )
                assert function_name is not None
                declarator_name = function_name
            else:
                declarator_name = self._expect(TokenKind.IDENT, "declarator name")
                if self._check(TokenKind.LPAREN):
                    raise ParseError(
                        FUNCTION_BESIDE_DECLARATORS.format(declarator_name.value),
                        declarator_name.line,
                        declarator_name.col,
                    )
                if array_suffixes:
                    self._parse_declarator_array_suffix(declarator_type)
            initializer = self._parse_expr() if initializers and self._match(TokenKind.EQ) else None
            declarators.append(
                VarDeclStmt(
                    type=declarator_type,
                    name=declarator_name.value,
                    initializer=initializer,
                    line=declarator_start.line,
                    col=declarator_start.col,
                    name_line=declarator_name.line,
                    name_col=declarator_name.col,
                )
            )
        return declarators

    @staticmethod
    def _declarator_specifier(type_expr: TypeExpr) -> TypeExpr:
        """The type every declarator of a declaration starts from: ``type_expr``
        as parsed before its first declarator, without the ``*``s that bind to
        that declarator. A copy, so the first declarator may reshape its own."""
        return dataclasses.replace(
            type_expr,
            pointer_depth=0,
            array_size=None,
            elements=[],
            nullable_outer_depth=0,
            array_pointer_depth=0,
        )

    def _refuse_var_declarators(self) -> None:
        """``var`` infers one variable's type from its one initializer."""
        if self._check(TokenKind.COMMA):
            raise self._error(VAR_DECLARATORS)

    # ---- Parameters ----

    def _parse_param_list(self, *, allow_unnamed: bool = False) -> list[Param]:
        """Parse a parameter list; `(void)` is C's spelling of an empty one.

        Only a body-less function prototype may omit parameter names (C11
        6.9.1p5): its caller passes ``allow_unnamed`` and refuses a body that
        follows an unnamed parameter. A single bare identifier ``(V)`` is
        deferred to semantic analysis so ``typedef void V;`` resolves as
        ``(void)`` per C11 6.7.6.3p10.
        """
        params = []
        if self._check(TokenKind.RPAREN):
            return params
        if self._check(TokenKind.VOID) and self._peek(1).type == TokenKind.RPAREN:
            self._advance()
            return params
        if self._check(TokenKind.IDENT) and self._peek(1).type == TokenKind.RPAREN:
            tok = self._advance()
            return [
                Param(
                    type=TypeExpr(base=tok.value, line=tok.line, col=tok.col),
                    name="",
                    default=None,
                    keep=False,
                    line=tok.line,
                    col=tok.col,
                )
            ]
        params.append(self._parse_param(allow_unnamed))
        while self._match(TokenKind.COMMA):
            params.append(self._parse_param(allow_unnamed))
        return params

    _GENERIC_EXPR_INFIX = frozenset(
        (
            TokenKind.PLUS,
            TokenKind.MINUS,
            TokenKind.SLASH,
            TokenKind.PERCENT,
            TokenKind.AMP,
            TokenKind.PIPE,
            TokenKind.CARET,
            TokenKind.LT_LT,
            TokenKind.EQ_EQ,
            TokenKind.BANG_EQ,
            TokenKind.AMP_AMP,
            TokenKind.PIPE_PIPE,
            TokenKind.LT_EQ,
        )
    )
    _GENERIC_EXPR_STAR_RHS = frozenset(
        (
            TokenKind.IDENT,
            TokenKind.INT_LIT,
            TokenKind.CHAR_LIT,
            TokenKind.TRUE,
            TokenKind.FALSE,
            TokenKind.LPAREN,
            TokenKind.MINUS,
            TokenKind.PLUS,
            TokenKind.TILDE,
            TokenKind.BANG,
            TokenKind.SIZEOF,
        )
    )
    _GENERIC_EXPR_PREFIX = frozenset(
        (
            TokenKind.CHAR_LIT,
            TokenKind.TRUE,
            TokenKind.FALSE,
            TokenKind.SIZEOF,
            TokenKind.MINUS,
            TokenKind.PLUS,
            TokenKind.TILDE,
            TokenKind.BANG,
        )
    )

    def _is_generic_const_expr_start(self) -> bool:
        tok = self._peek()
        nxt = self._peek(1)
        if tok.type == TokenKind.INT_LIT:
            return (
                nxt.type in self._GENERIC_EXPR_INFIX
                or (nxt.type == TokenKind.STAR and self._peek(2).type in self._GENERIC_EXPR_STAR_RHS)
                or nxt.type == TokenKind.QUESTION
            )
        if tok.type in self._GENERIC_EXPR_PREFIX:
            return True
        if tok.type == TokenKind.LPAREN and not self._is_tuple_type_start():
            return True
        if tok.type == TokenKind.IDENT:
            if nxt.type in self._GENERIC_EXPR_INFIX or nxt.type == TokenKind.DOT:
                return True
            if nxt.type == TokenKind.STAR and self._peek(2).type in self._GENERIC_EXPR_STAR_RHS:
                return True
        return False

    def _parse_generic_const_expr(self):
        prev = self._stop_at_gt
        self._stop_at_gt = True
        try:
            return self._parse_expr()
        finally:
            self._stop_at_gt = prev

    def _parse_generic_arg(self) -> TypeExpr:
        """A type, integer literal, or compile-time constant expression."""
        tok = self._peek()
        if self._is_generic_const_expr_start():
            expr = self._parse_generic_const_expr()
            return TypeExpr(base="__const_expr", generic_value=expr, line=tok.line, col=tok.col)
        if self._check(TokenKind.INT_LIT):
            tok = self._advance()
            try:
                value = LiteralDecoder.parse_integer_value(tok.value)
            except ValueError:
                raise ParseError(f"Invalid integer literal '{tok.value}'", tok.line, tok.col) from None
            return TypeExpr(base=str(value), line=tok.line, col=tok.col)
        return self._parse_type_expr()

    def _parse_generic_param_list(self) -> tuple[list[str], list[GenericParam]]:
        names: list[str] = []
        value_params: list[GenericParam] = []
        if not self._match(TokenKind.LT):
            return names, value_params
        while True:
            if self._match(TokenKind.CONST):
                vtype = self._parse_type_expr()
                ntok = self._expect(TokenKind.IDENT, "value generic param")
                names.append(ntok.value)
                value_params.append(GenericParam(name=ntok.value, value_type=vtype, line=ntok.line, col=ntok.col))
            else:
                names.append(self._expect(TokenKind.IDENT, "generic param").value)
            if not self._match(TokenKind.COMMA):
                break
        self._expect_gt()
        return names, value_params

    def _parse_gpu_stage(self) -> GpuStage | None:
        """``@gpu(compute)``, ``@gpu(vertex)``, ``@gpu(pixel)`` or ``@gpu(stage)``, when one starts here."""
        at = self._match(TokenKind.AT_GPU)
        if not at:
            return None
        if not self._match(TokenKind.LPAREN):
            word = self._peek()
            if word.type == TokenKind.IDENT and word.value in ("compute", "vertex", "pixel", "stage"):
                if (
                    word.value == "compute"
                    and self._peek(1).type == TokenKind.LPAREN
                    and self._peek(2).type == TokenKind.IDENT
                    and self._peek(2).value == "workgroup"
                ):
                    raise ParseError(
                        "'@gpu' requires parentheses around its stage: write '@gpu(compute, workgroup = [...])'",
                        at.line,
                        at.col,
                    )
                raise ParseError(
                    f"'@gpu' requires parentheses around its stage: write '@gpu({word.value})'",
                    at.line,
                    at.col,
                )
            raise ParseError(GPU_STAGE_REQUIRED, at.line, at.col)
        word = self._peek()
        if word.type != TokenKind.IDENT or word.value not in ("compute", "vertex", "pixel", "stage"):
            raise ParseError(GPU_STAGE_REQUIRED, at.line, at.col)
        self._advance()
        workgroup = []
        if self._match(TokenKind.COMMA):
            if word.value != "compute":
                raise ParseError(GPU_WORKGROUP_COMPUTE_ONLY, at.line, at.col)
            clause = self._peek()
            if clause.type != TokenKind.IDENT or clause.value != "workgroup":
                raise ParseError(GPU_WORKGROUP_CLAUSE, clause.line, clause.col)
            self._advance()
            self._expect(TokenKind.EQ)
            self._expect(TokenKind.LBRACKET)
            if not self._check(TokenKind.RBRACKET):
                workgroup.append(self._parse_expr())
                while self._match(TokenKind.COMMA):
                    workgroup.append(self._parse_expr())
            self._expect(TokenKind.RBRACKET)
            self._expect(TokenKind.RPAREN)
            if not 1 <= len(workgroup) <= 3:
                raise ParseError(GPU_WORKGROUP_EXTENTS, at.line, at.col)
            return GpuStage(kind=word.value, workgroup=workgroup, line=at.line, col=at.col)
        self._expect(TokenKind.RPAREN)
        return GpuStage(kind=word.value, workgroup=workgroup, line=at.line, col=at.col)

    def _refuse_field_annotation(self) -> None:
        """``@position`` and ``@flat`` outside a struct field."""
        tok = self._peek()
        if tok.type in (TokenKind.AT_POSITION, TokenKind.AT_FLAT):
            raise ParseError(FIELD_ANNOTATION_PLACEMENT.format(tok.value), tok.line, tok.col)

    def _claim_gpu_parameters(self, params: list[Param], gpu: GpuStage | None) -> None:
        """Check parameter annotations against their owning GPU stage."""
        for param in params:
            if param.specialize and gpu is None:
                raise ParseError(SPECIALIZE_PLACEMENT, param.line, param.col)
            if param.vertex_input and (gpu is None or gpu.kind != "vertex"):
                raise ParseError(VERTEX_INPUT_PLACEMENT, param.line, param.col)
        self._annotated_gpu_params = [
            param for param in self._annotated_gpu_params if not any(param is claimed for claimed in params)
        ]

    def _parse_param(self, allow_unnamed: bool = False) -> Param:
        tok = self._peek()
        self._refuse_field_annotation()
        vertex_input = ""
        specialize = self._match(TokenKind.AT_SPECIALIZE)
        if not specialize and self._match(TokenKind.AT_VERTEX_INPUT, TokenKind.AT_VERTEXINPUT):
            vertex_input = "vertex"
            if self._check(TokenKind.LPAREN):
                self._advance()
                word = self._expect(TokenKind.IDENT, "'instance'")
                if word.value != "instance":
                    raise ParseError(f"Expected 'instance', got '{word.value}'", word.line, word.col)
                self._expect(TokenKind.RPAREN)
                vertex_input = "instance"
        has_keep = False
        if self._check(TokenKind.KEEP):
            has_keep = True
            self._advance()
        type_expr = self._parse_type_expr()
        function_pointer = self._is_function_pointer_declarator(self.pos)
        if not function_pointer and self._is_plain_void(type_expr):
            raise ParseError(VOID_PARAMETER_LIST, tok.line, tok.col)
        name_tok = None
        if function_pointer:
            name_tok, type_expr = self._parse_function_pointer_declarator(type_expr, name=None)
        elif not self._check(TokenKind.COMMA, TokenKind.RPAREN, TokenKind.LBRACKET, TokenKind.EQ):
            name_tok = self._expect(TokenKind.IDENT, "parameter name")
        if name_tok is None:
            if not allow_unnamed:
                raise ParseError(UNNAMED_PARAMETER, tok.line, tok.col)
            if has_keep:
                raise ParseError(UNNAMED_KEEP_PARAMETER, tok.line, tok.col)
            if not function_pointer:
                self._parse_declarator_array_suffix(type_expr)
            if self._check(TokenKind.EQ):
                raise self._error(UNNAMED_DEFAULT_PARAMETER)
            if specialize:
                raise ParseError(SPECIALIZE_PLACEMENT, tok.line, tok.col)
            if vertex_input:
                raise ParseError(VERTEX_INPUT_PLACEMENT, tok.line, tok.col)
            return Param(type=type_expr, name="", default=None, keep=False, line=tok.line, col=tok.col)
        name = name_tok.value
        if not function_pointer:
            self._parse_declarator_array_suffix(type_expr)
        default = None
        if self._match(TokenKind.EQ):
            default = self._parse_expr()
        param = Param(
            type=type_expr,
            name=name,
            default=default,
            keep=has_keep,
            vertex_input=vertex_input,
            specialize=bool(specialize),
            line=tok.line,
            col=tok.col,
            name_line=name_tok.line,
            name_col=name_tok.col,
        )
        if vertex_input or specialize:
            self._annotated_gpu_params.append(param)
        return param

    @staticmethod
    def _is_void_typedef_candidate(param: Param) -> bool:
        """Whether an unnamed parameter could name a ``typedef void`` alias."""
        type_expr = param.type
        if (
            param.name
            or param.keep
            or param.default is not None
            or param.specialize
            or param.vertex_input
            or type_expr is None
        ):
            return False
        if (
            type_expr.pointer_depth != 0
            or type_expr.is_array
            or type_expr.generic_args
            or type_expr.is_const
            or type_expr.is_volatile
            or type_expr.is_nullable
            or type_expr.is_static
            or type_expr.is_extern
            or type_expr.is_register
            or type_expr.is_auto
        ):
            return False
        return type_expr.base.isidentifier() and type_expr.base not in TokenVocabulary.canonical().keywords

    @staticmethod
    def _refuse_unnamed_definition(params: list[Param]) -> None:
        if len(params) == 1 and Parser._is_void_typedef_candidate(params[0]):
            return
        for param in params:
            if not param.name:
                raise ParseError(UNNAMED_PARAMETER, param.line, param.col)

    def _lparen_has_top_level_comma(self) -> bool:
        """Whether the `(` at self.pos contains a top-level `,` before its matching `)` (a tuple type)."""
        if not self._check(TokenKind.LPAREN):
            return False
        depth = 0
        offset = 0
        while True:
            tok = self._peek(offset)
            if tok.type == TokenKind.EOF:
                return False
            if tok.type == TokenKind.LPAREN:
                depth += 1
            elif tok.type == TokenKind.RPAREN:
                depth -= 1
                if depth == 0:
                    return False
            elif tok.type == TokenKind.COMMA and depth == 1:
                return True
            offset += 1

    _BUNDLE_ANNOTATION_TOKENS = frozenset(
        {
            TokenKind.AT_GPU,
            TokenKind.AT_REALTIME,
            TokenKind.AT_DSP,
            TokenKind.AT_UI,
            TokenKind.AT_BLOCKING,
            TokenKind.AT_NOTHROW,
            TokenKind.AT_NOALLOC,
            TokenKind.AT_ALLOC,
            TokenKind.AT_REQUIRES,
            TokenKind.AT_ENSURES,
            TokenKind.AT_MUST_CLOSE,
            TokenKind.AT_RESOURCE,
            TokenKind.AT_ASPECT,
            TokenKind.AT_SKIP,
            TokenKind.AT_EFFECT,
            TokenKind.AT_STATE,
            TokenKind.AT_CUSTOM,
        }
    )

    def _parse_effect_name_list(self) -> list[str]:
        self._expect(TokenKind.LBRACKET, "'[' in @effect clause")
        names: list[str] = []
        if not self._check(TokenKind.RBRACKET):
            while True:
                tok = self._peek()
                if not tok.value.startswith("@") or len(tok.value) < 2:
                    raise ParseError(
                        f"Expected '@annotation' name in @effect list, got '{tok.value}'", tok.line, tok.col
                    )
                self._advance()
                raw = tok.value[1:]
                if raw == "blocking" and self._match(TokenKind.LPAREN):
                    cat = self._peek()
                    if cat.type not in (TokenKind.IDENT, TokenKind.SPAWN) or cat.value not in BLOCKING_CATEGORIES:
                        raise ParseError(BLOCKING_CATEGORY_ERROR, cat.line, cat.col)
                    self._advance()
                    self._expect(TokenKind.RPAREN, "')' after @blocking category")
                    raw = f"blocking:{BLOCKING_CATEGORIES[cat.value]}"
                names.append(raw)
                if not self._match(TokenKind.COMMA):
                    break
        self._expect(TokenKind.RBRACKET, "']' after @effect list")
        return names

    def _parse_effect_decl_clause(self, bundle: AnnotationBundle) -> None:
        self._expect(TokenKind.LPAREN, "'(' after @effect")
        if self._check(TokenKind.RPAREN):
            raise self._error("@effect(...) requires at least one clause ('forbids' or 'requiresCaller')")
        while True:
            key = self._expect(TokenKind.IDENT, "'forbids' or 'requiresCaller'")
            self._expect(TokenKind.EQ, "'=' after @effect clause name")
            items = self._parse_effect_name_list()
            if key.value == "forbids":
                bundle.effect_forbids.extend(items)
            elif key.value == "requiresCaller":
                bundle.effect_requires_caller.extend(items)
            else:
                raise ParseError(
                    f"Unknown @effect clause '{key.value}'; expected 'forbids' or 'requiresCaller'", key.line, key.col
                )
            if not self._match(TokenKind.COMMA):
                break
        self._expect(TokenKind.RPAREN, "')' after @effect clauses")

    def _validate_ui_blocking_combo(self, bundle: AnnotationBundle) -> None:
        if bundle.is_ui and bundle.ui_effect:
            if bundle.ui_blocking and bundle.ui_effect == "thread_wait":
                return
            if bundle.ui_blocking:
                raise self._error("@ui(allowBlocking) can only be combined with @blocking(threadWait)")
            raise self._error("@ui cannot be combined with @blocking")

    def _validate_annotation_bundle(self, bundle: AnnotationBundle) -> None:
        if bundle.is_noalloc and bundle.is_alloc_arena:
            raise self._error("@noalloc and @alloc(arena) cannot be combined")
        if bundle.gpu is not None and bundle.is_realtime:
            raise self._error("@gpu and @realtime cannot be combined")
        if bundle.gpu is not None and (bundle.is_ui or bundle.ui_effect):
            raise self._error("@gpu cannot be combined with @ui or @blocking")
        if bundle.gpu is not None and (bundle.is_nothrow or bundle.is_noalloc or bundle.is_alloc_arena):
            raise self._error("@gpu cannot be combined with @nothrow, @noalloc or @alloc")
        if bundle.gpu is not None and (bundle.requires_clauses or bundle.ensures_clauses):
            raise self._error("@gpu cannot be combined with @requires or @ensures")
        if bundle.is_realtime and (bundle.ui_blocking or bundle.ui_effect):
            raise self._error("@realtime cannot be combined with @ui(blocking) or @blocking")
        if bundle.dsp_mode and bundle.gpu is not None:
            raise self._error("@dsp and @gpu cannot be combined")
        if bundle.dsp_mode and (bundle.is_ui or bundle.ui_effect):
            raise self._error("@dsp cannot be combined with @ui or @blocking")
        self._validate_ui_blocking_combo(bundle)

    def _parse_annotation_bundle(self, existing: AnnotationBundle | None = None) -> AnnotationBundle:
        """Parse zero or more stacked/inline annotations in any order."""
        bundle = existing if existing is not None else AnnotationBundle()
        while self._peek().type in self._BUNDLE_ANNOTATION_TOKENS:
            tok = self._peek()
            kind = tok.type
            if kind == TokenKind.AT_GPU:
                if bundle.gpu is not None:
                    raise self._error("Duplicate @gpu annotation")
                bundle.gpu = self._parse_gpu_stage()
                if bundle.is_realtime:
                    raise self._error("@gpu and @realtime cannot be combined")
            elif kind == TokenKind.AT_REALTIME:
                self._advance()
                bundle.is_realtime = True
                if bundle.gpu is not None:
                    raise self._error("@gpu and @realtime cannot be combined")
            elif kind == TokenKind.AT_DSP:
                if bundle.dsp_mode:
                    raise self._error("Duplicate @dsp annotation")
                self._advance()
                if self._check(TokenKind.LPAREN) and not self._lparen_has_top_level_comma():
                    self._advance()
                    arg = self._peek()
                    if (
                        arg.type in (TokenKind.IDENT, TokenKind.OVERRIDE)
                        and arg.value in ("elementwise", "per_track", "override")
                        and self._peek(1).type == TokenKind.RPAREN
                    ):
                        self._advance()
                        self._advance()
                        bundle.dsp_mode = arg.value
                    else:
                        raise ParseError(
                            "@dsp(...) only accepts 'elementwise', 'per_track', or 'override'", arg.line, arg.col
                        )
                else:
                    bundle.dsp_mode = "graph"
                if bundle.gpu is not None:
                    raise self._error("@dsp and @gpu cannot be combined")
            elif kind == TokenKind.AT_UI:
                self._advance()
                if self._check(TokenKind.LPAREN) and not self._lparen_has_top_level_comma():
                    self._advance()
                    arg = self._peek()
                    if (
                        arg.type == TokenKind.IDENT
                        and arg.value in ("blocking", "allowBlocking")
                        and self._peek(1).type == TokenKind.RPAREN
                    ):
                        self._advance()
                        self._advance()
                        bundle.is_ui = True
                        bundle.ui_blocking = True
                    else:
                        raise ParseError(UI_CLAUSE_ERROR, arg.line, arg.col)
                else:
                    bundle.is_ui = True
                self._validate_ui_blocking_combo(bundle)
            elif kind == TokenKind.AT_BLOCKING:
                self._advance()
                self._expect(TokenKind.LPAREN, "'(' after @blocking")
                cat = self._peek()
                if cat.type not in (TokenKind.IDENT, TokenKind.SPAWN) or cat.value not in BLOCKING_CATEGORIES:
                    raise ParseError(BLOCKING_CATEGORY_ERROR, cat.line, cat.col)
                self._advance()
                self._expect(TokenKind.RPAREN, "')' after @blocking category")
                bundle.ui_effect = BLOCKING_CATEGORIES[cat.value]
                self._validate_ui_blocking_combo(bundle)
            elif kind == TokenKind.AT_NOTHROW:
                self._advance()
                bundle.is_nothrow = True
            elif kind == TokenKind.AT_NOALLOC:
                self._advance()
                bundle.is_noalloc = True
            elif kind == TokenKind.AT_ALLOC:
                self._advance()
                self._expect(TokenKind.LPAREN, "'(' after @alloc")
                arg = self._peek()
                if arg.type == TokenKind.IDENT and arg.value == "arena":
                    self._advance()
                    self._expect(TokenKind.RPAREN, "')' after @alloc(arena)")
                    bundle.is_alloc_arena = True
                elif arg.type == TokenKind.IDENT and arg.value == "none":
                    self._advance()
                    self._expect(TokenKind.RPAREN, "')' after @alloc(none)")
                    bundle.is_noalloc = True
                else:
                    raise ParseError("@alloc(...) only accepts 'none' or 'arena'", arg.line, arg.col)
            elif kind == TokenKind.AT_REQUIRES:
                self._advance()
                self._expect(TokenKind.LPAREN, "'(' after @requires")
                bundle.requires_clauses.append(self._parse_expr())
                self._expect(TokenKind.RPAREN, "')' after @requires condition")
            elif kind == TokenKind.AT_ENSURES:
                self._advance()
                self._expect(TokenKind.LPAREN, "'(' after @ensures")
                bundle.ensures_clauses.append(self._parse_expr())
                self._expect(TokenKind.RPAREN, "')' after @ensures condition")
            elif kind in (TokenKind.AT_MUST_CLOSE, TokenKind.AT_RESOURCE):
                self._advance()
                bundle.must_close = True
                methods: list[str] = []
                if self._match(TokenKind.LPAREN):
                    if self._check(TokenKind.RPAREN):
                        raise self._error(f"{tok.value}(...) requires at least one method name")
                    methods.append(self._expect(TokenKind.IDENT, f"method name in {tok.value}").value)
                    while self._match(TokenKind.COMMA):
                        methods.append(self._expect(TokenKind.IDENT, f"method name in {tok.value}").value)
                    self._expect(TokenKind.RPAREN, f"')' after {tok.value} method list")
                bundle.must_close_methods = ",".join(methods)
            elif kind == TokenKind.AT_ASPECT:
                self._advance()
                bundle.is_aspect = True
            elif kind == TokenKind.AT_STATE:
                self._advance()
                bundle.is_state = True
            elif kind == TokenKind.AT_SKIP:
                self._advance()
                self._expect(TokenKind.LPAREN, "'(' after @skip")
                if self._check(TokenKind.RPAREN):
                    raise self._error("@skip(...) requires at least one aspect name")
                skip_args = []
                skip_names = []
                first_id = self._expect(TokenKind.IDENT, "aspect name in @skip")
                skip_args.append(Identifier(name=first_id.value, line=first_id.line, col=first_id.col))
                skip_names.append("")
                while self._match(TokenKind.COMMA):
                    next_id = self._expect(TokenKind.IDENT, "aspect name in @skip")
                    skip_args.append(Identifier(name=next_id.value, line=next_id.line, col=next_id.col))
                    skip_names.append("")
                self._expect(TokenKind.RPAREN, "')' after @skip aspect list")
                bundle.decorators.append(
                    Decorator(name="skip", args=skip_args, arg_names=skip_names, line=tok.line, col=tok.col)
                )
            elif kind == TokenKind.AT_EFFECT:
                self._advance()
                bundle.has_effect_decl = True
                self._parse_effect_decl_clause(bundle)
            elif kind == TokenKind.AT_CUSTOM:
                self._advance()
                dec_name = tok.value[1:]
                args = []
                arg_names: list[str] = []
                if self._match(TokenKind.LPAREN):
                    args, arg_names = self._parse_arg_list()
                    self._expect(TokenKind.RPAREN, f"')' after @{dec_name} arguments")
                bundle.decorators.append(
                    Decorator(name=dec_name, args=args, arg_names=arg_names, line=tok.line, col=tok.col)
                )
        self._validate_annotation_bundle(bundle)
        return bundle

    def _parse_top_level_items(self) -> list:
        """Parse one top-level item; a declaration contributes one node per declarator."""
        tok = self._peek()
        if tok.type == TokenKind.PREPROCESSOR:
            return [self._parse_preprocessor()]
        if tok.type == TokenKind.IMPORT:
            return [self._parse_import_decl()]

        self._refuse_field_annotation()
        bundle = self._parse_annotation_bundle()
        tok = self._peek()

        # Contextual `annotation @Name;` declaration (with optional leading `@effect(...)`).
        if tok.type == TokenKind.IDENT and tok.value == "annotation" and self._peek(1).type == TokenKind.AT_CUSTOM:
            if (
                bundle.has_function_annotations()
                or bundle.must_close
                or bundle.is_aspect
                or bundle.is_state
                or bundle.decorators
            ):
                raise self._error("Only @effect(...) can be applied to 'annotation' declarations")
            ann_tok = self._advance()
            name_tok = self._advance()
            self._expect(TokenKind.SEMICOLON)
            return [
                AnnotationDecl(
                    name=name_tok.value[1:],
                    forbids=bundle.effect_forbids,
                    requires_caller=bundle.effect_requires_caller,
                    line=ann_tok.line,
                    col=ann_tok.col,
                )
            ]

        if bundle.has_effect_decl:
            raise self._error("@effect can only be applied to 'annotation @name;' declarations")

        keep_return = False
        if tok.type == TokenKind.KEEP:
            keep_return = True
            self._advance()
            tok = self._peek()

        no_fn_ann = not bundle.has_function_annotations() and not keep_return and not bundle.is_state
        no_class_disallowed = not bundle.has_non_class_annotations() and not keep_return and not bundle.is_state
        if bundle.must_close or bundle.is_aspect:
            if not no_class_disallowed:
                if bundle.ui_blocking:
                    raise self._error("@ui(blocking) cannot be applied to class declarations")
                if bundle.dsp_mode in {"elementwise", "per_track"}:
                    raise self._error(
                        "@dsp(elementwise) and @dsp(per_track) can only be applied to functions or methods"
                    )
                ann = "@must_close" if bundle.must_close else "@aspect"
                raise self._error(f"{ann} cannot be combined with function annotations")
            if tok.type == TokenKind.ABSTRACT and self._peek(1).type == TokenKind.CLASS:
                return [
                    self._parse_class_decl(
                        is_abstract=True,
                        must_close=bundle.must_close,
                        must_close_methods=bundle.must_close_methods,
                        is_aspect=bundle.is_aspect,
                        is_ui=bundle.is_ui,
                        dsp_mode=bundle.dsp_mode,
                        decorators=bundle.decorators,
                    )
                ]
            if tok.type == TokenKind.CLASS and self._peek(1).type == TokenKind.IDENT:
                return [
                    self._parse_class_decl(
                        must_close=bundle.must_close,
                        must_close_methods=bundle.must_close_methods,
                        is_aspect=bundle.is_aspect,
                        is_ui=bundle.is_ui,
                        dsp_mode=bundle.dsp_mode,
                        decorators=bundle.decorators,
                    )
                ]
            ann = "@must_close" if bundle.must_close else "@aspect"
            raise self._error(f"{ann} can only be applied to class declarations")

        if tok.type == TokenKind.INTERFACE and no_fn_ann:
            return [self._parse_interface_decl(decorators=bundle.decorators)]
        if tok.type == TokenKind.ABSTRACT and self._peek(1).type == TokenKind.CLASS:
            if bundle.ui_blocking:
                raise self._error("@ui(blocking) cannot be applied to class declarations")
            if bundle.dsp_mode in {"elementwise", "per_track"}:
                raise self._error("@dsp(elementwise) and @dsp(per_track) can only be applied to functions or methods")
            if no_class_disallowed:
                return [
                    self._parse_class_decl(
                        is_abstract=True, is_ui=bundle.is_ui, dsp_mode=bundle.dsp_mode, decorators=bundle.decorators
                    )
                ]
        if tok.type == TokenKind.CLASS and self._peek(1).type == TokenKind.IDENT:
            after = self._peek(2)
            if after.type in (
                TokenKind.LBRACE,
                TokenKind.LT,
                TokenKind.EXTENDS,
                TokenKind.IMPLEMENTS,
            ):
                if bundle.ui_blocking:
                    raise self._error("@ui(blocking) cannot be applied to class declarations")
                if bundle.dsp_mode in {"elementwise", "per_track"}:
                    raise self._error(
                        "@dsp(elementwise) and @dsp(per_track) can only be applied to functions or methods"
                    )
                if no_class_disallowed:
                    return [
                        self._parse_class_decl(
                            is_ui=bundle.is_ui, dsp_mode=bundle.dsp_mode, decorators=bundle.decorators
                        )
                    ]
        if tok.type in (TokenKind.STRUCT, TokenKind.UNION) and no_fn_ann:
            next_tok = self._peek(1)
            if next_tok.type == TokenKind.IDENT:
                if self._peek(2).type in (TokenKind.LBRACE, TokenKind.SEMICOLON):
                    return self._parse_struct_decls(decorators=bundle.decorators)
            elif next_tok.type == TokenKind.LBRACE:
                return self._parse_struct_decls(decorators=bundle.decorators)
        if tok.type == TokenKind.ENUM and no_fn_ann:
            if self._peek(1).type == TokenKind.CLASS:
                return [self._parse_rich_enum_decl(decorators=bundle.decorators)]
            if self._peek(1).type != TokenKind.IDENT or self._peek(2).type in (
                TokenKind.LBRACE,
                TokenKind.SEMICOLON,
            ):
                return [self._parse_enum_decl(decorators=bundle.decorators)]
        if tok.type == TokenKind.TYPEDEF and no_fn_ann and not bundle.decorators:
            return self._parse_typedef_decls()
        if self._is_type_start(tok):
            return self._parse_function_or_var_decl(
                bundle.gpu,
                is_realtime=bundle.is_realtime,
                dsp_mode=bundle.dsp_mode,
                is_ui=bundle.is_ui,
                ui_blocking=bundle.ui_blocking,
                ui_effect=bundle.ui_effect,
                is_nothrow=bundle.is_nothrow,
                is_noalloc=bundle.is_noalloc,
                is_alloc_arena=bundle.is_alloc_arena,
                requires_clauses=bundle.requires_clauses,
                ensures_clauses=bundle.ensures_clauses,
                keep_return=keep_return,
                is_state=bundle.is_state,
                decorators=bundle.decorators,
            )
        raise self._error(f"Unexpected token '{tok.value}' at top level")

    def _parse_preprocessor(self) -> PreprocessorDirective:
        tok = self.tokens[self.pos]
        self.pos += 1
        return PreprocessorDirective(text=tok.value, line=tok.line, col=tok.col)

    def _parse_import_decl(self) -> ImportDecl:
        """Parse an import that owns its complete source line."""
        prev = self.tokens[self.pos - 1] if self.pos > 0 else None
        tok = self._expect(TokenKind.IMPORT)
        if prev is not None and prev.line == tok.line:
            raise ParseError(
                "import must be the first token on its line "
                "(an import sharing a line with other code is never resolved)",
                tok.line,
                tok.col,
            )
        spec = self._parse_import_spec()
        end = self._match(TokenKind.SEMICOLON)
        end_tok = end if end is not None else self.tokens[self.pos - 1]
        next_token = self._peek()
        if next_token.type != TokenKind.EOF and next_token.line == end_tok.line:
            raise ParseError(
                "import must be the only statement on its line "
                "(an import sharing a line with other code is never resolved)",
                next_token.line,
                next_token.col,
            )
        return ImportDecl(spec=spec, line=tok.line, col=tok.col)

    def _parse_import_spec(self):
        if self._check(TokenKind.PATH_SPEC):
            return RelativePath(path=self._advance().value)
        if self._check(TokenKind.STRING_LIT):
            raw = self._advance().value
            if len(raw) >= 2 and raw[0] in ('"', "'") and raw[-1] == raw[0]:
                raw = raw[1:-1]
            return QuotedPath(path=raw)

        ident = self._expect(TokenKind.IDENT, "import path")
        if ident.value == "Library" and self._match(TokenKind.DOT):
            return self._parse_library_spec()
        segments = [ident.value]
        while self._match(TokenKind.DOT):
            segments.append(self._expect(TokenKind.IDENT, "package segment").value)
        return PackagePath(segments=segments)

    def _parse_library_spec(self):
        if self._match(TokenKind.STAR):
            return LibraryGlob(recursive=bool(self._match(TokenKind.STAR)))
        if self._match(TokenKind.LBRACE):
            names = [self._parse_library_module_name()]
            while self._match(TokenKind.COMMA):
                if self._check(TokenKind.RBRACE):
                    break
                names.append(self._parse_library_module_name())
            self._expect(TokenKind.RBRACE)
            return LibraryModules(names=names)
        return LibraryModules(names=[self._parse_library_module_name()])

    def _parse_library_module_name(self):
        segments = [self._expect(TokenKind.IDENT, "module name").value]
        while self._match(TokenKind.DOT):
            segments.append(self._expect(TokenKind.IDENT, "module segment").value)
        return ".".join(segments)

    def _parse_struct_decls(self, decorators: list[Decorator] | None = None) -> list:
        """``struct S { ... };``, ``union U { ... };`` or a tag forward."""
        tok = self._advance()
        is_union = tok.type == TokenKind.UNION
        name = ""
        name_line, name_col = tok.line, tok.col
        if self._check(TokenKind.IDENT):
            name_tok = self._advance()
            name = name_tok.value
            name_line, name_col = name_tok.line, name_tok.col
        if not self._check(TokenKind.LBRACE):
            self._expect(TokenKind.SEMICOLON)
            return [
                StructDecl(
                    name=name,
                    fields=[],
                    is_forward=True,
                    is_union=is_union,
                    decorators=list(decorators or ()),
                    line=tok.line,
                    col=tok.col,
                    name_line=name_line,
                    name_col=name_col,
                )
            ]
        fields = self._parse_record_body(name, is_union)
        record = StructDecl(
            name=name,
            fields=fields,
            is_forward=False,
            is_union=is_union,
            decorators=list(decorators or ()),
            line=tok.line,
            col=tok.col,
            name_line=name_line,
            name_col=name_col,
        )
        declarations = [record]
        if not self._starts_record_declarators():
            # The ";" after a record body is optional.
            self._match(TokenKind.SEMICOLON)
            return declarations
        if not self._check(TokenKind.SEMICOLON):
            specifier = TypeExpr(base=f"{tok.value} {name}", line=tok.line, col=tok.col)
            first_type = copy.deepcopy(specifier)
            while self._match(TokenKind.STAR):
                first_type.pointer_depth += 1
            object_tok, first_type = self._parse_declarator_name(first_type, "variable name")
            if not name:
                raise ParseError(
                    f"An untagged {tok.value} definition needs a tag to declare '{object_tok.value}'; "
                    f"write '{tok.value} Name {{ ... }} {object_tok.value};'",
                    tok.line,
                    tok.col,
                )
            declarations.extend(self._parse_declarators(first_type, object_tok, tok, specifier=specifier))
        self._expect(TokenKind.SEMICOLON)
        return declarations

    def _starts_record_declarators(self) -> bool:
        """Whether a declarator list follows a record body's closing brace."""
        offset = 0
        while self._peek(offset).type == TokenKind.STAR:
            offset += 1
        if self._peek(offset).type == TokenKind.IDENT:
            return self._peek(offset + 1).type in (
                TokenKind.SEMICOLON,
                TokenKind.COMMA,
                TokenKind.EQ,
                TokenKind.LBRACKET,
                TokenKind.LPAREN,
            )
        return offset == 0 and self._check(TokenKind.LPAREN) and self._peek(1).type == TokenKind.STAR

    def _parse_record_body(self, name: str, is_union: bool) -> list[FieldDef | AnonymousMember]:
        context = RecordParseContext("union" if is_union else "struct")
        fields = self._parse_record_members(is_union, context)
        self._finish_record_members(context, name)
        return fields

    def _defer_record_error(self, context: RecordParseContext, message: str, token) -> None:
        if context.diagnostic is None:
            context.diagnostic = (message, token.line, token.col)

    def _finish_record_members(self, context: RecordParseContext, name: str) -> None:
        if context.diagnostic is not None:
            message, line, col = context.diagnostic
            message = message.replace("{record}", name).replace("{keyword}", context.keyword)
            message = message.replace("{title}", context.keyword.capitalize())
            raise ParseError(message, line, col)

    def _starts_record_body(self) -> bool:
        return self._check(TokenKind.STRUCT, TokenKind.UNION) and (
            self._peek(1).type == TokenKind.LBRACE
            or (self._peek(1).type == TokenKind.IDENT and self._peek(2).type == TokenKind.LBRACE)
        )

    def _parse_typedef_record(self, typedef_tok: Token) -> list:
        """A typedef definition splices into one record or enum and one
        ``TypedefDecl`` per declarator. An untagged record takes its first plain
        declarator's name as its tag, and a plain declarator equal to the tag
        is dropped: it would only repeat the record's own name."""
        keyword_tok = self._advance()
        keyword = keyword_tok.value
        tag_tok = self._advance() if self._check(TokenKind.IDENT) else None
        is_union = keyword_tok.type == TokenKind.UNION
        is_enum = keyword_tok.type == TokenKind.ENUM
        context = RecordParseContext(keyword)
        if is_enum:
            values = self._parse_enum_values()
            fields = []
        else:
            fields = self._parse_record_members(is_union, context)
        specifier = TypeExpr(base="", line=keyword_tok.line, col=keyword_tok.col)
        first_type = copy.deepcopy(specifier)
        while self._match(TokenKind.STAR):
            first_type.pointer_depth += 1
        alias_tok = self._expect(TokenKind.IDENT, "typedef alias")
        if self._check(TokenKind.LPAREN):
            raise self._error(FUNCTION_TYPE_TYPEDEF)
        self._parse_declarator_array_suffix(first_type)
        declarators = self._parse_declarators(
            first_type,
            alias_tok,
            typedef_tok,
            initializers=False,
            array_suffixes=True,
            function_pointer_array_suffixes=False,
            specifier=specifier,
        )
        self._expect(TokenKind.SEMICOLON)
        for declarator in declarators:
            if declarator.type.is_array and declarator.type.array_size is None:
                raise ParseError(
                    f"Typedef '{declarator.name}' requires an array bound; write 'typedef T[] {declarator.name};' for a pointer-valued array",
                    declarator.name_line or declarator.line,
                    declarator.name_col or declarator.col,
                )
        if tag_tok is not None:
            name, name_line, name_col = tag_tok.value, tag_tok.line, tag_tok.col
        else:
            naming = next(
                (
                    declarator
                    for declarator in declarators
                    if declarator.type.pointer_depth == 0 and not declarator.type.is_array
                ),
                None,
            )
            if naming is None:
                raise ParseError(UNTAGGED_TYPEDEF_RECORD.format(keyword), keyword_tok.line, keyword_tok.col)
            name, name_line, name_col = naming.name, naming.name_line, naming.name_col
        self._finish_record_members(context, name)
        for declarator in declarators:
            declarator.type.base = f"{keyword} {name}"
        location = dict(name=name, line=keyword_tok.line, col=keyword_tok.col, name_line=name_line, name_col=name_col)
        record = (
            EnumDecl(values=values, **location)
            if is_enum
            else StructDecl(fields=fields, is_forward=False, is_union=is_union, **location)
        )
        return [record] + [
            TypedefDecl(
                original=declarator.type,
                alias=declarator.name,
                line=declarator.line,
                col=declarator.col,
                name_line=declarator.name_line,
                name_col=declarator.name_col,
            )
            for declarator in declarators
            if declarator.type.pointer_depth > 0 or declarator.type.is_array or declarator.name != name
        ]

    def _parse_record_members(self, is_union: bool, context: RecordParseContext) -> list[FieldDef | AnonymousMember]:
        """Parse direct fields and inline anonymous records without inventing a tag."""
        self._expect(TokenKind.LBRACE)
        fields = []
        while not self._check(TokenKind.RBRACE) and not self._at_end():
            field_start = self._peek()
            doc = self._doc_before()
            is_position = False
            is_flat = False
            annotation = None
            while self._check(TokenKind.AT_POSITION, TokenKind.AT_FLAT):
                annotation = self._advance()
                is_position = is_position or annotation.type == TokenKind.AT_POSITION
                is_flat = is_flat or annotation.type == TokenKind.AT_FLAT
            if self._starts_record_body():
                if annotation is not None:
                    raise ParseError(
                        FIELD_ANNOTATION_PLACEMENT.format(annotation.value), annotation.line, annotation.col
                    )
                fields.append(self._parse_anonymous_member(context))
                self._document(doc, fields[-1:])
                continue
            field_type = self._parse_type_expr()
            if annotation is not None and self._check(TokenKind.SEMICOLON, TokenKind.COLON):
                raise ParseError(FIELD_ANNOTATION_PLACEMENT.format(annotation.value), annotation.line, annotation.col)
            if self._match(TokenKind.SEMICOLON):
                self._defer_record_error(
                    context,
                    "{title} '{record}' declares an unnamed member that is neither a bit-field nor an anonymous struct or union",
                    field_start,
                )
                continue
            specifier = self._declarator_specifier(field_type)
            name_tok, field_type = self._parse_declarator_name(field_type, "field name")
            if not is_union and specifier.is_array:
                # P1: the AST cannot tell `T[] name` from `T name[]`, which
                # declares a flexible array member in a struct body.
                raise ParseError(STRUCT_ARRAY_SPELLING.format(name_tok.value), name_tok.line, name_tok.col)
            declarators = self._parse_declarators(
                field_type, name_tok, field_start, initializers=False, specifier=specifier
            )
            # A struct field is positioned at its name.
            first_field = len(fields)
            for declarator in declarators:
                field = FieldDef(
                    type=declarator.type,
                    name=declarator.name,
                    is_position=is_position,
                    is_flat=is_flat,
                    line=declarator.name_line,
                    col=declarator.name_col,
                )
                if is_union and specifier.is_array:
                    raise ParseError(UNION_ARRAY_SPELLING.format(field.name, field.name), field.line, field.col)
                if is_union and field.type.is_array and field.type.array_size is None:
                    self._defer_record_error(
                        context, "Union member '{record}." + field.name + "' cannot be a flexible array member", field
                    )
                fields.append(field)
            self._document(doc, fields[first_field:])
            self._expect(TokenKind.SEMICOLON)
        self._expect(TokenKind.RBRACE)
        return fields

    def _parse_anonymous_member(self, context: RecordParseContext) -> AnonymousMember:
        keyword = self._advance()
        tagged = self._check(TokenKind.IDENT)
        if tagged:
            self._advance()
            self._defer_record_error(
                context,
                f"A {keyword.value} defined inside {{keyword}} '{{record}}' must be declared at file scope",
                keyword,
            )
        fields = self._parse_record_members(keyword.type == TokenKind.UNION, context)
        if not self._check(TokenKind.SEMICOLON):
            specifier = TypeExpr(base="", line=keyword.line, col=keyword.col)
            first_type = copy.deepcopy(specifier)
            while self._match(TokenKind.STAR):
                first_type.pointer_depth += 1
            name = self._expect(TokenKind.IDENT, "field name")
            self._defer_record_error(
                context,
                f"Member '{name.value}' of {{keyword}} '{{record}}' has an untagged {keyword.value} type; "
                f"declare '{keyword.value} Name' at file scope or make the member anonymous",
                name,
            )
            self._parse_declarators(first_type, name, keyword, initializers=False, specifier=specifier)
        self._expect(TokenKind.SEMICOLON)
        return AnonymousMember(
            is_union=keyword.type == TokenKind.UNION, fields=fields, line=keyword.line, col=keyword.col
        )

    def _parse_interface_decl(self, decorators: list[Decorator] | None = None) -> InterfaceDecl:
        tok = self._expect(TokenKind.INTERFACE)
        name_tok = self._expect(TokenKind.IDENT, "interface name")

        generic_params, generic_value_params = self._parse_generic_param_list()

        parent = None
        if self._match(TokenKind.EXTENDS):
            parent = self._expect(TokenKind.IDENT, "parent interface name").value
        self._expect(TokenKind.LBRACE)
        methods = []
        while not self._check(TokenKind.RBRACE) and not self._at_end():
            doc = self._doc_before()
            sig_ui = False
            sig_decorators: list[Decorator] = []
            while self._peek().type in (TokenKind.AT_UI, TokenKind.AT_CUSTOM, TokenKind.AT_SKIP):
                if self._match(TokenKind.AT_UI):
                    if self._check(TokenKind.LPAREN) and not self._lparen_has_top_level_comma():
                        raise ParseError(UI_INTERFACE_BLOCKING, self._peek().line, self._peek().col)
                    sig_ui = True
                else:
                    sub = self._parse_annotation_bundle()
                    if sub.ui_blocking:
                        raise ParseError(UI_INTERFACE_BLOCKING, self._peek().line, self._peek().col)
                    sig_ui = sig_ui or sub.is_ui
                    sig_decorators.extend(sub.decorators)
                    break
            keep_return = bool(self._match(TokenKind.KEEP))
            return_type = self._parse_type_expr()
            method_name = self._expect(TokenKind.IDENT, "method name")
            self._expect(TokenKind.LPAREN)
            params = self._parse_param_list()
            self._expect(TokenKind.RPAREN)
            self._expect(TokenKind.SEMICOLON)
            methods.append(
                MethodSig(
                    return_type=return_type,
                    name=method_name.value,
                    params=params,
                    is_ui=sig_ui,
                    keep_return=keep_return,
                    decorators=sig_decorators,
                    line=return_type.line,
                    col=return_type.col,
                    name_line=method_name.line,
                    name_col=method_name.col,
                )
            )
            self._document(doc, methods[-1:])
        self._expect(TokenKind.RBRACE)
        return InterfaceDecl(
            name=name_tok.value,
            methods=methods,
            parent=parent,
            generic_params=generic_params,
            generic_value_params=generic_value_params,
            decorators=list(decorators or ()),
            line=tok.line,
            col=tok.col,
            name_line=name_tok.line,
            name_col=name_tok.col,
        )

    _ALGEBRAIC_OP_TOKENS = MappingProxyType(
        {
            TokenKind.PLUS: "op_add",
            TokenKind.MINUS: "op_sub",
            TokenKind.STAR: "op_mul",
            TokenKind.SLASH: "op_div",
        }
    )
    _DISALLOWED_OVERLOAD_TOKENS = frozenset(
        {
            TokenKind.LT_LT,
            TokenKind.GT_GT,
            TokenKind.ARROW,
            TokenKind.COMMA,
            TokenKind.AMP_AMP,
            TokenKind.PIPE_PIPE,
            TokenKind.EQ,
            TokenKind.EQ_EQ,
            TokenKind.BANG_EQ,
            TokenKind.LT,
            TokenKind.GT,
            TokenKind.LT_EQ,
            TokenKind.GT_EQ,
            TokenKind.PERCENT,
            TokenKind.AMP,
            TokenKind.PIPE,
            TokenKind.CARET,
            TokenKind.TILDE,
            TokenKind.BANG,
            TokenKind.PLUS_EQ,
            TokenKind.MINUS_EQ,
            TokenKind.STAR_EQ,
            TokenKind.SLASH_EQ,
            TokenKind.PERCENT_EQ,
            TokenKind.AMP_EQ,
            TokenKind.PIPE_EQ,
            TokenKind.CARET_EQ,
            TokenKind.LT_LT_EQ,
            TokenKind.GT_GT_EQ,
            TokenKind.PLUS_PLUS,
            TokenKind.MINUS_MINUS,
            TokenKind.QUESTION_DOT,
            TokenKind.QUESTION_QUESTION,
        }
    )

    @classmethod
    def _operator_type_tag(cls, type_expr: TypeExpr) -> str:
        base = re.sub(r"[^A-Za-z0-9_]+", "_", type_expr.base.strip()).strip("_") or "anon"
        if type_expr.generic_args:
            args = "_".join(cls._operator_type_tag(arg) for arg in type_expr.generic_args)
            base = f"{base}_{args}"
        if type_expr.is_array:
            base = f"{base}_arr"
        if type_expr.pointer_depth > 0:
            base = f"{base}{'_ptr' * type_expr.pointer_depth}"
        if type_expr.is_nullable:
            base = f"{base}_opt"
        return base

    def _canonicalize_class_operators(self, members: list) -> None:
        """Disambiguate overloaded algebraic operator methods in one class."""
        binary_groups: dict[str, list[MethodDecl]] = {}
        seen_neg = False
        seen_static: set[str] = set()
        for member in members:
            if not isinstance(member, MethodDecl):
                continue
            if member.name == "op_neg" and member.access != "class":
                if seen_neg:
                    raise ParseError(
                        "Duplicate unary 'operator-' declaration in class", member.name_line, member.name_col
                    )
                seen_neg = True
            elif member.name in {"op_add", "op_sub", "op_mul", "op_div"} and member.access != "class":
                binary_groups.setdefault(member.name, []).append(member)
            elif member.name.startswith(
                ("op_add__static__", "op_sub__static__", "op_mul__static__", "op_div__static__")
            ):
                if member.name in seen_static:
                    raise ParseError(
                        f"Duplicate static algebraic operator declaration '{member.name}' in class",
                        member.name_line,
                        member.name_col,
                    )
                seen_static.add(member.name)
        for base_name, group in binary_groups.items():
            if len(group) <= 1:
                continue
            seen_tags: set[str] = set()
            for method in group:
                tag = self._operator_type_tag(method.params[0].type)
                if tag in seen_tags:
                    raise ParseError(
                        f"Duplicate algebraic operator overload '{base_name}' for parameter type '{tag}'",
                        method.name_line,
                        method.name_col,
                    )
                seen_tags.add(tag)
                method.name = f"{base_name}__{tag}"

    def _parse_class_decl(
        self,
        is_abstract: bool = False,
        must_close: bool = False,
        must_close_methods: str = "",
        is_aspect: bool = False,
        is_ui: bool = False,
        dsp_mode: str = "",
        decorators: list[Decorator] | None = None,
    ) -> ClassDecl:
        if is_abstract:
            self._expect(TokenKind.ABSTRACT)
        tok = self._expect(TokenKind.CLASS)
        name_tok = self._expect(TokenKind.IDENT, "class name")
        name = name_tok.value

        generic_params, generic_value_params = self._parse_generic_param_list()

        parent = None
        parent_generic_args = []
        if self._match(TokenKind.EXTENDS):
            parent = self._expect(TokenKind.IDENT, "parent class name").value
            if self._match(TokenKind.LT):
                parent_generic_args.append(self._parse_generic_arg())
                while self._match(TokenKind.COMMA):
                    parent_generic_args.append(self._parse_generic_arg())
                self._expect_gt()

        interfaces = []
        if self._match(TokenKind.IMPLEMENTS):
            interfaces.append(self._expect(TokenKind.IDENT, "interface name").value)
            while self._match(TokenKind.COMMA):
                interfaces.append(self._expect(TokenKind.IDENT, "interface name").value)

        self._expect(TokenKind.LBRACE)
        members = []
        while not self._check(TokenKind.RBRACE) and not self._at_end():
            doc = self._doc_before()
            parsed = self._parse_class_members(allow_abstract=is_abstract)
            self._document(doc, parsed)
            members.extend(parsed)
        self._expect(TokenKind.RBRACE)
        self._canonicalize_class_operators(members)
        return ClassDecl(
            name=name,
            generic_params=generic_params,
            generic_value_params=generic_value_params,
            members=members,
            parent=parent,
            parent_generic_args=parent_generic_args,
            interfaces=interfaces,
            is_abstract=is_abstract,
            must_close=must_close,
            must_close_methods=must_close_methods,
            is_aspect=is_aspect,
            is_ui=is_ui,
            dsp_mode=dsp_mode,
            decorators=list(decorators or ()),
            line=tok.line,
            col=tok.col,
            name_line=name_tok.line,
            name_col=name_tok.col,
        )

    def _parse_class_members(self, allow_abstract: bool = False) -> list:
        """Parse one class member declaration; a field declaration yields one per declarator."""
        leading = self._parse_annotation_bundle()
        if leading.must_close or leading.is_aspect or leading.has_effect_decl:
            ann = "@must_close" if leading.must_close else ("@aspect" if leading.is_aspect else "@effect")
            raise self._error(f"{ann} cannot be applied to class members")
        tok = self._peek()
        if self._starts_record_body():
            raise self._error("Anonymous struct and union members are only allowed in struct and union declarations")
        if tok.type == TokenKind.PUBLIC:
            access = "public"
            self._advance()
        elif tok.type == TokenKind.PRIVATE:
            access = "private"
            self._advance()
        elif tok.type in (TokenKind.CLASS, TokenKind.STATIC):
            access = "class"
            self._advance()
        else:
            raise self._error(f"Expected access specifier (public/private/static), got '{tok.value}'")
        private_static = False
        if access != "class" and self._check(TokenKind.CLASS, TokenKind.STATIC):
            # `public class` and `private class` (or `static`) declare a static member with that visibility.
            private_static = access == "private"
            access = "class"
            self._advance()
        members = self._parse_class_member_body(tok, access, allow_abstract, leading)
        for member in members:
            member.is_private_static = private_static
        return members

    def _parse_class_member_body(
        self, tok, access: str, allow_abstract: bool, leading: AnnotationBundle | None = None
    ) -> list:
        """Parse a class member after its access specifier."""
        if self._starts_record_body():
            raise self._error("Anonymous struct and union members are only allowed in struct and union declarations")
        is_abstract_method = False
        if allow_abstract and self._check(TokenKind.ABSTRACT):
            is_abstract_method = True
            self._advance()

        is_override = bool(self._match(TokenKind.OVERRIDE))
        self._refuse_field_annotation()
        bundle = self._parse_annotation_bundle(leading)
        if bundle.must_close or bundle.is_aspect or bundle.has_effect_decl:
            ann = "@must_close" if bundle.must_close else ("@aspect" if bundle.is_aspect else "@effect")
            raise self._error(f"{ann} cannot be applied to class members")
        gpu = bundle.gpu
        is_realtime = bundle.is_realtime
        dsp_mode = bundle.dsp_mode
        is_ui = bundle.is_ui
        ui_blocking = bundle.ui_blocking
        ui_effect = bundle.ui_effect
        is_nothrow = bundle.is_nothrow
        is_noalloc = bundle.is_noalloc
        is_alloc_arena = bundle.is_alloc_arena
        requires_clauses = bundle.requires_clauses
        ensures_clauses = bundle.ensures_clauses
        is_state = bundle.is_state
        decorators = bundle.decorators
        keep_return = bool(self._match(TokenKind.KEEP))
        is_weak = False
        if self._is_weak_decl_start(allow_member_forms=True):
            is_weak = True
            self._advance()
            if is_state:
                raise self._error("weak cannot be combined with @state")
            if keep_return:
                raise self._error("weak cannot be combined with 'keep'")
        type_expr = self._parse_type_expr()

        if self._is_function_pointer_declarator(self.pos):
            if is_weak:
                raise self._error("weak can only be applied to fields or variables")
            if is_override:
                raise self._error("override can only be applied to non-constructor methods")
            if bundle.has_function_annotations():
                raise self._error(
                    f"{bundle.first_function_annotation_name()} cannot be applied to fields or properties"
                )
            specifier = self._declarator_specifier(type_expr)
            name_tok, type_expr = self._parse_function_pointer_declarator(type_expr, name=True)
            assert name_tok is not None
            return self._parse_field_decls(
                access, type_expr, name_tok, tok, specifier, is_state=is_state, decorators=decorators
            )
        if self._check(TokenKind.LPAREN):
            if is_weak:
                raise self._error("weak can only be applied to fields or variables")
            if is_override:
                raise self._error("override can only be applied to non-constructor methods")
            if is_state:
                raise self._error("@state can only be applied to variables or fields")
            return [
                self._parse_method_rest(
                    access,
                    type_expr,
                    type_expr.base,
                    gpu,
                    is_realtime,
                    tok.line,
                    tok.col,
                    type_expr.line,
                    type_expr.col,
                    is_constructor=True,
                    is_abstract=is_abstract_method,
                    keep_return=keep_return,
                    dsp_mode=dsp_mode,
                    is_ui=is_ui,
                    ui_blocking=ui_blocking,
                    ui_effect=ui_effect,
                    is_nothrow=is_nothrow,
                    is_noalloc=is_noalloc,
                    is_alloc_arena=is_alloc_arena,
                    requires_clauses=requires_clauses,
                    ensures_clauses=ensures_clauses,
                    decorators=decorators,
                )
            ]

        name_tok = self._expect(TokenKind.IDENT, "member name")
        name = name_tok.value
        if name == "operator":
            op_tok = self._peek()
            if (
                op_tok.type == TokenKind.LBRACKET
                and self._peek(1).type == TokenKind.RBRACKET
                and self._peek(2).type == TokenKind.LPAREN
            ):
                raise ParseError(
                    "Operator overloading is restricted to algebraic operators (+, -, *, /, unary -); 'operator[]' is not allowed",
                    op_tok.line,
                    op_tok.col,
                )
            if op_tok.type in self._ALGEBRAIC_OP_TOKENS and self._peek(1).type == TokenKind.LPAREN:
                if is_weak:
                    raise self._error("weak can only be applied to fields or variables")
                if is_state:
                    raise self._error("@state can only be applied to variables or fields")
                self._advance()
                base_op_name = self._ALGEBRAIC_OP_TOKENS[op_tok.type]
                method = self._parse_method_rest(
                    access,
                    type_expr,
                    base_op_name,
                    gpu,
                    is_realtime,
                    tok.line,
                    tok.col,
                    name_tok.line,
                    name_tok.col,
                    is_abstract=is_abstract_method,
                    is_override=is_override,
                    keep_return=keep_return,
                    dsp_mode=dsp_mode,
                    is_ui=is_ui,
                    ui_blocking=ui_blocking,
                    ui_effect=ui_effect,
                    is_nothrow=is_nothrow,
                    is_noalloc=is_noalloc,
                    is_alloc_arena=is_alloc_arena,
                    requires_clauses=requires_clauses,
                    ensures_clauses=ensures_clauses,
                    decorators=decorators,
                )
                if access == "class":
                    if len(method.params) != 2:
                        raise ParseError(
                            f"Static algebraic 'operator{op_tok.value}' expects 2 parameters, got {len(method.params)}",
                            op_tok.line,
                            op_tok.col,
                        )
                    t0 = self._operator_type_tag(method.params[0].type)
                    t1 = self._operator_type_tag(method.params[1].type)
                    method.name = f"{base_op_name}__static__{t0}__{t1}"
                else:
                    if op_tok.type == TokenKind.MINUS and len(method.params) == 0:
                        method.name = "op_neg"
                    elif len(method.params) != 1:
                        raise ParseError(
                            f"Algebraic 'operator{op_tok.value}' expects 1 parameter (or 0 for unary 'operator-'), got {len(method.params)}",
                            op_tok.line,
                            op_tok.col,
                        )
                return [method]
            if op_tok.type in self._DISALLOWED_OVERLOAD_TOKENS and self._peek(1).type == TokenKind.LPAREN:
                raise ParseError(
                    f"Operator overloading is restricted to algebraic operators (+, -, *, /, unary -); 'operator{op_tok.value}' is not allowed",
                    op_tok.line,
                    op_tok.col,
                )
        if self._check(TokenKind.LT, TokenKind.LPAREN):
            if is_weak:
                raise self._error("weak can only be applied to fields or variables")
            if is_state:
                raise self._error("@state can only be applied to variables or fields")
            return [
                self._parse_method_rest(
                    access,
                    type_expr,
                    name,
                    gpu,
                    is_realtime,
                    tok.line,
                    tok.col,
                    name_tok.line,
                    name_tok.col,
                    is_abstract=is_abstract_method,
                    is_override=is_override,
                    keep_return=keep_return,
                    dsp_mode=dsp_mode,
                    is_ui=is_ui,
                    ui_blocking=ui_blocking,
                    ui_effect=ui_effect,
                    is_nothrow=is_nothrow,
                    is_noalloc=is_noalloc,
                    is_alloc_arena=is_alloc_arena,
                    requires_clauses=requires_clauses,
                    ensures_clauses=ensures_clauses,
                    decorators=decorators,
                )
            ]
        if is_override:
            raise self._error("override can only be applied to non-constructor methods")
        if bundle.has_function_annotations():
            raise self._error(f"{bundle.first_function_annotation_name()} cannot be applied to fields or properties")
        specifier = self._declarator_specifier(type_expr)
        self._parse_declarator_array_suffix(type_expr)
        if self._check(TokenKind.LBRACE) and self._is_property_start():
            if is_weak:
                raise self._error("weak can only be applied to fields or variables")
            if is_state:
                raise self._error("@state can only be applied to variables or fields")
            return [
                self._parse_property(
                    access,
                    type_expr,
                    name,
                    tok.line,
                    tok.col,
                    name_tok.line,
                    name_tok.col,
                    decorators=decorators,
                )
            ]

        return self._parse_field_decls(
            access, type_expr, name_tok, tok, specifier, is_state=is_state, is_weak=is_weak, decorators=decorators
        )

    def _parse_field_decls(
        self,
        access,
        type_expr,
        name_tok,
        tok,
        specifier,
        *,
        is_state: bool = False,
        is_weak: bool = False,
        decorators: list[Decorator] | None = None,
    ) -> list[FieldDecl]:
        """`public int x, y;` declares one field per declarator, each with its
        own initializer; the access specifier is copied to every one."""
        declarators = self._parse_declarators(type_expr, name_tok, tok, specifier=specifier)
        self._expect(TokenKind.SEMICOLON)
        return [
            FieldDecl(
                access=access,
                type=declarator.type,
                name=declarator.name,
                initializer=declarator.initializer,
                is_state=is_state,
                is_weak=is_weak,
                decorators=list(decorators or ()),
                line=declarator.line,
                col=declarator.col,
                name_line=declarator.name_line,
                name_col=declarator.name_col,
            )
            for declarator in declarators
        ]

    def _parse_method_rest(
        self,
        access,
        return_type,
        name,
        gpu,
        is_realtime,
        line,
        col,
        name_line,
        name_col,
        is_abstract: bool = False,
        keep_return: bool = False,
        is_constructor: bool = False,
        is_override: bool = False,
        dsp_mode: str = "",
        is_ui: bool = False,
        ui_blocking: bool = False,
        ui_effect: str = "",
        is_nothrow: bool = False,
        is_noalloc: bool = False,
        is_alloc_arena: bool = False,
        requires_clauses: list | None = None,
        ensures_clauses: list | None = None,
        decorators: list[Decorator] | None = None,
    ) -> MethodDecl:
        generic_params, generic_value_params = self._parse_generic_param_list()
        self._expect(TokenKind.LPAREN)
        params = self._parse_param_list()
        self._expect(TokenKind.RPAREN)
        self._claim_gpu_parameters(params, gpu)
        if is_abstract:
            self._expect(TokenKind.SEMICOLON)
            body = None
        else:
            body = self._parse_block()
        return MethodDecl(
            access=access,
            return_type=return_type,
            name=name,
            is_constructor=is_constructor,
            generic_params=generic_params,
            generic_value_params=generic_value_params,
            params=params,
            body=body,
            gpu=gpu,
            is_realtime=is_realtime,
            dsp_mode=dsp_mode,
            is_ui=is_ui,
            ui_blocking=ui_blocking,
            ui_effect=ui_effect,
            is_nothrow=is_nothrow,
            is_noalloc=is_noalloc,
            is_alloc_arena=is_alloc_arena,
            requires_clauses=list(requires_clauses or ()),
            ensures_clauses=list(ensures_clauses or ()),
            is_abstract=is_abstract,
            is_override=is_override,
            keep_return=keep_return,
            decorators=list(decorators or ()),
            line=line,
            col=col,
            name_line=name_line,
            name_col=name_col,
        )

    def _is_property_start(self) -> bool:
        """Check if '{' starts a property definition (contains 'get' or 'set')."""
        save = self.pos
        self.pos += 1
        tok = self.tokens[self.pos] if self.pos < len(self.tokens) else self.tokens[-1]
        result = tok.type == TokenKind.IDENT and tok.value in ("get", "set")
        self.pos = save
        return result

    def _parse_property(
        self,
        access,
        type_expr,
        name,
        line,
        col,
        name_line=0,
        name_col=0,
        decorators: list[Decorator] | None = None,
    ) -> PropertyDecl:
        """Parse C#-style property: type name { get; set; } or { get { ... } set { ... } }"""
        self._expect(TokenKind.LBRACE)
        has_getter = False
        has_setter = False
        getter_body = None
        setter_body = None

        while not self._check(TokenKind.RBRACE) and not self._at_end():
            tok = self._peek()
            if tok.type == TokenKind.IDENT and tok.value == "get":
                if has_getter:
                    raise self._error("Property cannot declare 'get' more than once")
                self._advance()
                has_getter = True
                if self._match(TokenKind.SEMICOLON):
                    getter_body = None
                elif self._check(TokenKind.LBRACE):
                    getter_body = self._parse_block()
                else:
                    raise self._error("Expected ';' or '{' after 'get'")
            elif tok.type == TokenKind.IDENT and tok.value == "set":
                if has_setter:
                    raise self._error("Property cannot declare 'set' more than once")
                self._advance()
                has_setter = True
                if self._match(TokenKind.SEMICOLON):
                    setter_body = None
                elif self._check(TokenKind.LBRACE):
                    setter_body = self._parse_block()
                else:
                    raise self._error("Expected ';' or '{' after 'set'")
            else:
                raise self._error(f"Expected 'get' or 'set' in property, got '{tok.value}'")

        self._expect(TokenKind.RBRACE)
        return PropertyDecl(
            access=access,
            type=type_expr,
            name=name,
            has_getter=has_getter,
            has_setter=has_setter,
            getter_body=getter_body,
            setter_body=setter_body,
            decorators=list(decorators or ()),
            line=line,
            col=col,
            name_line=name_line,
            name_col=name_col,
        )

    # ---- Enum declaration ----

    def _parse_enum_decl(self, decorators: list[Decorator] | None = None) -> EnumDecl:
        tok = self._expect(TokenKind.ENUM)
        name = ""
        name_line, name_col = tok.line, tok.col
        if self._check(TokenKind.IDENT):
            name_tok = self._advance()
            name = name_tok.value
            name_line, name_col = name_tok.line, name_tok.col
        values = self._parse_enum_values()
        self._expect(TokenKind.SEMICOLON)
        return EnumDecl(
            name=name,
            values=values,
            decorators=list(decorators or ()),
            line=tok.line,
            col=tok.col,
            name_line=name_line,
            name_col=name_col,
        )

    def _parse_enum_values(self) -> list[EnumValue]:
        self._expect(TokenKind.LBRACE)
        values = []
        while not self._check(TokenKind.RBRACE) and not self._at_end():
            doc = self._doc_before()
            vname_tok = self._expect(TokenKind.IDENT, "enum value")
            vname = vname_tok.value
            vval = None
            if self._match(TokenKind.EQ):
                vval = self._parse_expr()
            values.append(EnumValue(name=vname, value=vval, line=vname_tok.line, col=vname_tok.col))
            self._document(doc, values[-1:])
            if not self._match(TokenKind.COMMA):
                break
        self._expect(TokenKind.RBRACE)
        return values

    # ---- Rich enum declaration ----

    def _parse_rich_enum_decl(self, decorators: list[Decorator] | None = None) -> RichEnumDecl:
        """Parse: enum class Name { Variant1(type1 name1), Variant2, ... }"""
        tok = self._expect(TokenKind.ENUM)
        self._expect(TokenKind.CLASS)
        name_tok = self._expect(TokenKind.IDENT, "enum name")
        name = name_tok.value
        self._expect(TokenKind.LBRACE)
        variants = []
        while not self._check(TokenKind.RBRACE) and not self._at_end():
            doc = self._doc_before()
            vname_tok = self._expect(TokenKind.IDENT, "variant name")
            vname = vname_tok.value
            params = []
            if self._match(TokenKind.LPAREN):
                if not self._check(TokenKind.RPAREN):
                    params = self._parse_param_list()
                self._expect(TokenKind.RPAREN)
            variants.append(RichEnumVariant(name=vname, params=params, line=vname_tok.line, col=vname_tok.col))
            self._document(doc, variants[-1:])
            if not self._match(TokenKind.COMMA):
                break
        self._expect(TokenKind.RBRACE)
        return RichEnumDecl(
            name=name,
            variants=variants,
            decorators=list(decorators or ()),
            line=tok.line,
            col=tok.col,
            name_line=name_tok.line,
            name_col=name_tok.col,
        )

    # ---- Typedef declaration ----

    def _parse_typedef_decls(self) -> list:
        """``typedef int A, *B;`` declares one alias per declarator, ``*`` bound to each."""
        tok = self._expect(TokenKind.TYPEDEF)
        if self._peek().type in (TokenKind.STRUCT, TokenKind.UNION, TokenKind.ENUM) and (
            self._peek(1).type == TokenKind.LBRACE
            or (self._peek(1).type == TokenKind.IDENT and self._peek(2).type == TokenKind.LBRACE)
        ):
            return self._parse_typedef_record(tok)
        original = self._parse_type_expr()
        specifier = self._declarator_specifier(original)
        if self._is_function_pointer_declarator(self.pos):
            alias_tok, original = self._parse_function_pointer_declarator(original, name=True, array_suffix=False)
            assert alias_tok is not None
        else:
            alias_tok = self._expect(TokenKind.IDENT, "typedef alias")
            if self._check(TokenKind.LPAREN):
                raise self._error(FUNCTION_TYPE_TYPEDEF)
            self._parse_declarator_array_suffix(original)
        declarators = self._parse_declarators(
            original,
            alias_tok,
            tok,
            initializers=False,
            array_suffixes=True,
            function_pointer_array_suffixes=False,
            specifier=specifier,
        )
        self._expect(TokenKind.SEMICOLON)
        if not specifier.is_array:
            for declarator in declarators:
                if declarator.type.is_array and declarator.type.array_size is None:
                    raise ParseError(
                        f"Typedef '{declarator.name}' requires an array bound; write 'typedef T[] {declarator.name};' for a pointer-valued array",
                        declarator.name_line or declarator.line,
                        declarator.name_col or declarator.col,
                    )
        return [
            TypedefDecl(
                original=declarator.type,
                alias=declarator.name,
                line=declarator.line,
                col=declarator.col,
                name_line=declarator.name_line,
                name_col=declarator.name_col,
            )
            for declarator in declarators
        ]

    # ---- Function or variable declaration ----

    def _parse_function_or_var_decl(
        self,
        gpu: GpuStage | None = None,
        *,
        is_realtime: bool = False,
        dsp_mode: str = "",
        is_ui: bool = False,
        ui_blocking: bool = False,
        ui_effect: str = "",
        is_nothrow: bool = False,
        is_noalloc: bool = False,
        is_alloc_arena: bool = False,
        requires_clauses: list | None = None,
        ensures_clauses: list | None = None,
        keep_return: bool = False,
        is_state: bool = False,
        decorators: list[Decorator] | None = None,
    ) -> list:
        """Disambiguate function vs variables at top level."""
        start = self._peek()
        is_gpu = gpu is not None
        has_effect = is_nothrow or is_noalloc or is_alloc_arena
        has_contract = bool(requires_clauses) or bool(ensures_clauses)
        is_weak = False
        if self._is_weak_decl_start(allow_member_forms=True):
            is_weak = True
            self._advance()
            if is_state:
                raise self._error("weak cannot be combined with @state")
            if keep_return:
                raise self._error("weak cannot be combined with 'keep'")

        if self._check(TokenKind.VAR):
            if is_weak:
                raise self._error("weak cannot be combined with 'var'; specify an explicit nullable type")
            if is_gpu or is_realtime or dsp_mode or is_ui or ui_effect or has_effect or has_contract or decorators:
                annotation = (
                    "@gpu"
                    if is_gpu
                    else (
                        "@realtime"
                        if is_realtime
                        else (
                            ("@dsp" if dsp_mode == "graph" else f"@dsp({dsp_mode})")
                            if dsp_mode
                            else (
                                "@ui"
                                if is_ui
                                else (
                                    "@blocking"
                                    if ui_effect
                                    else (
                                        "@nothrow"
                                        if is_nothrow
                                        else (
                                            "@noalloc"
                                            if is_noalloc
                                            else (
                                                "@alloc"
                                                if is_alloc_arena
                                                else (
                                                    "@requires"
                                                    if requires_clauses
                                                    else ("@ensures" if ensures_clauses else f"@{decorators[0].name}")
                                                )
                                            )
                                        )
                                    )
                                )
                            )
                        )
                    )
                )
                raise self._error(f"{annotation} cannot be applied to variables")
            self._advance()
            name_tok = self._expect(TokenKind.IDENT, "variable name")
            name = name_tok.value
            self._expect(TokenKind.EQ, "'=' (var requires an initializer)")
            init = self._parse_expr()
            self._refuse_var_declarators()
            self._expect(TokenKind.SEMICOLON)
            return [
                VarDeclStmt(
                    type=None,
                    name=name,
                    initializer=init,
                    is_state=is_state,
                    line=start.line,
                    col=start.col,
                    name_line=name_tok.line,
                    name_col=name_tok.col,
                )
            ]

        type_expr = self._parse_type_expr()
        specifier = self._declarator_specifier(type_expr)
        function_pointer = self._is_function_pointer_declarator(self.pos)
        name_tok, type_expr = self._parse_declarator_name(type_expr, "name")
        name = name_tok.value

        if self._check(TokenKind.LPAREN) and not function_pointer:
            if is_weak:
                raise self._error("weak can only be applied to fields or variables")
            if is_state:
                raise self._error("@state can only be applied to variables or fields")
            self._expect(TokenKind.LPAREN)
            params = self._parse_param_list(allow_unnamed=True)
            self._expect(TokenKind.RPAREN)
            self._claim_gpu_parameters(params, gpu)
            if self._check(TokenKind.COMMA):
                raise ParseError(FUNCTION_BESIDE_DECLARATORS.format(name), name_tok.line, name_tok.col)
            if self._match(TokenKind.SEMICOLON):
                return [
                    FunctionDecl(
                        return_type=type_expr,
                        name=name,
                        params=params,
                        body=None,
                        gpu=gpu,
                        is_realtime=is_realtime,
                        dsp_mode=dsp_mode,
                        is_ui=is_ui,
                        ui_blocking=ui_blocking,
                        ui_effect=ui_effect,
                        is_nothrow=is_nothrow,
                        is_noalloc=is_noalloc,
                        is_alloc_arena=is_alloc_arena,
                        requires_clauses=list(requires_clauses or ()),
                        ensures_clauses=list(ensures_clauses or ()),
                        keep_return=keep_return,
                        decorators=list(decorators or ()),
                        line=start.line,
                        col=start.col,
                        name_line=name_tok.line,
                        name_col=name_tok.col,
                    )
                ]
            if self._check(TokenKind.LBRACE):
                self._refuse_unnamed_definition(params)
            body = self._parse_block()
            return [
                FunctionDecl(
                    return_type=type_expr,
                    name=name,
                    params=params,
                    body=body,
                    gpu=gpu,
                    is_realtime=is_realtime,
                    dsp_mode=dsp_mode,
                    is_ui=is_ui,
                    ui_blocking=ui_blocking,
                    ui_effect=ui_effect,
                    is_nothrow=is_nothrow,
                    is_noalloc=is_noalloc,
                    is_alloc_arena=is_alloc_arena,
                    requires_clauses=list(requires_clauses or ()),
                    ensures_clauses=list(ensures_clauses or ()),
                    keep_return=keep_return,
                    decorators=list(decorators or ()),
                    line=start.line,
                    col=start.col,
                    name_line=name_tok.line,
                    name_col=name_tok.col,
                )
            ]
        if is_gpu or is_realtime or dsp_mode or is_ui or ui_effect or has_effect or has_contract or decorators:
            annotation = (
                "@gpu"
                if is_gpu
                else "@realtime"
                if is_realtime
                else ("@dsp" if dsp_mode == "graph" else f"@dsp({dsp_mode})")
                if dsp_mode
                else "@ui"
                if is_ui
                else "@blocking"
                if ui_effect
                else "@nothrow"
                if is_nothrow
                else "@noalloc"
                if is_noalloc
                else "@alloc"
                if is_alloc_arena
                else "@requires"
                if requires_clauses
                else ("@ensures" if ensures_clauses else f"@{decorators[0].name}")
            )
            raise self._error(f"{annotation} cannot be applied to variables")
        declarators = self._parse_declarators(type_expr, name_tok, start, specifier=specifier)
        if is_state:
            for decl in declarators:
                decl.is_state = True
        if is_weak:
            for decl in declarators:
                decl.is_weak = True
        self._expect(TokenKind.SEMICOLON)
        return declarators

    def _parse_block(self) -> Block:
        tok = self._expect(TokenKind.LBRACE)
        stmts = []
        while not self._check(TokenKind.RBRACE) and not self._at_end():
            # An empty statement inside a statement list produces nothing.
            if self._match(TokenKind.SEMICOLON):
                continue
            self._parse_block_item(stmts)
        self._expect(TokenKind.RBRACE)
        return Block(statements=stmts, line=tok.line, col=tok.col)

    def _parse_block_item(self, statements: list) -> None:
        """Append one block item; a declaration splices one statement per declarator."""
        if self._peek(1).type != TokenKind.COLON and self._is_var_decl_start():
            statements.extend(self._parse_var_decl_stmts())
        else:
            statements.append(self._parse_statement())

    def _parse_body(self) -> Block:
        """Parse the substatement of ``if``/``else``/``while``/C-``for``/``do``.

        A braced body is its own block. Any other statement is wrapped in a
        synthesized ``Block`` positioned at the statement's first token, so
        the body keeps exactly the scope a braced body has; an empty
        statement ``;`` becomes an empty ``Block`` positioned at the ``;``.
        Leading labels share that synthesized block with the substatement.
        A declaration is not a statement in C (C11 6.8), so it is refused as
        a body. ``for``-in, parallel ``for``, ``try``/``catch``/``finally``
        and ``switch`` keep requiring braces through ``_parse_block``.
        """
        tok = self._peek()
        if tok.type == TokenKind.LBRACE:
            return self._parse_block()
        statements = []
        while self._peek().type == TokenKind.IDENT and self._peek(1).type == TokenKind.COLON:
            statements.append(self._parse_statement())
        if self._match(TokenKind.SEMICOLON):
            return Block(statements=statements, line=tok.line, col=tok.col)
        if statements and self._check(TokenKind.RBRACE, TokenKind.EOF):
            raise self._error(f"Expected a statement after label '{statements[-1].name}'")
        if self._peek(1).type != TokenKind.COLON and self._is_var_decl_start():
            raise self._error("A declaration cannot be the body of a control statement; enclose it in braces")
        statements.append(self._parse_statement())
        return Block(statements=statements, line=tok.line, col=tok.col)

    def _parse_statement(self):
        tok = self._peek()
        self._refuse_field_annotation()
        if self._peek(1).type == TokenKind.COLON:
            if tok.type not in (TokenKind.CASE, TokenKind.DEFAULT) and (
                TokenVocabulary.canonical().keywords.get(tok.value) == tok.type
            ):
                raise ParseError(f"'{tok.value}' is a reserved word and cannot be used as a name", tok.line, tok.col)
            if tok.type == TokenKind.IDENT:
                name = self._expect(TokenKind.IDENT)
                self._expect(TokenKind.COLON)
                return LabelStmt(name=name.value, line=name.line, col=name.col)
        if tok.type == TokenKind.GOTO:
            self._advance()
            name = self._expect(TokenKind.IDENT)
            self._expect(TokenKind.SEMICOLON)
            return GotoStmt(name=name.value, name_line=name.line, name_col=name.col, line=tok.line, col=tok.col)

        if tok.type == TokenKind.LBRACE:
            return self._parse_block()
        if tok.type == TokenKind.RETURN:
            return self._parse_return_stmt()
        if tok.type == TokenKind.IF:
            return self._parse_if_stmt()
        if tok.type == TokenKind.WHILE:
            return self._parse_while_stmt()
        if tok.type == TokenKind.DO:
            return self._parse_do_while_stmt()
        if tok.type == TokenKind.FOR:
            return self._parse_for_stmt()
        if tok.type == TokenKind.PARALLEL:
            return self._parse_parallel_for_stmt()
        if tok.type == TokenKind.SWITCH:
            return self._parse_switch_stmt()
        if tok.type == TokenKind.BREAK:
            self._advance()
            self._expect(TokenKind.SEMICOLON)
            return BreakStmt(line=tok.line, col=tok.col)
        if tok.type == TokenKind.CONTINUE:
            self._advance()
            self._expect(TokenKind.SEMICOLON)
            return ContinueStmt(line=tok.line, col=tok.col)
        if tok.type == TokenKind.TRY:
            return self._parse_try_catch()
        if tok.type == TokenKind.THROW:
            return self._parse_throw()
        if tok.type == TokenKind.DELETE:
            self._advance()
            expr = self._parse_expr()
            self._expect(TokenKind.SEMICOLON)
            return DeleteStmt(expr=expr, line=tok.line, col=tok.col)
        if tok.type == TokenKind.RELEASE:
            self._advance()
            expr = self._parse_expr()
            self._expect(TokenKind.SEMICOLON)
            return ReleaseStmt(expr=expr, line=tok.line, col=tok.col)
        if tok.type == TokenKind.KEEP:
            self._advance()
            expr = self._parse_expr()
            self._expect(TokenKind.SEMICOLON)
            return KeepStmt(expr=expr, line=tok.line, col=tok.col)

        return self._parse_expr_stmt()

    # ---- Variable declaration detection ----

    def _is_var_decl_start(self, *, allow_comma_expr: bool = False) -> bool:
        """Lookahead to determine if current position starts a variable declaration."""
        tok = self._peek()

        if tok.type in (TokenKind.VAR, TokenKind.AT_STATE):
            return True
        if self._is_weak_decl_start(allow_comma_expr=allow_comma_expr):
            return True
        return self._lookahead_is_var_decl(allow_comma_expr=allow_comma_expr)

    def _is_weak_decl_start(
        self,
        *,
        allow_comma_expr: bool = False,
        allow_member_forms: bool = False,
    ) -> bool:
        """Recognize contextual 'weak' before a variable or class member declaration."""
        tok = self._peek()
        if tok.type != TokenKind.IDENT or tok.value != "weak":
            return False
        next_pos = self.pos + 1
        if next_pos >= len(self.tokens):
            return False
        next_kind = self.tokens[next_pos].type
        if next_kind in (TokenKind.VAR, TokenKind.AT_STATE):
            return True
        type_end = self._scan_type_expr(next_pos)
        if type_end is None or type_end >= len(self.tokens):
            return False
        if self._is_function_pointer_declarator(type_end):
            return allow_member_forms or self._is_function_pointer_declaration(
                type_end, allow_comma_expr=allow_comma_expr
            )
        if self.tokens[type_end].type != TokenKind.IDENT:
            return self._is_reserved_name(type_end) and self._token_kind_at(type_end + 1) in (
                TokenKind.EQ,
                TokenKind.SEMICOLON,
                TokenKind.LBRACKET,
                TokenKind.COMMA,
            )
        if self.tokens[type_end].value in self._DEFERRED_C_SPECIFIERS:
            return True
        after_name = type_end + 1
        if after_name >= len(self.tokens):
            return False
        terminators = (
            TokenKind.EQ,
            TokenKind.SEMICOLON,
            TokenKind.LBRACKET,
            TokenKind.COMMA,
        )
        if allow_member_forms:
            terminators = (*terminators, TokenKind.LPAREN, TokenKind.LT, TokenKind.LBRACE)
        return self.tokens[after_name].type in terminators

    def _lookahead_is_var_decl(self, *, allow_comma_expr: bool = False) -> bool:
        """Recognize a complete type, name, and declaration boundary."""
        type_end = self._scan_type_expr(self.pos)
        if type_end is None or type_end >= len(self.tokens):
            return False
        if self._is_function_pointer_declarator(type_end):
            return self._is_function_pointer_declaration(type_end, allow_comma_expr=allow_comma_expr)
        if self.tokens[type_end].type != TokenKind.IDENT:
            # `int string = 0;` is a declaration the name check refuses;
            # `int function(...)` stays a verbose lambda.
            return self._is_reserved_name(type_end) and self._token_kind_at(type_end + 1) in (
                TokenKind.EQ,
                TokenKind.SEMICOLON,
                TokenKind.LBRACKET,
                TokenKind.COMMA,
            )
        if self.tokens[type_end].value in self._DEFERRED_C_SPECIFIERS:
            return True
        after_name = type_end + 1
        if after_name >= len(self.tokens):
            return False
        return self.tokens[after_name].type in (
            TokenKind.EQ,
            TokenKind.SEMICOLON,
            TokenKind.LBRACKET,
            TokenKind.COMMA,
        )

    # ---- Variable declaration ----

    def _parse_var_decl_stmts(self) -> list[VarDeclStmt]:
        """Parse one block-scope declaration into one statement per declarator."""
        tok = self._peek()
        declarators = self._parse_declaration_head(tok)
        self._expect(TokenKind.SEMICOLON)
        return declarators

    def _parse_declaration_head(self, tok: Token) -> list[VarDeclStmt]:
        """Parse a block-scope or C-for declaration up to its terminator."""
        is_state = bool(self._match(TokenKind.AT_STATE))
        is_weak = False
        if self._is_weak_decl_start():
            is_weak = True
            self._advance()
            if is_state or self._check(TokenKind.AT_STATE):
                raise self._error("weak cannot be combined with @state")
        if self._check(TokenKind.VAR):
            if is_weak:
                raise self._error("weak cannot be combined with 'var'; specify an explicit nullable type")
            self._advance()
            name_tok = self._expect(TokenKind.IDENT, "variable name")
            name = name_tok.value
            self._expect(TokenKind.EQ, "'=' (var requires an initializer)")
            init = self._parse_expr()
            self._refuse_var_declarators()
            return [
                VarDeclStmt(
                    type=None,
                    name=name,
                    initializer=init,
                    is_state=is_state,
                    line=tok.line,
                    col=tok.col,
                    name_line=name_tok.line,
                    name_col=name_tok.col,
                )
            ]

        type_expr = self._parse_type_expr()
        specifier = self._declarator_specifier(type_expr)
        name_tok, type_expr = self._parse_declarator_name(type_expr, "variable name")
        declarators = self._parse_declarators(type_expr, name_tok, tok, specifier=specifier)
        if is_state:
            for decl in declarators:
                decl.is_state = True
        if is_weak:
            for decl in declarators:
                decl.is_weak = True
        return declarators

    def _parse_return_stmt(self) -> ReturnStmt:
        tok = self._expect(TokenKind.RETURN)
        value = None
        if not self._check(TokenKind.SEMICOLON):
            value = self._parse_expr()
        self._expect(TokenKind.SEMICOLON)
        return ReturnStmt(value=value, line=tok.line, col=tok.col)

    def _parse_if_stmt(self) -> IfStmt:
        tok = self._expect(TokenKind.IF)
        self._expect(TokenKind.LPAREN)
        condition = self._parse_expr()
        self._expect(TokenKind.RPAREN)
        then_block = self._parse_body()
        else_block = None
        if self._match(TokenKind.ELSE):
            if self._check(TokenKind.IF):
                else_block = ElseIf(if_stmt=self._parse_if_stmt())
            else:
                else_block = ElseBlock(body=self._parse_body())
        return IfStmt(condition=condition, then_block=then_block, else_block=else_block, line=tok.line, col=tok.col)

    def _parse_while_stmt(self) -> WhileStmt:
        tok = self._expect(TokenKind.WHILE)
        self._expect(TokenKind.LPAREN)
        condition = self._parse_expr()
        self._expect(TokenKind.RPAREN)
        body = self._parse_body()
        return WhileStmt(condition=condition, body=body, line=tok.line, col=tok.col)

    def _parse_do_while_stmt(self) -> DoWhileStmt:
        tok = self._expect(TokenKind.DO)
        body = self._parse_body()
        self._expect(TokenKind.WHILE)
        self._expect(TokenKind.LPAREN)
        condition = self._parse_expr()
        self._expect(TokenKind.RPAREN)
        self._expect(TokenKind.SEMICOLON)
        return DoWhileStmt(body=body, condition=condition, line=tok.line, col=tok.col)

    def _parse_for_stmt(self):
        """Disambiguate for-in vs C for."""
        tok = self._expect(TokenKind.FOR)

        # for-in: 'for' IDENT 'in' expr block
        if self._check(TokenKind.IDENT) and self._peek(1).type == TokenKind.IN:
            var_name = self._advance().value
            self._expect(TokenKind.IN)
            iterable = self._parse_expr()
            body = self._parse_block()
            return ForInStmt(var_name=var_name, iterable=iterable, body=body, line=tok.line, col=tok.col)

        # for-in (map): 'for' IDENT ',' IDENT 'in' expr block
        if (
            self._check(TokenKind.IDENT)
            and self._peek(1).type == TokenKind.COMMA
            and self._peek(2).type == TokenKind.IDENT
            and self._peek(3).type == TokenKind.IN
        ):
            var_name = self._advance().value
            self._expect(TokenKind.COMMA)
            var_name2 = self._advance().value
            self._expect(TokenKind.IN)
            iterable = self._parse_expr()
            body = self._parse_block()
            return ForInStmt(
                var_name=var_name, var_name2=var_name2, iterable=iterable, body=body, line=tok.line, col=tok.col
            )

        # C for: 'for' '(' init ';' cond ';' update ')' block
        self._expect(TokenKind.LPAREN)

        init = None
        if not self._check(TokenKind.SEMICOLON):
            if self._is_var_decl_start(allow_comma_expr=True):
                init = ForInitVar(declarations=self._parse_declaration_head(self._peek()))
            else:
                init = ForInitExpr(expression=self._parse_for_header_expr())
        self._expect(TokenKind.SEMICOLON)

        condition = None
        if not self._check(TokenKind.SEMICOLON):
            condition = self._parse_expr()
        self._expect(TokenKind.SEMICOLON)

        update = None
        if not self._check(TokenKind.RPAREN):
            update = self._parse_for_header_expr()
        self._expect(TokenKind.RPAREN)

        body = self._parse_body()
        return CForStmt(init=init, condition=condition, update=update, body=body, line=tok.line, col=tok.col)

    def _parse_for_header_expr(self):
        """A C-``for`` initializer or update: C's comma operator (D19 row 19).

        Two or more operands become a ``CommaExpr`` positioned at its first
        operand; a single operand stays a plain expression. The condition and
        every other position keep ``(a, b)`` a tuple.
        """
        first = self._parse_expr()
        if not self._check(TokenKind.COMMA):
            return first
        elements = [first]
        while self._match(TokenKind.COMMA):
            elements.append(self._parse_expr())
        return CommaExpr(elements=elements, line=first.line, col=first.col)

    def _parse_parallel_for_stmt(self) -> ParallelForStmt:
        tok = self._expect(TokenKind.PARALLEL)
        self._expect(TokenKind.FOR)
        var_name = self._expect(TokenKind.IDENT, "loop variable").value
        self._expect(TokenKind.IN)
        iterable = self._parse_expr()
        body = self._parse_block()
        return ParallelForStmt(var_name=var_name, iterable=iterable, body=body, line=tok.line, col=tok.col)

    def _parse_switch_stmt(self) -> SwitchStmt:
        tok = self._expect(TokenKind.SWITCH)
        self._expect(TokenKind.LPAREN)
        value = self._parse_expr()
        self._expect(TokenKind.RPAREN)
        self._expect(TokenKind.LBRACE)
        cases = []
        while not self._check(TokenKind.RBRACE) and not self._at_end():
            cases.append(self._parse_case_clause())
        self._expect(TokenKind.RBRACE)
        return SwitchStmt(value=value, cases=cases, line=tok.line, col=tok.col)

    def _parse_case_clause(self) -> CaseClause:
        tok = self._peek()
        value = None
        if self._match(TokenKind.CASE):
            value = self._parse_expr()
        elif self._match(TokenKind.DEFAULT):
            value = None
        else:
            raise self._error(f"Expected 'case' or 'default', got '{tok.value}'")
        self._expect(TokenKind.COLON)
        body = []
        while not self._check(TokenKind.CASE, TokenKind.DEFAULT, TokenKind.RBRACE) and not self._at_end():
            if self._match(TokenKind.SEMICOLON):
                continue
            self._parse_block_item(body)
        return CaseClause(value=value, body=body, line=tok.line, col=tok.col)

    def _parse_try_catch(self) -> TryCatchStmt:
        tok = self._expect(TokenKind.TRY)
        try_block = self._parse_block()
        catch_var = ""
        catch_type = None
        catch_block = None
        if self._match(TokenKind.CATCH):
            self._expect(TokenKind.LPAREN)
            if self._is_type_start(self._peek()) and self._peek(1).type == TokenKind.IDENT:
                catch_type = self._parse_type_expr()  # optional type annotation
            catch_var = self._expect(TokenKind.IDENT, "catch variable").value
            self._expect(TokenKind.RPAREN)
            catch_block = self._parse_block()
        finally_block = None
        if self._match(TokenKind.FINALLY):
            finally_block = self._parse_block()
        if catch_block is None and finally_block is None:
            raise self._error("Expected 'catch' or 'finally' after try block")
        return TryCatchStmt(
            try_block=try_block,
            catch_var=catch_var,
            catch_type=catch_type,
            catch_block=catch_block,
            finally_block=finally_block,
            line=tok.line,
            col=tok.col,
        )

    def _parse_throw(self) -> ThrowStmt:
        tok = self._expect(TokenKind.THROW)
        expr = self._parse_expr()
        self._expect(TokenKind.SEMICOLON)
        return ThrowStmt(expr=expr, line=tok.line, col=tok.col)

    def _parse_expr_stmt(self) -> ExprStmt:
        tok = self._peek()
        expr = self._parse_expr()
        self._expect(TokenKind.SEMICOLON)
        return ExprStmt(expr=expr, line=tok.line, col=tok.col)

    def _parse_expr(self):
        return self._parse_assignment()

    _ASSIGNMENT_OPERATORS = frozenset(
        {
            TokenKind.EQ,
            TokenKind.PLUS_EQ,
            TokenKind.MINUS_EQ,
            TokenKind.STAR_EQ,
            TokenKind.SLASH_EQ,
            TokenKind.PERCENT_EQ,
            TokenKind.AMP_EQ,
            TokenKind.PIPE_EQ,
            TokenKind.CARET_EQ,
            TokenKind.LT_LT_EQ,
            TokenKind.GT_GT_EQ,
        }
    )

    def _parse_assignment(self):
        return self._finish_assignment(self._parse_ternary())

    def _finish_assignment(self, expression):
        if self._peek().type not in self._ASSIGNMENT_OPERATORS:
            return expression
        targets = []
        while self._peek().type in self._ASSIGNMENT_OPERATORS:
            targets.append((expression, self._advance().value))
            expression = self._parse_ternary()
        for target, operator in reversed(targets):
            expression = AssignExpr(target=target, op=operator, value=expression, line=target.line, col=target.col)
        return expression

    def _parse_ternary(self):
        return self._finish_ternary(self._parse_binary())

    def _finish_ternary(self, expr):
        if self._match(TokenKind.QUESTION):
            true_expr = self._parse_expr()
            self._expect(TokenKind.COLON)
            false_expr = self._parse_ternary()
            return TernaryExpr(condition=expr, true_expr=true_expr, false_expr=false_expr, line=expr.line, col=expr.col)
        return expr

    def _binary_precedence_here(self, operators) -> int:
        tok_type = self._peek().type
        if self._stop_at_gt and tok_type in (TokenKind.GT, TokenKind.GT_EQ, TokenKind.GT_GT):
            if not any(op.type == TokenKind.LPAREN for op in operators):
                return 0
        return BINARY_PRECEDENCE.get(tok_type, 0)

    def _parse_binary(self):
        if self._plain_expression_group():
            return self._parse_binary_tail([self._advance()], [])
        left = self._parse_unary()
        if not self._binary_precedence_here(()):
            return left
        return self._parse_binary_tail([self._advance()], [left])

    def _parse_binary_tail(self, operators, left_operands):
        # A group marker keeps its inner operators from binding an outer operand.
        while True:
            while self._plain_expression_group():
                operators.append(self._advance())
            value = self._parse_unary()
            while True:
                precedence = self._binary_precedence_here(operators)
                while (
                    operators
                    and operators[-1].type != TokenKind.LPAREN
                    and BINARY_PRECEDENCE[operators[-1].type] >= precedence
                ):
                    operator = operators.pop()
                    left = left_operands.pop()
                    value = BinaryExpr(left=left, op=operator.value, right=value, line=left.line, col=left.col)
                if precedence:
                    left_operands.append(value)
                    operators.append(self._advance())
                    break
                if not operators:
                    return value
                opening = operators.pop()
                value = self._finish_assignment(self._finish_ternary(value))
                value = self._parse_postfix_tail(self._finish_group(opening, value))

    def _plain_expression_group(self) -> bool:
        if not self._check(TokenKind.LPAREN) or self._is_cast():
            return False
        self._refuse_member_of_type_name()
        return not self._is_arrow_lambda() and not (self._is_type_start(self._peek()) and self._is_verbose_lambda())

    _PREFIX_OPERATORS = frozenset(
        (
            TokenKind.BANG,
            TokenKind.TILDE,
            TokenKind.PLUS,
            TokenKind.MINUS,
            TokenKind.PLUS_PLUS,
            TokenKind.MINUS_MINUS,
            TokenKind.STAR,
            TokenKind.AMP,
        )
    )

    def _parse_unary(self):
        tok = self._peek()
        if tok.type not in self._PREFIX_OPERATORS:
            return self._parse_unary_operand(tok)
        prefixes = []
        while self._peek().type in self._PREFIX_OPERATORS:
            prefixes.append(self._advance())
        operand = self._parse_unary_operand(self._peek())
        for prefix in reversed(prefixes):
            operand = UnaryExpr(op=prefix.value, operand=operand, prefix=True, line=prefix.line, col=prefix.col)
        return operand

    def _parse_unary_operand(self, tok):
        if tok.type == TokenKind.SIZEOF:
            return self._parse_sizeof()
        if tok.type == TokenKind.LPAREN and self._is_cast():
            return self._parse_cast()
        if tok.type == TokenKind.LPAREN:
            self._refuse_member_of_type_name()

        return self._parse_postfix()

    def _refuse_member_of_type_name(self) -> None:
        """A parenthesized keyword type followed by "." names no value: "(long long).x"."""
        type_start = self.pos + 1
        if type_start >= len(self.tokens) or self.tokens[type_start].type not in TYPE_KEYWORDS:
            return
        type_end = self._scan_abstract_type(type_start)
        if type_end is None or type_end + 1 >= len(self.tokens) or self.tokens[type_end].type != TokenKind.RPAREN:
            return
        dot = self.tokens[type_end + 1]
        if dot.type == TokenKind.DOT:
            raise ParseError("Expected expression after a cast, got DOT '.'", dot.line, dot.col)

    _CAST_FOLLOW_TOKENS = (
        TokenKind.IDENT,
        TokenKind.INT_LIT,
        TokenKind.FLOAT_LIT,
        TokenKind.STRING_LIT,
        TokenKind.CHAR_LIT,
        TokenKind.FSTRING_LIT,
        TokenKind.LPAREN,
        TokenKind.SIZEOF,
        TokenKind.STAR,
        TokenKind.AMP,
        TokenKind.BANG,
        TokenKind.TILDE,
        TokenKind.PLUS,
        TokenKind.MINUS,
        TokenKind.PLUS_PLUS,
        TokenKind.MINUS_MINUS,
        TokenKind.SELF,
        TokenKind.TRUE,
        TokenKind.FALSE,
        TokenKind.NULL,
        TokenKind.NEW,
        TokenKind.SPAWN,
    )

    # For a parenthesized bare identifier `(a)` the follow tokens PLUS, MINUS,
    # STAR, and AMP are ambiguous: `(a) - 1` / `(a) + 1` is far more likely a
    # grouped expression and a binary operator than a cast of `-1` / `+1` to
    # type `a`. Only unambiguous follows (tokens that cannot continue a binary
    # expression) make a bare-identifier paren a cast. Explicit type syntax
    # ((int), (Foo*), (Vector<int>), (Foo?)) keeps the full follow set.
    _BARE_IDENT_CAST_FOLLOW = tuple(
        t for t in _CAST_FOLLOW_TOKENS if t not in (TokenKind.PLUS, TokenKind.MINUS, TokenKind.STAR, TokenKind.AMP)
    )

    def _is_cast(self) -> bool:
        """Check if '(' starts a cast expression."""
        type_start = self.pos + 1
        type_end = self._scan_abstract_type(type_start)
        if type_end is None or type_end >= len(self.tokens) or self.tokens[type_end].type != TokenKind.RPAREN:
            return False
        follow_pos = type_end + 1
        if follow_pos >= len(self.tokens):
            return False
        bare_ident = self.tokens[type_start].type == TokenKind.IDENT and type_end == type_start + 1
        follow = self._BARE_IDENT_CAST_FOLLOW if bare_ident else self._CAST_FOLLOW_TOKENS
        if bare_ident and self._tuple_field_token(self.tokens[follow_pos]):
            # "(t).0" selects a tuple field of a grouped name.
            return False
        return self.tokens[follow_pos].type in follow

    @staticmethod
    def _refuse_numeric_member(operand, member: str) -> None:
        """ "5.f" is a floating constant; spaced or grouped, a numeric literal has no members."""
        if isinstance(operand, (IntLiteral, FloatLiteral)):
            raise ParseError(f"Numeric literal '{operand.raw}' has no field '{member}'", operand.line, operand.col)

    @staticmethod
    def _tuple_field_token(token: Token) -> bool:
        """Whether a floating token is a plain ".N", the spelling of a tuple field."""
        value = token.value
        return token.type == TokenKind.FLOAT_LIT and len(value) > 1 and value[0] == "." and value[1:].isdigit()

    def _parse_cast(self) -> CastExpr:
        tok = self._expect(TokenKind.LPAREN)
        target_type = self._parse_abstract_type()
        self._expect(TokenKind.RPAREN)
        expr = self._parse_unary()
        return CastExpr(target_type=target_type, expr=expr, line=tok.line, col=tok.col)

    def _parse_sizeof(self) -> SizeofExpr:
        tok = self._expect(TokenKind.SIZEOF)
        self._expect(TokenKind.LPAREN)
        if self._is_type_start(self._peek()) and self._is_sizeof_type():
            operand = SizeofType(type=self._parse_abstract_type())
        else:
            operand = SizeofExprOp(expr=self._parse_expr())
        self._expect(TokenKind.RPAREN)
        return SizeofExpr(operand=operand, line=tok.line, col=tok.col)

    def _is_sizeof_type(self) -> bool:
        """Lookahead to check if sizeof contains a type."""
        type_end = self._scan_abstract_type(self.pos)
        return type_end is not None and type_end < len(self.tokens) and self.tokens[type_end].type == TokenKind.RPAREN

    def _parse_postfix(self):
        return self._parse_postfix_tail(self._parse_primary())

    def _parse_postfix_tail(self, expr):

        while True:
            tok = self._peek()

            if tok.type == TokenKind.LPAREN:
                self._advance()
                args, arg_names = self._parse_arg_list()
                self._expect(TokenKind.RPAREN)
                expr = CallExpr(callee=expr, args=args, arg_names=arg_names, line=expr.line, col=expr.col)

            elif tok.type == TokenKind.LBRACKET:
                self._advance()
                index = self._parse_expr()
                self._expect(TokenKind.RBRACKET)
                expr = IndexExpr(obj=expr, index=index, line=expr.line, col=expr.col)

            elif tok.type == TokenKind.DOT:
                self._advance()
                if self._check(TokenKind.INT_LIT):
                    idx_tok = self._advance()
                    self._refuse_numeric_member(expr, idx_tok.value)
                    field_name = f"_{idx_tok.value}"
                else:
                    field_name = self._member_name().value
                    self._refuse_numeric_member(expr, field_name)
                expr = FieldAccessExpr(obj=expr, field=field_name, arrow=False, line=expr.line, col=expr.col)

            elif self._tuple_field_token(tok):
                # After ")" or "}" the lexer reads ".0" as one floating token;
                # its plain digits select a tuple field, as "t.0" does.
                self._advance()
                self._refuse_numeric_member(expr, tok.value[1:])
                expr = FieldAccessExpr(obj=expr, field=f"_{tok.value[1:]}", arrow=False, line=expr.line, col=expr.col)

            elif tok.type == TokenKind.QUESTION_DOT:
                self._advance()
                field_name = self._member_name().value
                expr = FieldAccessExpr(
                    obj=expr, field=field_name, arrow=True, optional=True, line=expr.line, col=expr.col
                )

            elif tok.type == TokenKind.ARROW:
                self._advance()
                field_name = self._member_name().value
                expr = FieldAccessExpr(obj=expr, field=field_name, arrow=True, line=expr.line, col=expr.col)

            elif tok.type == TokenKind.PLUS_PLUS:
                self._advance()
                expr = UnaryExpr(op="++", operand=expr, prefix=False, line=expr.line, col=expr.col)

            elif tok.type == TokenKind.MINUS_MINUS:
                self._advance()
                expr = UnaryExpr(op="--", operand=expr, prefix=False, line=expr.line, col=expr.col)

            else:
                break

        return expr

    def _parse_primary(self):
        tok = self._peek()
        self._refuse_deferred_c_specifier(tok)

        if tok.type == TokenKind.INT_LIT:
            self._advance()
            try:
                value = LiteralDecoder.parse_integer_value(tok.value)
            except ValueError:
                raise ParseError(f"Invalid integer literal '{tok.value}'", tok.line, tok.col) from None
            return IntLiteral(value=value, raw=tok.value, line=tok.line, col=tok.col)

        if tok.type == TokenKind.FLOAT_LIT:
            self._advance()
            raw = tok.value
            fval = raw.rstrip("fF")
            value = float(fval)
            problem = LiteralDecoder.float_problem(raw, value)
            if problem is not None:
                raise ParseError(problem, tok.line, tok.col)
            return FloatLiteral(value=value, raw=raw, line=tok.line, col=tok.col)

        if tok.type == TokenKind.STRING_LIT:
            self._advance()
            return self._parse_adjacent_strings(StringLiteral(value=tok.value, line=tok.line, col=tok.col))

        if tok.type == TokenKind.CHAR_LIT:
            self._advance()
            return CharLiteral(value=tok.value, line=tok.line, col=tok.col)

        if tok.type == TokenKind.FSTRING_LIT:
            if self._peek(1).type in (TokenKind.STRING_LIT, TokenKind.FSTRING_LIT):
                raise ParseError(self._ADJACENT_FSTRING, tok.line, tok.col)
            self._advance()
            return self._parse_fstring(tok)

        if tok.type == TokenKind.TRUE:
            self._advance()
            return BoolLiteral(value=True, line=tok.line, col=tok.col)
        if tok.type == TokenKind.FALSE:
            self._advance()
            return BoolLiteral(value=False, line=tok.line, col=tok.col)

        if tok.type == TokenKind.NULL:
            self._advance()
            return NullLiteral(line=tok.line, col=tok.col)

        if tok.type == TokenKind.SELF:
            self._advance()
            return SelfExpr(line=tok.line, col=tok.col)

        if tok.type == TokenKind.SUPER:
            self._advance()
            return SuperExpr(line=tok.line, col=tok.col)

        if tok.type == TokenKind.NEW:
            return self._parse_new_expr()

        if tok.type == TokenKind.SPAWN:
            return self._parse_spawn_expr()

        # Verbose lambda: type function(params) { body }
        if self._is_type_start(tok) and self._is_verbose_lambda():
            return self._parse_verbose_lambda()

        # Parenthesized expression, tuple literal, or arrow lambda
        if tok.type == TokenKind.LPAREN:
            if self._is_arrow_lambda():
                return self._parse_arrow_lambda()
            self._advance()
            return self._finish_group(tok, self._parse_expr())

        if tok.type == TokenKind.LBRACKET:
            return self._parse_list_literal()

        if tok.type == TokenKind.LBRACE:
            return self._parse_map_or_brace_initializer()

        if tok.type == TokenKind.IDENT:
            self._refuse_deferred_c_specifier(tok)
            if self._peek(1).type == TokenKind.LT and self._is_generic_type_ref_start(self.pos + 1):
                self._advance()
                self._advance()
                generic_args = [self._parse_generic_arg()]
                while self._match(TokenKind.COMMA):
                    generic_args.append(self._parse_generic_arg())
                self._expect_gt()
                return GenericTypeRef(
                    type=TypeExpr(base=tok.value, generic_args=generic_args, line=tok.line, col=tok.col),
                    line=tok.line,
                    col=tok.col,
                )
            self._advance()
            identifier = Identifier(name=tok.value, line=tok.line, col=tok.col)
            if self._begins_adjacent_strings(tok):
                return self._parse_adjacent_strings(identifier)
            return identifier

        raise self._error(f"Unexpected token '{tok.value}' in expression")

    def _finish_group(self, opening, expression):
        if self._match(TokenKind.COMMA):
            elements = [expression, self._parse_expr()]
            while self._match(TokenKind.COMMA):
                elements.append(self._parse_expr())
            expression = TupleLiteral(elements=elements, line=opening.line, col=opening.col)
        self._expect(TokenKind.RPAREN)
        return expression

    _ADJACENT_FSTRING = "An f-string cannot be concatenated with an adjacent string literal"

    @staticmethod
    def _is_encoding_prefix(name, following) -> bool:
        """Whether ``L``, ``u``, ``U`` or ``u8`` touches the literal after it.

        An encoding prefix is part of its literal, not a macro piece, so it is
        never absorbed into a concatenation; any other name is a piece.
        """
        return (
            name.value in {"L", "u", "U", "u8"}
            and following.type == TokenKind.STRING_LIT
            and following.line == name.line
            and following.col == name.col + len(name.value)
        )

    def _begins_adjacent_strings(self, name) -> bool:
        """Whether the consumed name ``name`` starts a concatenation.

        ``string_concat`` may open with any run of macro pieces, so the run of
        names after ``name`` must end at a literal that the run's last name
        does not prefix as its encoding.
        """
        last = name
        offset = 0
        while self._peek(offset).type == TokenKind.IDENT:
            last = self._peek(offset)
            offset += 1
        following = self._peek(offset)
        return following.type == TokenKind.STRING_LIT and not self._is_encoding_prefix(last, following)

    def _parse_adjacent_strings(self, first):
        """Absorb the literals and macro names adjacent to ``first`` (C phase 6).

        A lone literal stays a ``StringLiteral``. Each piece keeps its own token
        spelling, so escapes never run across a piece boundary; the analyzer
        resolves a name piece to the string literal its source macro expands to.
        """
        parts = [first]
        while True:
            tok = self._peek()
            if tok.type == TokenKind.STRING_LIT:
                self._advance()
                parts.append(StringLiteral(value=tok.value, line=tok.line, col=tok.col))
            elif tok.type == TokenKind.IDENT and not self._is_encoding_prefix(tok, self._peek(1)):
                self._advance()
                parts.append(Identifier(name=tok.value, line=tok.line, col=tok.col))
            elif tok.type == TokenKind.FSTRING_LIT:
                raise ParseError(self._ADJACENT_FSTRING, first.line, first.col)
            else:
                break
        if len(parts) == 1:
            return first
        return StringConcat(parts=parts, line=first.line, col=first.col)

    # ---- Compound literals ----

    def _parse_new_expr(self) -> NewExpr:
        tok = self._expect(TokenKind.NEW)
        type_expr = self._parse_type_expr()
        self._expect(TokenKind.LPAREN)
        args, arg_names = self._parse_arg_list()
        self._expect(TokenKind.RPAREN)
        return NewExpr(type=type_expr, args=args, arg_names=arg_names, line=tok.line, col=tok.col)

    def _parse_spawn_expr(self) -> SpawnExpr:
        tok = self._expect(TokenKind.SPAWN)
        self._expect(TokenKind.LPAREN)
        fn = self._parse_expr()
        self._expect(TokenKind.RPAREN)
        return SpawnExpr(fn=fn, line=tok.line, col=tok.col)

    def _parse_list_literal(self) -> ListLiteral:
        tok = self._expect(TokenKind.LBRACKET)
        elements = []
        if not self._check(TokenKind.RBRACKET):
            elements.append(self._parse_expr())
            while self._match(TokenKind.COMMA):
                if self._check(TokenKind.RBRACKET):
                    break
                elements.append(self._parse_expr())
        self._expect(TokenKind.RBRACKET)
        return ListLiteral(elements=elements, line=tok.line, col=tok.col)

    def _starts_designation(self) -> bool:
        if self._check(TokenKind.DOT):
            return True
        if not self._check(TokenKind.LBRACKET):
            return False
        offset = 0
        while True:
            if self._peek(offset).type == TokenKind.LBRACKET:
                depth = 1
                offset += 1
                while depth and self._peek(offset).type != TokenKind.EOF:
                    kind = self._peek(offset).type
                    depth += int(kind == TokenKind.LBRACKET) - int(kind == TokenKind.RBRACKET)
                    offset += 1
                if depth:
                    return False
            elif self._peek(offset).type == TokenKind.DOT and self._peek(offset + 1).type == TokenKind.IDENT:
                offset += 2
            else:
                return self._peek(offset).type == TokenKind.EQ

    def _parse_designation(self):
        parts = []
        while self._check(TokenKind.DOT, TokenKind.LBRACKET):
            tok = self._advance()
            if tok.type == TokenKind.DOT:
                field = self._expect(TokenKind.IDENT)
                parts.append(FieldDesignator(field=field.value, line=tok.line, col=tok.col))
            else:
                offset, depth = 0, 1
                while depth and self._peek(offset).type != TokenKind.EOF:
                    kind = self._peek(offset).type
                    depth += int(kind == TokenKind.LBRACKET) - int(kind == TokenKind.RBRACKET)
                    if depth == 1 and all(self._peek(offset + part).type == TokenKind.DOT for part in range(3)):
                        raise self._error(
                            "Range designators ('[a ... b]') are a GNU extension, not C11; designate each index"
                        )
                    offset += 1
                index = self._parse_expr()
                self._expect(TokenKind.RBRACKET)
                parts.append(IndexDesignator(index=index, line=tok.line, col=tok.col))
        self._expect(TokenKind.EQ)
        return Designation(parts=parts)

    def _parse_map_or_brace_initializer(self):
        """Keep map expressions distinct from contextual C initializer paths."""
        tok = self._expect(TokenKind.LBRACE)
        if self._match(TokenKind.RBRACE):
            return BraceInitializer(elements=[], line=tok.line, col=tok.col)
        designation = self._parse_designation() if self._starts_designation() else Designation(parts=[])
        first = self._parse_expr()
        if not designation.parts and self._match(TokenKind.COLON):
            entries = [MapEntry(key=first, value=self._parse_expr())]
            while self._match(TokenKind.COMMA):
                if self._check(TokenKind.RBRACE):
                    break
                key = self._parse_expr()
                self._expect(TokenKind.COLON)
                entries.append(MapEntry(key=key, value=self._parse_expr()))
            self._expect(TokenKind.RBRACE)
            return MapLiteral(entries=entries, line=tok.line, col=tok.col)
        elements, entries = [first], [designation]
        while self._match(TokenKind.COMMA):
            if self._check(TokenKind.RBRACE):
                break
            entries.append(self._parse_designation() if self._starts_designation() else Designation(parts=[]))
            elements.append(self._parse_expr())
        self._expect(TokenKind.RBRACE)
        return BraceInitializer(
            elements=elements,
            entries=entries if any(entry.parts for entry in entries) else [],
            line=tok.line,
            col=tok.col,
        )

    def _is_verbose_lambda(self) -> bool:
        """Check if current position starts a verbose lambda: type function(...)"""
        type_end = self._scan_type_expr(self.pos)
        return type_end is not None and type_end < len(self.tokens) and self.tokens[type_end].type == TokenKind.FUNCTION

    def _parse_verbose_lambda(self) -> LambdaExpr:
        """Parse verbose lambda: type function(params) { body }"""
        tok = self._peek()
        return_type = self._parse_type_expr()
        self._expect(TokenKind.FUNCTION, "'function'")
        self._expect(TokenKind.LPAREN)
        params = self._parse_param_list()
        self._expect(TokenKind.RPAREN)
        body = LambdaBlock(body=self._parse_block())
        return LambdaExpr(return_type=return_type, params=params, body=body, captures=[], line=tok.line, col=tok.col)

    def _is_arrow_lambda(self) -> bool:
        """Check if '(' starts an arrow lambda: (type name, ...) => ..."""
        if not self._check(TokenKind.LPAREN):
            return False
        self._inspect_group(self.pos)
        return self._group_arrows[id(self._peek())]

    def _inspect_group(self, position: int) -> None:
        # Token identities survive insertion of synthetic '>' tokens. A group
        # without a comma at its own depth cannot be a tuple type.
        opening = self.tokens[position]
        if id(opening) in self._group_arrows:
            return
        groups = [opening]
        for pos in range(position + 1, len(self.tokens)):
            token = self.tokens[pos]
            if token.type == TokenKind.LPAREN:
                groups.append(token)
            elif token.type == TokenKind.COMMA:
                self._groups_with_comma.add(id(groups[-1]))
            elif token.type == TokenKind.RPAREN:
                self._group_arrows[id(groups.pop())] = self._token_kind_at(pos + 1) == TokenKind.FAT_ARROW
                if not groups:
                    return
            elif token.type == TokenKind.EOF:
                break
        for unmatched in groups:
            self._group_arrows[id(unmatched)] = False

    def _parse_lambda_param_list(self) -> list[Param]:
        """Parse arrow lambda parameters, allowing untyped `(x, y) => ...` bindings."""
        params: list[Param] = []
        if self._check(TokenKind.RPAREN):
            return params
        if self._check(TokenKind.VOID) and self._peek(1).type == TokenKind.RPAREN:
            self._advance()
            return params
        while True:
            tok = self._peek()
            if tok.type == TokenKind.IDENT and self._peek(1).type in (TokenKind.COMMA, TokenKind.RPAREN):
                self._advance()
                params.append(
                    Param(
                        type=TypeExpr(base="__infer", line=tok.line, col=tok.col),
                        name=tok.value,
                        default=None,
                        keep=False,
                        line=tok.line,
                        col=tok.col,
                        name_line=tok.line,
                        name_col=tok.col,
                    )
                )
            else:
                params.append(self._parse_param(allow_unnamed=False))
            if not self._match(TokenKind.COMMA):
                break
        return params

    def _parse_arrow_lambda(self) -> LambdaExpr:
        """Parse arrow lambda: (params) => expr  or  (params) => { body }"""
        tok = self._peek()
        self._expect(TokenKind.LPAREN)
        params = self._parse_lambda_param_list()
        self._expect(TokenKind.RPAREN)
        self._expect(TokenKind.FAT_ARROW, "'=>'")
        if self._check(TokenKind.LBRACE):
            body = LambdaBlock(body=self._parse_block())
        else:
            expr = self._parse_expr()
            body = LambdaExprBody(expression=expr)
        return LambdaExpr(return_type=None, params=params, body=body, captures=[], line=tok.line, col=tok.col)

    # ---- F-string parsing ----

    @staticmethod
    def _fstring_position(tok, raw: str, index: int) -> tuple[int, int]:
        """Map an offset in an f-string's body to its line and column in the source."""
        line = tok.line
        col = tok.col + 2
        for ch in raw[:index]:
            if ch == "\n":
                line += 1
                col = 1
            else:
                col += 1
        return line, col

    def _parse_fstring(self, tok) -> FStringLiteral:
        """Parse f-string content into text and expression parts."""
        raw = tok.value
        parts = []
        i = 0
        text_buf = []
        while i < len(raw):
            ch = raw[i]
            if ch == "{":
                if i + 1 < len(raw) and raw[i + 1] == "{":
                    text_buf.append("{")
                    i += 2
                    continue
                if text_buf:
                    parts.append(FStringText(text="".join(text_buf)))
                    text_buf = []
                i += 1
                expr_line, expr_col = self._fstring_position(tok, raw, i)
                depth = 1
                expr_chars = []
                while i < len(raw) and depth > 0:
                    if raw[i] == "{":
                        depth += 1
                    elif raw[i] == "}":
                        depth -= 1
                        if depth == 0:
                            break
                    expr_chars.append(raw[i])
                    i += 1
                i += 1
                expr_src = "".join(expr_chars)
                expr_src = expr_src.replace('\\"', '"')
                sub_tokens = Lexer(expr_src + ";", line=expr_line, col=expr_col).tokenize()
                sub_parser = Parser(sub_tokens)
                expr_node = sub_parser._parse_expr()
                sub_parser._expect(TokenKind.SEMICOLON)
                parts.append(FStringExpr(expression=expr_node))
            elif ch == "}":
                if i + 1 < len(raw) and raw[i + 1] == "}":
                    text_buf.append("}")
                    i += 2
                    continue
                text_buf.append(ch)
                i += 1
            elif ch == "\\":
                text_buf.append(ch)
                if i + 1 < len(raw):
                    i += 1
                    text_buf.append(raw[i])
                i += 1
            else:
                text_buf.append(ch)
                i += 1
        if text_buf:
            parts.append(FStringText(text="".join(text_buf)))
        return FStringLiteral(parts=parts, line=tok.line, col=tok.col)
