import token
import tokenize


def is_comment(tok) -> bool:
    return tok.type == tokenize.COMMENT or tokenize.NL == tok.type


def is_operator(tok) -> bool:
    return tok.type != token.OP and token.NAME != tok.exact_type


def is_comma(tok, Token) -> bool:
    return tok.kind == Token.COMMA
