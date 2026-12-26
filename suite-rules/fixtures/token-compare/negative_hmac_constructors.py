import hmac


def class_constructor(body: bytes, signature: str, key: bytes) -> bool:
    return hmac.compare_digest(signature, hmac.HMAC(key, body, "sha256").hexdigest())


def one_shot(body: bytes, signature: bytes, key: bytes) -> bool:
    return hmac.compare_digest(signature, hmac.digest(key, body, "sha256"))
