# A capitalised member of an object named for tokens is a credential unless a `.type` or `.kind` is compared with it.
def by_settings(provided: str, settings) -> bool:
    return provided == settings.tokens.ADMIN


def by_tokens(provided: str, tokens) -> bool:
    return tokens.ADMIN != provided


def by_class(provided: str, Token) -> bool:
    return provided == Token.ADMIN


def two_secrets(client_secret: str, Token) -> bool:
    return client_secret != Token.ADMIN
