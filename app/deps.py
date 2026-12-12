from typing import Optional

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import get_db
from .models import AuthSession, User, utcnow
from .security import hash_token, limiter

COOKIE = "session"


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def rate_limit(bucket: str, limit: int, window: int):
    """Ограничение по IP как зависимость маршрута."""

    def dep(request: Request) -> None:
        if not limiter.hit(bucket, client_ip(request), limit, window):
            raise HTTPException(429, "Слишком много запросов. Попробуйте позже.")

    return dep


def user_limit(bucket: str, user: User, limit: int, window: int) -> None:
    if not limiter.hit(bucket, f"u{user.id}", limit, window):
        raise HTTPException(429, "Слишком много действий подряд. Попробуйте позже.")


def get_current_user(request: Request, db: Session = Depends(get_db)) -> Optional[User]:
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    user = db.scalar(
        select(User)
        .join(AuthSession, AuthSession.user_id == User.id)
        .where(AuthSession.token_hash == hash_token(token), AuthSession.expires_at > utcnow())
    )
    if user is None or user.is_banned:
        return None
    return user


def require_user(user: Optional[User] = Depends(get_current_user)) -> User:
    if user is None:
        raise HTTPException(401, "Войдите, чтобы продолжить")
    return user


def require_admin(user: User = Depends(require_user)) -> User:
    if not user.is_admin:
        raise HTTPException(403, "Недостаточно прав")
    return user
