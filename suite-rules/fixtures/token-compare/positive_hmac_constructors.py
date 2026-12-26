import hmac


def class_constructor(body: bytes, signature: str, key: bytes) -> bool:
    return signature == hmac.HMAC(key, body, "sha256").hexdigest()


def class_constructor_refused(body: bytes, signature: bytes, key: bytes) -> bool:
    return hmac.HMAC(key, body, "sha256").digest() != signature


def one_shot(body: bytes, signature: bytes, key: bytes) -> bool:
    return hmac.digest(key, body, "sha256") == signature


def one_shot_refused(body: bytes, signature: bytes, key: bytes) -> bool:
    return signature != hmac.digest(key, body, "sha256")
