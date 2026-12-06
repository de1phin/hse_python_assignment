import hashlib
import secrets

from cryptography.exceptions import InvalidKey
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id


def hash_password(password: str) -> str:
    """Хеш в формате PHC содержит соль и параметры Argon2id."""
    kdf = Argon2id(
        salt=secrets.token_bytes(16),
        length=32,
        iterations=3,
        lanes=1,
        memory_cost=65536,
    )
    return kdf.derive_phc_encoded(password.encode())


def verify_password(password: str, encoded: str) -> bool:
    try:
        Argon2id.verify_phc_encoded(password.encode(), encoded)
    except InvalidKey:
        return False
    return True


def session_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
