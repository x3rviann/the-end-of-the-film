"""Пароли, токены сессий и простой ограничитель частоты запросов."""
import base64
import hashlib
import hmac
import os
import secrets
import threading
import time
from collections import defaultdict, deque

# Параметры scrypt (хранятся внутри хэша, их можно усиливать без поломки старых паролей)
_N, _R, _P = 2**15, 8, 1


def _maxmem(n: int, r: int) -> int:
    return 128 * n * r * 2


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.scrypt(
        password.encode(), salt=salt, n=_N, r=_R, p=_P, maxmem=_maxmem(_N, _R), dklen=32
    )
    b64 = lambda b: base64.b64encode(b).decode()  # noqa: E731
    return f"scrypt${_N}${_R}${_P}${b64(salt)}${b64(dk)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt, expected = stored.split("$")
        if algo != "scrypt":
            return False
        n, r, p = int(n), int(r), int(p)
        expected_b = base64.b64decode(expected)
        got = hashlib.scrypt(
            password.encode(),
            salt=base64.b64decode(salt),
            n=n,
            r=r,
            p=p,
            maxmem=_maxmem(n, r),
            dklen=len(expected_b),
        )
        return hmac.compare_digest(got, expected_b)
    except (ValueError, TypeError):
        return False


# Для неизвестного имени тоже считаем хэш, чтобы нельзя было определить существование аккаунта по времени ответа
DUMMY_HASH = hash_password("dummy-password-for-timing")


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class RateLimiter:
    """Скользящее окно в памяти процесса. Для нескольких воркеров/инстансов нужен Redis."""

    def __init__(self) -> None:
        self._hits: dict = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, bucket: str, key: str, limit: int, window: float) -> bool:
        now = time.monotonic()
        k = (bucket, key)
        with self._lock:
            dq = self._hits[k]
            while dq and now - dq[0] > window:
                dq.popleft()
            if len(dq) >= limit:
                return False
            dq.append(now)
            if len(self._hits) > 10000:
                self._gc(now)
            return True

    def _gc(self, now: float) -> None:
        for k in [k for k, dq in self._hits.items() if not dq or now - dq[-1] > 3600]:
            del self._hits[k]


limiter = RateLimiter()
