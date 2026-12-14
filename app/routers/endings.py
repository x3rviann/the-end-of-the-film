from collections import defaultdict
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..deps import get_current_user, require_user, user_limit
from ..models import AiAttempt, Comment, Ending, Report, Title, User, Vote
from ..schemas import CommentIn, EndingIn, ReportIn, VoteIn

router = APIRouter(tags=["endings"])


def _comment_out(c: Comment, me: Optional[User]) -> dict:
    return {
        "id": c.id,
        "author": c.user.username,
        "text": c.text,
        "created_at": c.created_at.isoformat(),
        "can_delete": bool(me and (me.is_admin or me.id == c.user_id)),
    }


def serialize_endings(db: Session, rows: list, me: Optional[User]) -> list:
    ids = [e.id for e in rows]
    counts = {i: {1: 0, -1: 0} for i in ids}
    mine: dict = {}
    comments = defaultdict(list)
    if ids:
        for eid, val, n in db.execute(
            select(Vote.ending_id, Vote.value, func.count())
            .where(Vote.ending_id.in_(ids))
            .group_by(Vote.ending_id, Vote.value)
        ):
            counts[eid][val] = n
        if me:
            mine = {
                eid: val
                for eid, val in db.execute(
                    select(Vote.ending_id, Vote.value).where(
                        Vote.user_id == me.id, Vote.ending_id.in_(ids)
                    )
                )
            }
        for c in db.scalars(select(Comment).where(Comment.ending_id.in_(ids)).order_by(Comment.id)):
            comments[c.ending_id].append(_comment_out(c, me))
    out = []
    for e in rows:
        up, down = counts[e.id][1], counts[e.id][-1]
        out.append({
            "id": e.id,
            "title_id": e.title_id,
            "season": e.season,
            "author": "ИИ" if e.is_ai else (e.author.username if e.author else "редакция"),
            "ai": bool(e.is_ai),
            "text": e.text,
            "status": e.status,
            "created_at": e.created_at.isoformat(),
            "up": up,
            "down": down,
            "my": mine.get(e.id, 0),
            "mine": bool(me and e.author_id == me.id),
            "can_delete": bool(me and (me.is_admin or e.author_id == me.id)),
            "comments": comments.get(e.id, []),
        })
    out.sort(key=lambda x: (-(x["up"] - x["down"]), -x["id"]))
    return out


def _vote_state(db: Session, ending_id: int, user_id: int) -> dict:
    up = down = 0
    for val, n in db.execute(
        select(Vote.value, func.count()).where(Vote.ending_id == ending_id).group_by(Vote.value)
    ):
        if val == 1:
            up = n
        else:
            down = n
    my = db.scalar(select(Vote.value).where(Vote.ending_id == ending_id, Vote.user_id == user_id))
    return {"up": up, "down": down, "my": my or 0}


@router.get("/titles/{title_id}/endings")
def title_endings(
    title_id: int,
    season: int = 1,
    db: Session = Depends(get_db),
    me: Optional[User] = Depends(get_current_user),
):
    title = db.get(Title, title_id)
    if title is None:
        raise HTTPException(404, "Фильм не найден")
    cond = Ending.title_id == title_id
    stmt = select(Ending).where(cond)
    stmt = stmt.where(Ending.season == (max(season, 1) if title.media_type == "tv" else 0))
    visible = Ending.status == "approved"
    if me:  # автор видит и свои концовки на модерации / отклонённые
        visible = or_(visible, Ending.author_id == me.id)
    rows = db.scalars(stmt.where(visible)).all()
    return serialize_endings(db, rows, me)


@router.post("/endings", status_code=201)
def create_ending(data: EndingIn, me: User = Depends(require_user), db: Session = Depends(get_db)):
    user_limit("ending", me, 10, 3600)
    title = db.get(Title, data.title_id)
    if title is None:
        raise HTTPException(404, "Фильм не найден")
    if title.media_type == "movie":
        season = 0
    else:
        season = data.season or 1
        if season > (title.seasons or 100):
            raise HTTPException(400, "В этом сериале нет такого сезона")
    approved = me.is_admin or settings.auto_approve
    e = Ending(title_id=title.id, season=season, author_id=me.id, text=data.text,
               status="approved" if approved else "pending")
    db.add(e)
    db.commit()
    return {"id": e.id, "title_id": title.id, "season": season, "status": e.status}


