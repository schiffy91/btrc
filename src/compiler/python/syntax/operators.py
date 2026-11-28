"""Binary operator precedence generated from src/language/grammar.ebnf."""

from types import MappingProxyType

from .tokens import TokenKind

BINARY_PRECEDENCE = MappingProxyType(
    {
        TokenKind.QUESTION_QUESTION: 1,
        TokenKind.PIPE_PIPE: 2,
        TokenKind.AMP_AMP: 3,
        TokenKind.PIPE: 4,
        TokenKind.CARET: 5,
        TokenKind.AMP: 6,
        TokenKind.EQ_EQ: 7,
        TokenKind.BANG_EQ: 7,
        TokenKind.LT: 8,
        TokenKind.GT: 8,
        TokenKind.LT_EQ: 8,
        TokenKind.GT_EQ: 8,
        TokenKind.LT_LT: 9,
        TokenKind.GT_GT: 9,
        TokenKind.PLUS: 10,
        TokenKind.MINUS: 10,
        TokenKind.STAR: 11,
        TokenKind.SLASH: 11,
        TokenKind.PERCENT: 11,
    }
)
