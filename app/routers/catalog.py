from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select, tuple_
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Ending, Title
from ..services import endings_counts, title_out, upsert_titles
from ..tmdb import TMDBError, tmdb

router = APIRouter(tags=["catalog"])

LIMIT = 30


def _like(q: str) -> str:
    escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


@router.get("/titles")
def list_titles(q: str = "", type: str = "all", db: Session = Depends(get_db)):
    q = q.strip()[:100]
    if type not in ("all", "movie", "tv"):
        raise HTTPException(400, "Неверный тип")

    # Поиск: если настроен TMDB — берём его выдачу (она знает альтернативные названия)
    if len(q) >= 2 and tmdb.enabled:
        try:
            items = tmdb.search(q)
        except TMDBError:
            items = []
        if items:
            upsert_titles(db, items)
            keys = list(dict.fromkeys((i["media_type"], i["tmdb_id"]) for i in items))
            rows = db.scalars(
                select(Title).where(tuple_(Title.media_type, Title.tmdb_id).in_(keys))
            ).all()
            order = {k: n for n, k in enumerate(keys)}
            rows.sort(key=lambda t: order[(t.media_type, t.tmdb_id)])
            if type != "all":
                rows = [t for t in rows if t.media_type == type]
            counts = endings_counts(db, [t.id for t in rows])
            return [title_out(t, counts.get(t.id, 0)) for t in rows]

    # Локальный каталог: сначала тайтлы с концовками, затем по популярности
    cnt = (
        select(Ending.title_id.label("tid"), func.count().label("n"))
        .where(Ending.status == "approved")
        .group_by(Ending.title_id)
        .subquery()
    )
    stmt = select(Title, func.coalesce(cnt.c.n, 0)).outerjoin(cnt, cnt.c.tid == Title.id)
    if type != "all":
        stmt = stmt.where(Title.media_type == type)
    if q:
        pat = _like(q)
        stmt = stmt.where(Title.title.ilike(pat, escape="\\") | Title.original_title.ilike(pat, escape="\\"))
    stmt = stmt.order_by(func.coalesce(cnt.c.n, 0).desc(), Title.popularity.desc(), Title.id).limit(LIMIT)
    return [title_out(t, n) for t, n in db.execute(stmt).all()]


@router.get("/titles/{title_id}")
def get_title(title_id: int, db: Session = Depends(get_db)):
    t = db.get(Title, title_id)
    if t is None:
        raise HTTPException(404, "Фильм не найден")
    if t.media_type == "tv" and t.seasons is None and tmdb.enabled:
        try:
            data = tmdb.details("tv", t.tmdb_id)
            if data:
                upsert_titles(db, [data])
                db.refresh(t)
        except TMDBError:
            pass
    return title_out(t, endings_counts(db, [t.id]).get(t.id, 0))
