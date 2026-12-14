"""ИИ-концовки: создаются по требованию и всегда помечаются флагом is_ai."""
import threading
import time
from datetime import timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..ai import AIError, generate_ending
from ..config import settings
from ..db import get_db
from ..deps import get_current_user, rate_limit
from ..models import AiAttempt, Ending, Title, User, utcnow
from .endings import serialize_endings

router = APIRouter(tags=["ai"])

_locks: dict = {}
_guard = threading.Lock()
_cooldown: dict = {}  # (title_id, season) -> момент, до которого после сбоя не повторяем


def _lock_for(key: tuple) -> threading.Lock:
    with _guard:
        return _locks.setdefault(key, threading.Lock())


def normalize_season(title: Title, season: int) -> Optional[int]:
    if title.media_type == "movie":
        return 0
    s = max(season, 1)
    return s if s <= (title.seasons or 1) else None


def ensure_ai_ending(db: Session, title: Title, season: int):
    """Создаёт ИИ-концовку, если для (фильм, сезон) её ещё нет и бюджет позволяет.

    Возвращает (статус, Ending|None). Статусы: exists, created, none, error, limit.
    """
    key = (title.id, season)
    with _lock_for(key):
        has_approved = db.scalar(
            select(Ending.id)
            .where(Ending.title_id == title.id, Ending.season == season, Ending.status == "approved")
            .limit(1)
        )
        if has_approved:
            return "exists", None
        if db.scalar(select(AiAttempt.id).where(AiAttempt.title_id == title.id, AiAttempt.season == season)):
            return "none", None  # ИИ уже не знал концовку, либо админ удалил текст
        until = _cooldown.get(key)
        if until and time.monotonic() < until:
            return "error", None
        used = db.scalar(
            select(func.count()).select_from(AiAttempt).where(AiAttempt.created_at > utcnow() - timedelta(days=1))
        )
        if used >= settings.ai_daily_limit:
            return "limit", None
        try:
            text = generate_ending(title, season)
        except AIError:
            _cooldown[key] = time.monotonic() + 120
            return "error", None
        if text is None:
            db.add(AiAttempt(title_id=title.id, season=season, status="no_data"))
            _commit_quietly(db)
            return "none", None
        ending = Ending(title_id=title.id, season=season, author_id=None, text=text,
                        status="approved", is_ai=True)
        db.add(ending)
        db.add(AiAttempt(title_id=title.id, season=season, status="ok"))
        try:
            db.commit()
        except IntegrityError:  # параллельный инстанс успел раньше
            db.rollback()
            return "exists", None
        return "created", ending


def _commit_quietly(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()


@router.get("/meta")
def meta():
    return {"ai": settings.ai_enabled}


@router.post("/titles/{title_id}/ai-ending", dependencies=[Depends(rate_limit("ai", 20, 3600))])
def ai_ending(title_id: int, season: int = 0, db: Session = Depends(get_db),
              me: Optional[User] = Depends(get_current_user)):
    if not settings.ai_enabled:
        return {"status": "unavailable", "ending": None}
    title = db.get(Title, title_id)
    if title is None:
        raise HTTPException(404, "Фильм не найден")
    s = normalize_season(title, season)
    if s is None:
        raise HTTPException(400, "В этом сериале нет такого сезона")
    status, ending = ensure_ai_ending(db, title, s)
    return {"status": status, "ending": serialize_endings(db, [ending], me)[0] if ending else None}
