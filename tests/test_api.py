def _first_movie(client):
    titles = client.get("/api/titles?type=movie").json()
    assert titles, "демо-данные не созданы"
    return titles[0]


def test_catalog_and_search(anon):
    all_titles = anon.get("/api/titles").json()
    assert {t["type"] for t in all_titles} == {"movie", "tv"}
    found = anon.get("/api/titles?q=inter").json()
    assert [t["original"] for t in found] == ["Interstellar"]
    assert anon.get("/api/titles?type=bogus").status_code == 400


def test_auth_flow(anon, make_user):
    c = make_user("alice")
    assert c.get("/api/auth/me").json()["username"] == "alice"
    # повторная регистрация того же имени (в другом регистре)
    r = anon.post("/api/auth/register", json={"username": "ALICE", "password": "password123"})
    assert r.status_code == 409
    # неверный пароль
    r = anon.post("/api/auth/login", json={"username": "alice", "password": "wrong"})
    assert r.status_code == 401
    # выход
    c.post("/api/auth/logout")
    assert c.get("/api/auth/me").json() is None


def test_ending_moderation_votes_comments(anon, make_user):
    author = make_user("author1")
    voter = make_user("voter1")
    boss = make_user("boss")  # имя из ADMIN_USERNAMES -> админ
    assert boss.get("/api/auth/me").json()["is_admin"] is True

    movie = _first_movie(anon)
    r = anon.post("/api/endings", json={"title_id": movie["id"], "text": "Длинная концовка"})
    assert r.status_code == 401

    r = author.post("/api/endings", json={"title_id": movie["id"], "text": "Все умерли, но потом воскресли."})
    assert r.status_code == 201 and r.json()["status"] == "pending"
    eid = r.json()["id"]

    # на модерации: видит только автор
    url = f"/api/titles/{movie['id']}/endings"
    assert eid not in [e["id"] for e in anon.get(url).json()]
    assert eid in [e["id"] for e in author.get(url).json()]

    # обычный пользователь не может в админку
    assert voter.get("/api/admin/endings").status_code == 403
    pending = boss.get("/api/admin/endings").json()
    assert eid in [e["id"] for e in pending]
    assert boss.post(f"/api/admin/endings/{eid}/status", json={"status": "approved"}).status_code == 200

    assert eid in [e["id"] for e in anon.get(url).json()]

    # голоса: нельзя за себя, повторный голос заменяет прежний, 0 снимает
    assert author.put(f"/api/endings/{eid}/vote", json={"value": 1}).status_code == 400
    assert voter.put(f"/api/endings/{eid}/vote", json={"value": 1}).json() == {"up": 1, "down": 0, "my": 1}
    assert voter.put(f"/api/endings/{eid}/vote", json={"value": -1}).json() == {"up": 0, "down": 1, "my": -1}
    assert voter.put(f"/api/endings/{eid}/vote", json={"value": 0}).json() == {"up": 0, "down": 0, "my": 0}

    # комментарии
    c = voter.post(f"/api/endings/{eid}/comments", json={"text": "Спасибо!"})
    assert c.status_code == 201
    cid = c.json()["id"]
    listed = next(e for e in anon.get(url).json() if e["id"] == eid)
    assert [x["text"] for x in listed["comments"]] == ["Спасибо!"]

    # жалоба -> админ удаляет комментарий
    assert author.post("/api/reports", json={"comment_id": cid, "reason": "спам"}).status_code == 201
    assert author.post("/api/reports", json={"comment_id": cid, "reason": "спам"}).status_code == 409
    reports = boss.get("/api/admin/reports").json()
    assert reports and reports[0]["target"]["kind"] == "comment"
    assert boss.delete(f"/api/comments/{cid}").status_code == 204
    assert boss.get("/api/admin/reports").json() == []


def test_ban_blocks_access(anon, make_user):
    victim = make_user("victim1")
    # админ "boss" создан в предыдущем тесте: логинимся заново
    from fastapi.testclient import TestClient
    from app.main import app
    admin = TestClient(app)
    assert admin.post("/api/auth/login", json={"username": "boss", "password": "password123"}).status_code == 200
    uid = victim.get("/api/auth/me").json()["id"]
    assert admin.post(f"/api/admin/users/{uid}/ban", json={"banned": True}).status_code == 200
    assert victim.get("/api/auth/me").json() is None
    r = anon.post("/api/auth/login", json={"username": "victim1", "password": "password123"})
    assert r.status_code == 403


def test_cross_origin_write_rejected(anon):
    r = anon.post("/api/auth/logout", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
