# A `.type` or `.kind` compared with a constant read from settings, config or secrets is a credential check, however
# the constant is named: the lexer and enum exemptions stop there (pack-argus-ci-6853f324b5).
def by_settings_tokens(tok, settings) -> bool:
    return tok.type == settings.tokens.ADMIN


def by_config_class(auth, Config) -> bool:
    return auth.kind != Config.API_TOKEN


def by_nested_settings(tok, app) -> bool:
    return app.settings.Token.ADMIN == tok.type


def by_secrets(auth, secrets) -> bool:
    return auth.type == secrets.TOKEN_ADMIN
