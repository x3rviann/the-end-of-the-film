"""Логика каталога: импорт из TMDB, сидирование демо-данных, сериализация."""
import logging
from typing import Iterable

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .config import settings
from .db import SessionLocal
from .models import Ending, Title, User
from .tmdb import TMDBError, poster_url, tmdb

log = logging.getLogger("endfilm")

DEMO_TITLES = [
    dict(tmdb_id=157336, media_type="movie", title="Интерстеллар", original_title="Interstellar",
         year=2014, genre="Фантастика", overview="Путешествие за пределы времени и пространства."),
    dict(tmdb_id=27205, media_type="movie", title="Начало", original_title="Inception",
         year=2010, genre="Триллер", overview="Где заканчивается сон и начинается реальность?"),
    dict(tmdb_id=1396, media_type="tv", title="Во все тяжкие", original_title="Breaking Bad",
         year=2008, genre="Драма", seasons=5, overview="История, в которой всё зашло слишком далеко."),
]
DEMO_ENDINGS = [
    (157336, 0, "Из пространства за чёрной дырой Купер через часы передаёт дочери данные. Мёрф решает уравнение и спасает человечество. Купер встречает уже пожилую дочь и улетает к Бренд."),
    (27205, 0, "Кобб возвращается домой к детям и запускает волчок, но не дожидается результата. Фильм обрывается, пока волчок крутится: сон это или явь, остаётся загадкой."),
    (1396, 1, "Уолт под именем Хайзенберг заключает сделку с наркоторговцем Туко и видит, насколько тот опасен."),
    (1396, 2, "Скайлер узнаёт о лжи и хочет, чтобы Уолт ушёл. Над городом сталкиваются два самолёта."),
    (1396, 3, "Чтобы спасти себя и Уолта, Джесси стреляет в химика Гейла."),
    (1396, 4, "Уолт взрывает Гуса Фринга. Выясняется, что мальчика Брока отравил тоже Уолт."),
    (1396, 5, "Уолт устраивает передачу денег сыну, расправляется с бандой Джека, освобождает Джесси и умирает в лаборатории."),
]


def title_out(t: Title, endings_count: int = 0) -> dict:
    return {
        "id": t.id,
        "type": t.media_type,
        "title": t.title,
        "original": t.original_title or t.title,
        "year": t.year,
        "genre": t.genre,
        "overview": t.overview or "",
        "poster": poster_url(t.poster_path),
        "seasons": (t.seasons or 1) if t.media_type == "tv" else None,
        "endings": endings_count,
    }


def endings_counts(db: Session, title_ids: Iterable[int]) -> dict:
    ids = list(title_ids)
    if not ids:
        return {}
    rows = db.execute(
        select(Ending.title_id, func.count())
        .where(Ending.title_id.in_(ids), Ending.status == "approved")
        .group_by(Ending.title_id)
    ).all()
    return {tid: n for tid, n in rows}


def upsert_titles(db: Session, items: list) -> None:
    if not items:
        return
    ids = {i["tmdb_id"] for i in items}
    existing = {
        (t.media_type, t.tmdb_id): t
        for t in db.scalars(select(Title).where(Title.tmdb_id.in_(ids)))
    }
    for it in items:
        key = (it["media_type"], it["tmdb_id"])
        t = existing.get(key)
        if t is None:
            t = Title(**it)
            db.add(t)
            existing[key] = t
        else:
            for k, v in it.items():
                if k in ("tmdb_id", "media_type") or v in (None, ""):
                    continue  # пустые значения не затирают то, что уже есть
                setattr(t, k, v)
    try:
        db.commit()
    except IntegrityError:  # параллельный запрос успел вставить то же самое
        db.rollback()


def sync_popular(db: Session) -> int:
    items = tmdb.popular()
    upsert_titles(db, items)
    return len(items)


def enrich_missing(db: Session, limit: int = 20) -> int:
    """Дозаполняет постеры/описания/число сезонов у тайтлов, у которых нет постера."""
    done = 0
    rows = db.scalars(select(Title).where(Title.poster_path.is_(None)).limit(limit)).all()
    for t in rows:
        try:
            data = tmdb.details(t.media_type, t.tmdb_id)
        except TMDBError:
            continue
        if data:
            upsert_titles(db, [data])
            done += 1
    return done


def seed_demo(db: Session) -> None:
    if db.scalar(select(func.count()).select_from(Title)):
        return
    by_tmdb = {}
    for d in DEMO_TITLES:
        t = Title(**d)
        db.add(t)
        by_tmdb[d["tmdb_id"]] = t
    db.flush()
    for tmdb_id, season, text in DEMO_ENDINGS:
        db.add(Ending(title_id=by_tmdb[tmdb_id].id, season=season, text=text,
                      author_id=None, status="approved"))
    db.commit()


def promote_admins(db: Session) -> None:
    if settings.admin_usernames:
        db.execute(
            update(User).where(User.username_lower.in_(settings.admin_usernames)).values(is_admin=True)
        )
        db.commit()


def background_sync() -> None:
    """Запускается в фоне при старте, если задан TMDB_API_KEY."""
    try:
        with SessionLocal() as db:
            enrich_missing(db)
            if db.scalar(select(func.count()).select_from(Title)) < 30:
                sync_popular(db)
    except Exception:  # noqa: BLE001 — фон не должен ронять приложение
        log.exception("Фоновая синхронизация TMDB не удалась")
