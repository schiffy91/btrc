"""Compile-time value generic parameter helpers, evaluation, and canonical encoding."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping

from ..syntax.ast.generated import (
    BinaryExpr,
    BoolLiteral,
    CastExpr,
    CharLiteral,
    FieldAccessExpr,
    Identifier,
    IntLiteral,
    TernaryExpr,
    TypeExpr,
    UnaryExpr,
)

VAL_GENERIC_PREFIX = "__btrc_vg_"

_TYPE_KIND_CODES: dict[str, str] = {
    "bool": "b",
    "char": "c",
    "signed char": "sc",
    "unsigned char": "uc",
    "short": "s",
    "unsigned short": "us",
    "int": "i",
    "uint": "u",
    "unsigned int": "u",
    "long": "l",
    "unsigned long": "ul",
    "long long": "ll",
    "unsigned long long": "ull",
    "size_t": "sz",
    "int8_t": "i8",
    "uint8_t": "u8",
    "int16_t": "i16",
    "uint16_t": "u16",
    "int32_t": "i32",
    "uint32_t": "u32",
    "int64_t": "i64",
    "uint64_t": "u64",
}

_INTEGRAL_RANGES: dict[str, tuple[int, int]] = {
    "bool": (0, 1),
    "char": (-128, 255),
    "signed char": (-128, 127),
    "unsigned char": (0, 255),
    "short": (-32768, 32767),
    "unsigned short": (0, 65535),
    "int": (-(1 << 31), (1 << 31) - 1),
    "uint": (0, (1 << 32) - 1),
    "unsigned int": (0, (1 << 32) - 1),
    "long": (-(1 << 63), (1 << 63) - 1),
    "unsigned long": (0, (1 << 64) - 1),
    "long long": (-(1 << 63), (1 << 63) - 1),
    "unsigned long long": (0, (1 << 64) - 1),
    "size_t": (0, (1 << 64) - 1),
    "int8_t": (-128, 127),
    "uint8_t": (0, 255),
    "int16_t": (-32768, 32767),
    "uint16_t": (0, 65535),
    "int32_t": (-(1 << 31), (1 << 31) - 1),
    "uint32_t": (0, (1 << 32) - 1),
    "int64_t": (-(1 << 63), (1 << 63) - 1),
    "uint64_t": (0, (1 << 64) - 1),
}


def is_const_generic_encoded(base: str) -> bool:
    return base.startswith(VAL_GENERIC_PREFIX)


def is_valid_value_generic_type(canonical: TypeExpr | None, enum_table: Mapping[str, object]) -> bool:
    if canonical is None:
        return False
    if canonical.pointer_depth > 0 or canonical.is_array or canonical.is_nullable or canonical.generic_args:
        return False
    return canonical.base in _INTEGRAL_RANGES or canonical.base in enum_table


def integral_range_for(canonical: TypeExpr, enum_table: Mapping[str, object]) -> tuple[int, int] | None:
    if canonical.base in _INTEGRAL_RANGES:
        return _INTEGRAL_RANGES[canonical.base]
    if canonical.base in enum_table:
        return _INTEGRAL_RANGES["int"]
    return None


def encode_const_generic_base(canonical: TypeExpr, value: int, enum_table: Mapping[str, object]) -> str:
    kind = _TYPE_KIND_CODES.get(canonical.base)
    if kind is None and canonical.base in enum_table:
        kind = f"e{canonical.base}"
    if kind is None:
        kind = "i"
    if kind == "b":
        tok = "1" if value != 0 else "0"
    elif value < 0:
        tok = f"m{-value}"
    else:
        tok = str(value)
    return f"{VAL_GENERIC_PREFIX}{kind}_{tok}"


def decode_const_generic_base(base: str) -> tuple[str, int] | None:
    if not base.startswith(VAL_GENERIC_PREFIX):
        return None
    rest = base[len(VAL_GENERIC_PREFIX) :]
    kind, sep, tok = rest.rpartition("_")
    if not sep or not kind or not tok:
        return None
    if tok.startswith("m") and tok[1:].isdigit():
        return (kind, -int(tok[1:]))
    if tok.isdigit():
        return (kind, int(tok))
    return None


def legacy_const_generic_component(base: str) -> str | None:
    decoded = decode_const_generic_base(base)
    if decoded is None:
        return None
    kind, value = decoded
    if not kind.isalnum():
        return None
    tok = f"m{-value}" if value < 0 else str(value)
    return f"v{kind}{tok}"


def c_literal_for_const_generic(base: str) -> str | None:
    decoded = decode_const_generic_base(base)
    if decoded is None:
        return None
    kind, value = decoded
    if kind == "b":
        return "true" if value != 0 else "false"
    if kind in ("u", "u32"):
        return f"{value}U"
    if kind in ("ul", "sz"):
        return f"{value}UL"
    if kind in ("ull", "u64"):
        return f"{value}ULL"
    if kind in ("ll", "i64"):
        return f"({value}LL)" if value < 0 else f"{value}LL"
    if value < 0:
        return f"({value})"
    return str(value)


def expr_references_names(expr: object, names: Iterable[str]) -> bool:
    target = frozenset(names)
    if expr is None or not target:
        return False
    stack = [expr]
    while stack:
        cur = stack.pop()
        if isinstance(cur, Identifier):
            if cur.name in target:
                return True
        elif isinstance(cur, UnaryExpr):
            stack.append(cur.operand)
        elif isinstance(cur, BinaryExpr):
            stack.append(cur.left)
            stack.append(cur.right)
        elif isinstance(cur, TernaryExpr):
            stack.append(cur.condition)
            stack.append(cur.true_expr)
            stack.append(cur.false_expr)
        elif isinstance(cur, CastExpr):
            stack.append(cur.expr)
        elif isinstance(cur, FieldAccessExpr):
            stack.append(cur.obj)
    return False


def eval_const_generic_expr(
    expr: object,
    env: Mapping[str, int],
    lookup_ident: Callable[[str], tuple[bool, int | None]],
    lookup_field: Callable[[FieldAccessExpr], tuple[bool, int | None]],
    char_value: Callable[[str], int],
) -> tuple[bool, int | None, str | None]:
    """Evaluate a compile-time constant generic expression.

    Returns (is_constant, value_or_none, error_message_or_none).
    """
    if isinstance(expr, IntLiteral):
        return (True, expr.value, None)
    if isinstance(expr, BoolLiteral):
        return (True, 1 if expr.value else 0, None)
    if isinstance(expr, CharLiteral):
        return (True, char_value(expr.value), None)
    if isinstance(expr, Identifier):
        if expr.name in env:
            return (True, env[expr.name], None)
        ok, val = lookup_ident(expr.name)
        return (ok, val, None)
    if isinstance(expr, FieldAccessExpr):
        ok, val = lookup_field(expr)
        return (ok, val, None)
    if isinstance(expr, CastExpr):
        return eval_const_generic_expr(expr.expr, env, lookup_ident, lookup_field, char_value)
    if isinstance(expr, UnaryExpr):
        ok, val, err = eval_const_generic_expr(expr.operand, env, lookup_ident, lookup_field, char_value)
        if err or not ok or val is None:
            return (ok, None, err)
        if expr.op == "+":
            return (True, val, None)
        if expr.op == "-":
            return (True, -val, None)
        if expr.op == "~":
            return (True, ~val, None)
        if expr.op == "!":
            return (True, 1 if val == 0 else 0, None)
        return (False, None, f"Unsupported unary operator '{expr.op}' in constant generic expression")
    if isinstance(expr, BinaryExpr):
        lok, lval, lerr = eval_const_generic_expr(expr.left, env, lookup_ident, lookup_field, char_value)
        if lerr or not lok or lval is None:
            return (lok, None, lerr)
        rok, rval, rerr = eval_const_generic_expr(expr.right, env, lookup_ident, lookup_field, char_value)
        if rerr or not rok or rval is None:
            return (rok, None, rerr)
        op = expr.op
        if op == "+":
            return (True, lval + rval, None)
        if op == "-":
            return (True, lval - rval, None)
        if op == "*":
            return (True, lval * rval, None)
        if op in ("/", "%"):
            if rval == 0:
                return (False, None, "Division by zero in constant generic expression")
            q = int(lval / rval)
            return (True, q if op == "/" else lval - q * rval, None)
        if op == "&":
            return (True, lval & rval, None)
        if op == "|":
            return (True, lval | rval, None)
        if op == "^":
            return (True, lval ^ rval, None)
        if op in ("<<", ">>"):
            if rval < 0 or rval >= 64:
                return (False, None, f"Shift count {rval} out of range in constant generic expression")
            return (True, (lval << rval) if op == "<<" else (lval >> rval), None)
        if op == "==":
            return (True, 1 if lval == rval else 0, None)
        if op == "!=":
            return (True, 1 if lval != rval else 0, None)
        if op == "<":
            return (True, 1 if lval < rval else 0, None)
        if op == "<=":
            return (True, 1 if lval <= rval else 0, None)
        if op == ">":
            return (True, 1 if lval > rval else 0, None)
        if op == ">=":
            return (True, 1 if lval >= rval else 0, None)
        if op == "&&":
            return (True, 1 if (lval != 0 and rval != 0) else 0, None)
        if op == "||":
            return (True, 1 if (lval != 0 or rval != 0) else 0, None)
        return (False, None, f"Unsupported operator '{op}' in constant generic expression")
    if isinstance(expr, TernaryExpr):
        cok, cval, cerr = eval_const_generic_expr(expr.condition, env, lookup_ident, lookup_field, char_value)
        if cerr or not cok or cval is None:
            return (cok, None, cerr)
        branch = expr.true_expr if cval != 0 else expr.false_expr
        return eval_const_generic_expr(branch, env, lookup_ident, lookup_field, char_value)
    return (False, None, None)


def _char_literal_value(raw: str) -> int:
    if len(raw) >= 2 and raw[0] == "'" and raw[-1] == "'":
        body = raw[1:-1]
    else:
        body = raw
    escapes = {"\\n": 10, "\\t": 9, "\\r": 13, "\\0": 0, "\\\\": 92, "\\'": 39, '\\"': 34}
    if body in escapes:
        return escapes[body]
    return ord(body[0]) if body else 0


def lookup_index_const_ident(index, name: str, visited: set[str] | None = None) -> tuple[bool, int | None]:
    owners = index.enum_member_owners.get(name, set())
    if len(owners) == 1:
        owner = next(iter(owners))
        return (True, index.enum_constant_values.get((owner, name)))
    gdecl = index.global_declarations.get(name)
    if (
        gdecl is not None
        and getattr(gdecl, "type", None) is not None
        and gdecl.type.is_const
        and getattr(gdecl, "initializer", None) is not None
        and not gdecl.type.is_array
        and gdecl.type.pointer_depth == 0
    ):
        seen = set() if visited is None else set(visited)
        if name in seen:
            return (False, None)
        seen.add(name)
        ok, val, err = evaluate_const_generic_from_index(gdecl.initializer, index, {}, visited=seen)
        if err is None and ok:
            return (True, val)
    return (False, None)


def lookup_index_const_field(index, field_expr: FieldAccessExpr) -> tuple[bool, int | None]:
    if not isinstance(field_expr.obj, Identifier):
        return (False, None)
    owner = field_expr.obj.name
    if owner in index.enum_table and field_expr.field in index.enum_table[owner]:
        return (True, index.enum_constant_values.get((owner, field_expr.field)))
    return (False, None)


def evaluate_const_generic_from_index(
    expr: object,
    index,
    env: Mapping[str, int] | None = None,
    visited: set[str] | None = None,
) -> tuple[bool, int | None, str | None]:
    return eval_const_generic_expr(
        expr,
        env or {},
        lambda ident: lookup_index_const_ident(index, ident, visited),
        lambda fexpr: lookup_index_const_field(index, fexpr),
        _char_literal_value,
    )


def substitute_const_generic_expr(expr: object, value_env: Mapping[str, int]):
    if expr is None or not value_env:
        return expr
    if isinstance(expr, Identifier):
        if expr.name in value_env:
            val = value_env[expr.name]
            if val < 0:
                return UnaryExpr(op="-", operand=IntLiteral(value=-val, line=expr.line, col=expr.col), line=expr.line, col=expr.col)
            return IntLiteral(value=val, line=expr.line, col=expr.col)
        return expr
    if isinstance(expr, UnaryExpr):
        return UnaryExpr(op=expr.op, operand=substitute_const_generic_expr(expr.operand, value_env), line=expr.line, col=expr.col)
    if isinstance(expr, BinaryExpr):
        return BinaryExpr(
            left=substitute_const_generic_expr(expr.left, value_env),
            op=expr.op,
            right=substitute_const_generic_expr(expr.right, value_env),
            line=expr.line,
            col=expr.col,
        )
    if isinstance(expr, TernaryExpr):
        return TernaryExpr(
            condition=substitute_const_generic_expr(expr.condition, value_env),
            true_expr=substitute_const_generic_expr(expr.true_expr, value_env),
            false_expr=substitute_const_generic_expr(expr.false_expr, value_env),
            line=expr.line,
            col=expr.col,
        )
    if isinstance(expr, CastExpr):
        return CastExpr(
            target_type=expr.target_type,
            expr=substitute_const_generic_expr(expr.expr, value_env),
            line=expr.line,
            col=expr.col,
        )
    return expr