@router.delete("/endings/{ending_id}", status_code=204)
def delete_ending(ending_id: int, me: User = Depends(require_user), db: Session = Depends(get_db)):
    e = db.get(Ending, ending_id)
    if e is None:
        raise HTTPException(404, "Концовка не найдена")
    if not (me.is_admin or e.author_id == me.id):
        raise HTTPException(403, "Недостаточно прав")
    if e.is_ai:  # удалённый ИИ-текст заново не генерируем
        attempt = db.scalar(select(AiAttempt).where(AiAttempt.title_id == e.title_id, AiAttempt.season == e.season))
        if attempt:
            attempt.status = "removed"
    db.delete(e)
    db.commit()
    return Response(status_code=204)


@router.put("/endings/{ending_id}/vote")
def vote(ending_id: int, data: VoteIn, me: User = Depends(require_user), db: Session = Depends(get_db)):
    user_limit("vote", me, 60, 60)
    e = db.get(Ending, ending_id)
    if e is None or e.status != "approved":
        raise HTTPException(404, "Концовка не найдена")
    if e.author_id == me.id:
        raise HTTPException(400, "Нельзя голосовать за свою концовку")
    v = db.get(Vote, (ending_id, me.id))
    if data.value == 0:
        if v:
            db.delete(v)
    elif v:
        v.value = data.value
    else:
        db.add(Vote(ending_id=ending_id, user_id=me.id, value=data.value))
    try:
        db.commit()
    except IntegrityError:  # двойной клик: голос уже записан параллельным запросом
        db.rollback()
    return _vote_state(db, ending_id, me.id)


@router.post("/endings/{ending_id}/comments", status_code=201)
def add_comment(ending_id: int, data: CommentIn, me: User = Depends(require_user),
                db: Session = Depends(get_db)):
    user_limit("comment", me, 10, 60)
    e = db.get(Ending, ending_id)
    if e is None or e.status != "approved":
        raise HTTPException(404, "Концовка не найдена")
    c = Comment(ending_id=ending_id, user_id=me.id, text=data.text)
    c.user = me
    db.add(c)
    db.commit()
    return _comment_out(c, me)


@router.delete("/comments/{comment_id}", status_code=204)
def delete_comment(comment_id: int, me: User = Depends(require_user), db: Session = Depends(get_db)):
    c = db.get(Comment, comment_id)
    if c is None:
        raise HTTPException(404, "Комментарий не найден")
    if not (me.is_admin or c.user_id == me.id):
        raise HTTPException(403, "Недостаточно прав")
    db.delete(c)
    db.commit()
    return Response(status_code=204)


@router.post("/reports", status_code=201)
def create_report(data: ReportIn, me: User = Depends(require_user), db: Session = Depends(get_db)):
    user_limit("report", me, 10, 3600)
    if (data.ending_id is None) == (data.comment_id is None):
        raise HTTPException(400, "Укажите, на что жалоба")
    if data.ending_id is not None:
        target = db.get(Ending, data.ending_id)
        owner_id = target.author_id if target else None
    else:
        target = db.get(Comment, data.comment_id)
        owner_id = target.user_id if target else None
    if target is None:
        raise HTTPException(404, "Не найдено")
    if owner_id == me.id:
        raise HTTPException(400, "Нельзя пожаловаться на себя")
    dup = db.scalar(
        select(Report.id).where(
            Report.reporter_id == me.id,
            Report.resolved.is_(False),
            Report.ending_id == data.ending_id if data.ending_id is not None
            else Report.comment_id == data.comment_id,
        )
    )
    if dup:
        raise HTTPException(409, "Вы уже отправляли жалобу")
    db.add(Report(reporter_id=me.id, ending_id=data.ending_id, comment_id=data.comment_id,
                  reason=data.reason))
    db.commit()
    return {"ok": True}
