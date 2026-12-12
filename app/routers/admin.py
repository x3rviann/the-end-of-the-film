from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import require_admin
from ..models import AuthSession, Comment, Ending, Report, User
from ..schemas import BanIn, StatusIn
from ..services import enrich_missing, sync_popular
from ..tmdb import TMDBError, tmdb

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
