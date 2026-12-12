from datetime import timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..deps import COOKIE, get_current_user, rate_limit
from ..models import AuthSession, User, utcnow
from ..schemas import LoginIn, RegisterIn
from ..security import DUMMY_HASH, hash_password, hash_token, new_token, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])


def user_out(u: User) -> dict:
    return {"id": u.id, "username": u.username, "is_admin": u.is_admin}


def _start_session(db: Session, user: User, response: Response) -> None:
    db.execute(delete(AuthSession).where(AuthSession.user_id == user.id,
                                         AuthSession.expires_at < utcnow()))
    token = new_token()
    days = settings.session_days
    db.add(AuthSession(token_hash=hash_token(token), user_id=user.id,
                       expires_at=utcnow() + timedelta(days=days)))
    db.commit()
    response.set_cookie(COOKIE, token, max_age=days * 86400, httponly=True,
                        secure=settings.cookie_secure, samesite="lax", path="/")


@router.post("/register", dependencies=[Depends(rate_limit("register", 10, 3600))])
def register(data: RegisterIn, response: Response, db: Session = Depends(get_db)):
    lower = data.username.lower()
    if db.scalar(select(User.id).where(User.username_lower == lower)):
        raise HTTPException(409, "Это имя уже занято")
    user = User(
        username=data.username,
        username_lower=lower,
        password_hash=hash_password(data.password),
        is_admin=lower in settings.admin_usernames,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Это имя уже занято") from None
    _start_session(db, user, response)
    return user_out(user)


@router.post("/login", dependencies=[Depends(rate_limit("login", 20, 600))])
def login(data: LoginIn, response: Response, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.username_lower == data.username.strip().lower()))
    ok = verify_password(data.password, user.password_hash if user else DUMMY_HASH)
    if not user or not ok:
        raise HTTPException(401, "Неверное имя или пароль")
    if user.is_banned:
        raise HTTPException(403, "Аккаунт заблокирован")
    if user.username_lower in settings.admin_usernames and not user.is_admin:
        user.is_admin = True
        db.commit()
    _start_session(db, user, response)
    return user_out(user)


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    token = request.cookies.get(COOKIE)
    if token:
        db.execute(delete(AuthSession).where(AuthSession.token_hash == hash_token(token)))
        db.commit()
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.get("/me")
def me(user: Optional[User] = Depends(get_current_user)):
    return user_out(user) if user else None
