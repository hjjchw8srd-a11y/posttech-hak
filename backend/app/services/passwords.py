import re
import secrets
from threading import BoundedSemaphore
from uuid import UUID

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.domain.common import ConflictError, ReadSnapshot

MIN_PASSWORD_LENGTH = 15
MAX_PASSWORD_LENGTH = 128
LOGIN_PATTERN = r"[a-z0-9][a-z0-9._-]{2,63}"
_hasher = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)
_workers = BoundedSemaphore(4)
_unknown_login_hash = _hasher.hash(secrets.token_urlsafe(32))


def normalize_login(value: str) -> str:
    return value.strip().lower()


def validate_login(value: str) -> str:
    normalized = normalize_login(value)
    if not re.fullmatch(LOGIN_PATTERN, normalized, re.ASCII):
        raise ValueError(
            "Логин: от 3 до 64 латинских букв, цифр, точек, подчёркиваний или дефисов."
        )
    return normalized


def validate_password(value: str) -> str:
    if not MIN_PASSWORD_LENGTH <= len(value) <= MAX_PASSWORD_LENGTH or not value.strip():
        raise ValueError("Пароль должен содержать от 15 до 128 символов.")
    return value


def hash_password(value: str) -> str:
    with _workers:
        return _hasher.hash(value)


def verify_password(value: str, stored_hash: str | None) -> bool:
    with _workers:
        try:
            matches = _hasher.verify(stored_hash or _unknown_login_hash, value)
        except (InvalidHashError, VerificationError):
            return False
    return matches and stored_hash is not None


def ensure_unique_login(snapshot: ReadSnapshot, login: str, user_id: UUID | None = None) -> None:
    if any(user.login == login and user.id != user_id for user in snapshot.users):
        raise ConflictError("LOGIN_TAKEN", "Этот логин уже используется. Укажите другой.")
