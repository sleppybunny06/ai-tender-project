from sqlalchemy import select

from app.models import ActivityLog

PASSWORD = "Passw0rd!long"


async def _login(client, email, password=PASSWORD):
    return await client.post("/auth/login", json={"email": email, "password": password})


async def test_login_returns_tokens(client, admin_user):
    resp = await _login(client, "admin@example.com")
    assert resp.status_code == 200
    body = resp.json()
    assert body["access_token"] and body["refresh_token"]
    assert body["token_type"] == "bearer"


async def test_login_is_case_insensitive_on_email(client, admin_user):
    resp = await _login(client, "Admin@Example.com")
    assert resp.status_code == 200


async def test_login_wrong_password_401(client, admin_user):
    wrong = await _login(client, "admin@example.com", "nope")
    unknown = await _login(client, "nobody@example.com")
    assert wrong.status_code == 401
    assert unknown.status_code == 401
    assert wrong.json()["detail"] == unknown.json()["detail"]


async def test_inactive_user_cannot_login(client, session, member_user):
    member_user.is_active = False
    await session.flush()
    resp = await _login(client, "member@example.com")
    assert resp.status_code == 401


async def test_me_requires_token(client, member_user, auth_headers):
    assert (await client.get("/auth/me")).status_code == 401
    resp = await client.get("/auth/me", headers=auth_headers(member_user))
    assert resp.status_code == 200
    body = resp.json()
    assert body["email"] == "member@example.com"
    assert "password_hash" not in body


async def test_refresh_issues_new_pair(client, admin_user):
    tokens = (await _login(client, "admin@example.com")).json()
    resp = await client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert resp.status_code == 200
    me = await client.get("/auth/me", headers={"Authorization": f"Bearer {resp.json()['access_token']}"})
    assert me.status_code == 200


async def test_access_token_rejected_as_refresh(client, admin_user):
    tokens = (await _login(client, "admin@example.com")).json()
    resp = await client.post("/auth/refresh", json={"refresh_token": tokens["access_token"]})
    assert resp.status_code == 401


async def test_refresh_token_rejected_as_access(client, admin_user):
    tokens = (await _login(client, "admin@example.com")).json()
    resp = await client.get("/auth/me", headers={"Authorization": f"Bearer {tokens['refresh_token']}"})
    assert resp.status_code == 401


async def test_member_cannot_create_user_403(client, member_user, auth_headers):
    resp = await client.post(
        "/users",
        headers=auth_headers(member_user),
        json={"email": "x@example.com", "name": "X", "password": PASSWORD, "role": "member"},
    )
    assert resp.status_code == 403


async def test_admin_creates_user_and_activity_logged(client, session, admin_user, auth_headers):
    resp = await client.post(
        "/users",
        headers=auth_headers(admin_user),
        json={"email": "New@Example.com", "name": "New", "password": PASSWORD, "role": "member"},
    )
    assert resp.status_code == 201
    assert resp.json()["email"] == "new@example.com"
    logs = (await session.execute(select(ActivityLog).where(ActivityLog.action == "user.created"))).scalars().all()
    assert len(logs) == 1
    assert logs[0].user_id == admin_user.id
    assert (await _login(client, "new@example.com")).status_code == 200


async def test_duplicate_email_409(client, admin_user, auth_headers):
    resp = await client.post(
        "/users",
        headers=auth_headers(admin_user),
        json={"email": "admin@example.com", "name": "Dup", "password": PASSWORD, "role": "member"},
    )
    assert resp.status_code == 409


async def test_admin_updates_and_deactivates_user(client, admin_user, member_user, auth_headers):
    resp = await client.patch(f"/users/{member_user.id}", headers=auth_headers(admin_user), json={"is_active": False})
    assert resp.status_code == 200
    assert resp.json()["is_active"] is False
    assert (await _login(client, "member@example.com")).status_code == 401


async def test_list_users_admin_only(client, admin_user, member_user, auth_headers):
    assert (await client.get("/users", headers=auth_headers(member_user))).status_code == 403
    resp = await client.get("/users", headers=auth_headers(admin_user))
    assert resp.status_code == 200
    assert {u["email"] for u in resp.json()} == {"admin@example.com", "member@example.com"}


async def test_no_public_signup_route(client):
    resp = await client.post("/auth/register", json={"email": "a@b.com", "password": PASSWORD})
    assert resp.status_code == 404
