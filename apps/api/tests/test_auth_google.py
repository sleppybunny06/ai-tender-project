"""Sign in with Google: Firebase ID tokens verified against Google's keys, matched to existing users."""

import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.auth.google import GoogleNotAllowed, GoogleTokenInvalid, get_google_verifier, verify_firebase_token
from app.auth.ratelimit import login_limiter

PROJECT = "proj"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class FakeJwks:
    """Stands in for PyJWKClient: always hands out the public half of KEY."""

    class _Signing:
        key = KEY.public_key()

    def get_signing_key_from_jwt(self, token: str):
        return self._Signing()


def make_token(key=KEY, **overrides) -> str:
    now = int(time.time())
    claims = {
        "aud": PROJECT,
        "iss": f"https://securetoken.google.com/{PROJECT}",
        "sub": "uid-1",
        "iat": now,
        "exp": now + 300,
        "email": "Member@Example.com",
        "email_verified": True,
        "firebase": {"sign_in_provider": "google.com"},
    }
    claims.update(overrides)
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": "k1"})


def verify(token: str) -> str:
    return verify_firebase_token(token, PROJECT, jwks=FakeJwks())


@pytest.fixture(autouse=True)
def _fresh_limits():
    login_limiter.reset()
    yield
    login_limiter.reset()


# --- verify_firebase_token -------------------------------------------------------------------


def test_verify_returns_lowercased_email():
    assert verify(make_token()) == "member@example.com"


def test_wrong_audience_is_401():
    with pytest.raises(GoogleTokenInvalid):
        verify(make_token(aud="someone-elses-project"))


def test_wrong_issuer_is_invalid():
    with pytest.raises(GoogleTokenInvalid):
        verify(make_token(iss="https://securetoken.google.com/someone-elses-project"))


def test_expired_is_invalid():
    with pytest.raises(GoogleTokenInvalid):
        verify(make_token(exp=int(time.time()) - 60))


def test_foreign_key_is_401():
    with pytest.raises(GoogleTokenInvalid):
        verify(make_token(key=OTHER_KEY))


def test_garbage_is_invalid():
    with pytest.raises(GoogleTokenInvalid):
        verify("not-a-token")


def test_unverified_or_other_provider_is_403():
    with pytest.raises(GoogleNotAllowed):
        verify(make_token(email_verified=False))
    with pytest.raises(GoogleNotAllowed):
        verify(make_token(firebase={"sign_in_provider": "password"}))
    with pytest.raises(GoogleNotAllowed):
        verify(make_token(email=""))


# --- rate limiting before the email is known ---------------------------------------------------


def test_junk_tokens_from_one_ip_do_not_block_other_ips():
    """Failures recorded before the email is known must not land in one email bucket shared by
    everyone: five junk tokens from one address would lock Google sign-in for the whole team."""
    from app.auth.ratelimit import LoginLimiter

    limiter = LoginLimiter()
    for ip in ("203.0.113.1", "203.0.113.2", "203.0.113.3", "203.0.113.4", "203.0.113.5"):
        limiter.record_failure("", ip)
    assert limiter.retry_after("", "198.51.100.7") is None
    assert limiter.retry_after("member@example.com", "198.51.100.7") is None


def test_unknown_email_failures_still_count_per_ip():
    from app.auth.ratelimit import LoginLimiter

    limiter = LoginLimiter()
    for _ in range(20):
        limiter.record_failure("", "203.0.113.1")
    assert limiter.retry_after("", "203.0.113.1") is not None
    assert limiter.retry_after("", "198.51.100.7") is None


# --- POST /auth/google -----------------------------------------------------------------------


def _use_verifier(client, fn) -> None:
    client._transport.app.dependency_overrides[get_google_verifier] = lambda: fn


async def test_google_login_returns_tokens_for_existing_user(client, member_user):
    _use_verifier(client, verify)
    resp = await client.post("/auth/google", json={"id_token": make_token()})
    assert resp.status_code == 200
    body = resp.json()
    assert body["access_token"] and body["refresh_token"]
    me = await client.get("/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.json()["email"] == "member@example.com"


async def test_google_login_refuses_unknown_email(client, member_user):
    _use_verifier(client, verify)
    resp = await client.post("/auth/google", json={"id_token": make_token(email="stranger@gmail.com")})
    assert resp.status_code == 403
    assert resp.json()["detail"] == "not_invited"


async def test_google_login_refuses_inactive_user(client, session, member_user):
    member_user.is_active = False
    await session.flush()
    _use_verifier(client, verify)
    resp = await client.post("/auth/google", json={"id_token": make_token()})
    assert resp.status_code == 403
    assert resp.json()["detail"] == "not_invited"


async def test_google_login_refuses_unverified_email(client, member_user):
    _use_verifier(client, verify)
    resp = await client.post("/auth/google", json={"id_token": make_token(email_verified=False)})
    assert resp.status_code == 403
    assert resp.json()["detail"] == "not_invited"


async def test_google_login_bad_token_is_401(client, member_user):
    _use_verifier(client, verify)
    resp = await client.post("/auth/google", json={"id_token": make_token(key=OTHER_KEY)})
    assert resp.status_code == 401
    assert resp.json()["detail"] == "invalid google session"


async def test_google_login_is_rate_limited(client, member_user):
    _use_verifier(client, verify)
    for _ in range(5):
        await client.post("/auth/google", json={"id_token": make_token(email="stranger@gmail.com")})
    resp = await client.post("/auth/google", json={"id_token": make_token(email="stranger@gmail.com")})
    assert resp.status_code == 429
    assert resp.headers["retry-after"]


async def test_google_login_not_set_up_is_503(client, member_user, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "firebase_project_id", "")
    resp = await client.post("/auth/google", json={"id_token": make_token()})
    assert resp.status_code == 503
    assert resp.json()["detail"] == "google login is not set up"
