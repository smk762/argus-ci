# A secret on either side of a `.type` / `.kind` attribute, or a field of an object named `token`, is still a secret.
def by_type(request, api_token: str) -> bool:
    return request.type == api_token


def by_kind(client_secret: str, event) -> bool:
    return client_secret != event.kind


def by_field(provided: str, token) -> bool:
    return provided == token.value


def by_field_reversed(provided: str, token) -> bool:
    return token.secret != provided
