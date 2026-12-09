"""Review fixes: login is rate limited, hashes off the event loop, doesn't leak which emails exist;
changing a password, role or active flag revokes existing tokens."""

import threading

from app.auth import routes as auth_routes

PASSWORD = "Passw0rd!long"


async def _login(client, email, password=PASSWORD, ip=None):
    headers = {"X-Forwarded-For": ip} if ip else {}
    return await client.post("/auth/login", json={"email": email, "password": password}, headers=headers)


async def test_login_rate_limited_after_five_failures_per_email(client, admin_user):
    for _ in range(5):
        assert (await _login(client, "admin@example.com", "wrong")).status_code == 401
    blocked = await _login(client, "admin@example.com")  # even the right password
    assert blocked.status_code == 429
    assert "Retry-After" in blocked.headers


async def test_successful_logins_do_not_count_towards_limit(client, admin_user):
    for _ in range(8):
        assert (await _login(client, "admin@example.com")).status_code == 200


async def test_rate_limit_is_per_email(client, admin_user, member_user):
    for _ in range(5):
        await _login(client, "admin@example.com", "wrong")
    assert (await _login(client, "member@example.com")).status_code == 200


async def test_unknown_email_still_runs_password_hash(client, monkeypatch):
    calls = []
    real = auth_routes.verify_password

    def spy(password, password_hash):
        calls.append(password_hash)
        return real(password, password_hash)

    monkeypatch.setattr(auth_routes, "verify_password", spy)
    resp = await _login(client, "nobody@example.com")
    assert resp.status_code == 401
    assert len(calls) == 1  # a dummy hash is checked so timing doesn't reveal unknown emails


async def test_password_check_runs_off_the_event_loop(client, admin_user, monkeypatch):
    threads = []
    real = auth_routes.verify_password

    def spy(password, password_hash):
        threads.append(threading.current_thread())
        return real(password, password_hash)

    monkeypatch.setattr(auth_routes, "verify_password", spy)
    assert (await _login(client, "admin@example.com")).status_code == 200
    assert threads and threads[0] is not threading.main_thread()


async def _tokens(client, email="member@example.com"):
    return (await _login(client, email)).json()


async def test_password_reset_revokes_existing_tokens(client, admin_user, member_user, auth_headers):
    old = await _tokens(client)
    resp = await client.patch(f"/users/{member_user.id}", headers=auth_headers(admin_user), json={"password": "Brand-new-pass-1"})
    assert resp.status_code == 200
    assert (await client.get("/auth/me", headers={"Authorization": f"Bearer {old['access_token']}"})).status_code == 401
    assert (await client.post("/auth/refresh", json={"refresh_token": old["refresh_token"]})).status_code == 401
    assert (await _login(client, "member@example.com", "Brand-new-pass-1")).status_code == 200


async def test_deactivate_then_reactivate_keeps_old_tokens_revoked(client, admin_user, member_user, auth_headers):
    old = await _tokens(client)
    h = auth_headers(admin_user)
    await client.patch(f"/users/{member_user.id}", headers=h, json={"is_active": False})
    await client.patch(f"/users/{member_user.id}", headers=h, json={"is_active": True})
    assert (await client.post("/auth/refresh", json={"refresh_token": old["refresh_token"]})).status_code == 401


async def test_role_change_revokes_tokens(client, admin_user, member_user, auth_headers):
    old = await _tokens(client)
    await client.patch(f"/users/{member_user.id}", headers=auth_headers(admin_user), json={"role": "admin"})
    assert (await client.get("/auth/me", headers={"Authorization": f"Bearer {old['access_token']}"})).status_code == 401


async def test_name_change_keeps_tokens(client, admin_user, member_user, auth_headers):
    old = await _tokens(client)
    await client.patch(f"/users/{member_user.id}", headers=auth_headers(admin_user), json={"name": "New Name"})
    assert (await client.get("/auth/me", headers={"Authorization": f"Bearer {old['access_token']}"})).status_code == 200
