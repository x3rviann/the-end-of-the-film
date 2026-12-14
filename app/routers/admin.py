from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import require_admin
from ..config import settings
from ..models import AiAttempt, AuthSession, Comment, Ending, Report, Title, User
from ..schemas import BanIn, StatusIn
from ..services import enrich_missing, sync_popular
from ..tmdb import TMDBError, tmdb
from .ai import ensure_ai_ending

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)])


@router.get("/endings")
def endings_by_status(status: str = "pending", db: Session = Depends(get_db)):
    if status not in ("pending", "approved", "rejected"):
        raise HTTPException(400, "Неверный статус")
    rows = db.scalars(select(Ending).where(Ending.status == status).order_by(Ending.id).limit(200)).all()
    return [
        {
            "id": e.id,
            "title_id": e.title_id,
            "title": e.title.title,
            "season": e.season,
            "author": e.author.username if e.author else "редакция",
            "author_id": e.author_id,
            "text": e.text,
            "created_at": e.created_at.isoformat(),
        }
        for e in rows
    ]


@router.post("/endings/{ending_id}/status")
def set_status(ending_id: int, data: StatusIn, db: Session = Depends(get_db)):
    e = db.get(Ending, ending_id)
    if e is None:
        raise HTTPException(404, "Концовка не найдена")
    e.status = data.status
    db.commit()
    return {"ok": True}


@router.get("/reports")
def open_reports(db: Session = Depends(get_db)):
    reports = db.scalars(
        select(Report).where(Report.resolved.is_(False)).order_by(Report.id).limit(200)
    ).all()
    out = []
    for r in reports:
        reporter = db.get(User, r.reporter_id)
        if r.ending_id is not None:
            e = db.get(Ending, r.ending_id)
            if e is None:
                continue
            target = {"kind": "ending", "id": e.id, "text": e.text, "title_id": e.title_id,
                      "author": e.author.username if e.author else "редакция",
                      "author_id": e.author_id}
        else:
            c = db.get(Comment, r.comment_id)
            if c is None:
                continue
            target = {"kind": "comment", "id": c.id, "text": c.text, "title_id": None,
                      "author": c.user.username, "author_id": c.user_id}
        out.append({"id": r.id, "reason": r.reason, "reporter": reporter.username if reporter else "?",
                    "created_at": r.created_at.isoformat(), "target": target})
    return out


@router.post("/reports/{report_id}/resolve")
def resolve_report(report_id: int, db: Session = Depends(get_db)):
    r = db.get(Report, report_id)
    if r is None:
        raise HTTPException(404, "Жалоба не найдена")
    r.resolved = True
    db.commit()
    return {"ok": True}


@router.post("/users/{user_id}/ban")
def ban_user(user_id: int, data: BanIn, me: User = Depends(require_admin), db: Session = Depends(get_db)):
    u = db.get(User, user_id)
    if u is None:
        raise HTTPException(404, "Пользователь не найден")
    if u.is_admin or u.id == me.id:
        raise HTTPException(400, "Нельзя заблокировать администратора")
    u.is_banned = data.banned
    if data.banned:
        db.execute(delete(AuthSession).where(AuthSession.user_id == u.id))
    db.commit()
    return {"ok": True}


@router.post("/sync")
def sync_catalog(db: Session = Depends(get_db)):
    if not tmdb.enabled:
        raise HTTPException(400, "TMDB_API_KEY не задан")
    try:
        imported = sync_popular(db)
        enrich_missing(db)
    except TMDBError as e:
        raise HTTPException(502, str(e)) from None
    return {"imported": imported}


@router.post("/ai/generate")
def ai_generate(limit: int = 5, db: Session = Depends(get_db)):
    """Создаёт ИИ-концовки для популярных фильмов/сезонов, у которых ещё нет концовок."""
    if not settings.ai_enabled:
        raise HTTPException(400, "ИИ не настроен (нужны переменные AI_* или ANTHROPIC_API_KEY)")
    limit = min(max(limit, 1), 10)
    have = {(a, b) for a, b in db.execute(select(Ending.title_id, Ending.season).where(Ending.status == "approved"))}
    tried = {(a, b) for a, b in db.execute(select(AiAttempt.title_id, AiAttempt.season))}
    todo = []
    for t in db.scalars(select(Title).order_by(Title.popularity.desc(), Title.id).limit(300)):
        seasons = [0] if t.media_type == "movie" else range(1, (t.seasons or 1) + 1)
        todo += [(t, s) for s in seasons if (t.id, s) not in have and (t.id, s) not in tried]
    stats = {"created": 0, "none": 0, "errors": 0}
    done = 0
    for t, s in todo[:limit]:
        status, _ending = ensure_ai_ending(db, t, s)
        done += 1
        if status == "created":
            stats["created"] += 1
        elif status in ("none", "exists"):
            stats["none"] += 1
        else:
            stats["errors"] += 1
            if status == "limit":
                break
    stats["left"] = max(len(todo) - done, 0)
    return stats
