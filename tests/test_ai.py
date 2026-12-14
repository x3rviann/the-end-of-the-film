import pytest

import app.ai as ai
import app.routers.ai as ai_router
from app.config import settings
from app.db import SessionLocal
from app.models import Title


def _new_title(n, media="movie", seasons=None):
    with SessionLocal() as db:
        t = Title(tmdb_id=990000 + n, media_type=media, title=f"Тестовый {n}", original_title=f"Test {n}",
                  year=2020, overview="", seasons=seasons)
        db.add(t)
        db.commit()
        return t.id


@pytest.fixture
def ai_on(monkeypatch):
    monkeypatch.setattr(settings, "ai_provider", "openai")
    calls = []

    def fake(title, season):
        calls.append((title.id, season))
        return "Герои побеждают злодея, но платят за это высокую цену. Город спасён."

    monkeypatch.setattr(ai_router, "generate_ending", fake)
    return calls


def test_parse_answer():
    assert ai.parse_answer("NO_DATA") is None
    assert ai.parse_answer("") is None
    assert ai.parse_answer("**Кобб** возвращается домой к детям и запускает волчок.") == \
        "Кобб возвращается домой к детям и запускает волчок."
    assert len(ai.parse_answer("Предложение. " * 200)) <= ai.MAX_CHARS


def test_ai_disabled(anon, monkeypatch):
    monkeypatch.setattr(settings, "ai_provider", "")
    tid = _new_title(1)
    assert anon.get("/api/meta").json() == {"ai": False}
    assert anon.post(f"/api/titles/{tid}/ai-ending").json()["status"] == "unavailable"


def test_ai_ending_created_once_and_marked(anon, ai_on):
    tid = _new_title(2)
    assert anon.get("/api/meta").json() == {"ai": True}
    r = anon.post(f"/api/titles/{tid}/ai-ending").json()
    assert r["status"] == "created"
    e = r["ending"]
    assert e["ai"] is True and e["author"] == "ИИ" and e["status"] == "approved"
    # повторный запрос не тратит запрос к ИИ
    assert anon.post(f"/api/titles/{tid}/ai-ending").json()["status"] == "exists"
    assert ai_on == [(tid, 0)]
    listed = anon.get(f"/api/titles/{tid}/endings").json()
    assert [x["ai"] for x in listed] == [True]


def test_ai_no_data_is_remembered(anon, monkeypatch):
    monkeypatch.setattr(settings, "ai_provider", "openai")
    calls = []
    monkeypatch.setattr(ai_router, "generate_ending", lambda t, s: calls.append(1))  # возвращает None
    tid = _new_title(3)
    assert anon.post(f"/api/titles/{tid}/ai-ending").json()["status"] == "none"
    assert anon.post(f"/api/titles/{tid}/ai-ending").json()["status"] == "none"
    assert len(calls) == 1


def test_ai_provider_error_has_cooldown(anon, monkeypatch):
    monkeypatch.setattr(settings, "ai_provider", "openai")
    calls = []

    def boom(t, s):
        calls.append(1)
        raise ai.AIError("down")

    monkeypatch.setattr(ai_router, "generate_ending", boom)
    tid = _new_title(4)
    assert anon.post(f"/api/titles/{tid}/ai-ending").json()["status"] == "error"
    assert anon.post(f"/api/titles/{tid}/ai-ending").json()["status"] == "error"
    assert len(calls) == 1  # повтор не уходит к провайдеру 2 минуты


def test_ai_seasons(anon, ai_on):
    tid = _new_title(5, media="tv", seasons=2)
    assert anon.post(f"/api/titles/{tid}/ai-ending?season=3").status_code == 400
    assert anon.post(f"/api/titles/{tid}/ai-ending?season=2").json()["status"] == "created"
    assert anon.post(f"/api/titles/{tid}/ai-ending?season=1").json()["status"] == "created"
    assert sorted(ai_on) == [(tid, 1), (tid, 2)]


def test_admin_delete_blocks_regeneration(anon, make_user, ai_on):
    boss = make_user("boss2")  # имя из ADMIN_USERNAMES
    tid = _new_title(6)
    eid = anon.post(f"/api/titles/{tid}/ai-ending").json()["ending"]["id"]
    assert boss.delete(f"/api/endings/{eid}").status_code == 204
    assert anon.post(f"/api/titles/{tid}/ai-ending").json()["status"] == "none"
    assert len(ai_on) == 1


def test_daily_limit(anon, monkeypatch, ai_on):
    monkeypatch.setattr(settings, "ai_daily_limit", 0)
    tid = _new_title(7)
    assert anon.post(f"/api/titles/{tid}/ai-ending").json()["status"] == "limit"
    assert ai_on == []


def test_admin_bulk_requires_admin(anon, make_user, ai_on):
    user = make_user("plainuser")
    assert user.post("/api/admin/ai/generate").status_code == 403
