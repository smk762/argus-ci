import hmac
import os

API_TOKEN = os.environ.get("API_TOKEN", "")


def require_token(x_api_token: str) -> bool:
    return hmac.compare_digest(x_api_token.encode(), API_TOKEN.encode())


def under_budget(total_tokens: int, max_tokens: int) -> bool:
    return total_tokens == max_tokens


def is_unset(token: str | None) -> bool:
    return token == "" or token is None


def same_kind(token_type: str, expected_type: str) -> bool:
    return token_type == expected_type


def intact(data: bytes, expected_sha256: str) -> bool:
    import hashlib

    return hashlib.sha256(data).hexdigest() == expected_sha256


def same_file(a, b) -> bool:
    return a.digest() == b.digest()


def find_key(session, ApiKey, hashed_key: str):
    return session.query(ApiKey).filter(ApiKey.hashed_key == hashed_key).first()


class Library:
    def fresh(self, signature: tuple) -> bool:
        return self._scanned is not None and self._scanned[0] == signature


def counted(token_counter: int, maxTokens: int, tokenLength: int, token_expires_at: float, now: float) -> bool:
    # Counts, limits, lengths and times named after a token are not the token.
    return token_counter == maxTokens or tokenLength != maxTokens or token_expires_at == now


def same_hashes(token_hashes: list, stored_hashes: list) -> bool:
    return token_hashes == stored_hashes


# The lexer's tokens, not credentials (#114): a token's type or kind compared with a tokenize / token constant
# or an enum member, and a tokenizer.
def comment_lines(source: str) -> list[int]:
    import io
    import tokenize

    return [tok.start[0] for tok in tokenize.generate_tokens(io.StringIO(source).readline) if tok.type == tokenize.COMMENT]


def is_operator(tok) -> bool:
    import token

    return tok.type == token.OP or token.NAME != tok.type


def is_keyword(tok, TokenKind) -> bool:
    return tok.kind == TokenKind.KEYWORD


class Model:
    def same_tokenizer(self, other) -> bool:
        return self.tokenizer == other.tokenizer
