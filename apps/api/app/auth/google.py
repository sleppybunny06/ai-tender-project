"""Sign in with Google through Firebase Authentication.

The browser signs in with Google in a Firebase popup and hands us the Firebase ID token once. We
check it against Google's public keys and only then say which email it belongs to. Firebase is only
the identity check: the session is the app's own (see app/auth/routes.py).
"""

from collections.abc import Callable

import jwt
from fastapi import HTTPException, status
from jwt import PyJWKClient

from app.config import get_settings

KEYS_URL = "https://www.googleapis.com/service_accounts/v1/jwk/securetoken@system.gserviceaccount.com"
_jwks: PyJWKClient | None = None


class GoogleTokenInvalid(Exception):
    """Not a Firebase ID token for this project: bad signature, wrong audience or issuer, expired."""


class GoogleNotAllowed(Exception):
    """A genuine token, but not a verified Google account."""


def _default_jwks() -> PyJWKClient:
    global _jwks
    if _jwks is None:
        _jwks = PyJWKClient(KEYS_URL, cache_keys=True)
    return _jwks


def verify_firebase_token(token: str, project_id: str, *, jwks: PyJWKClient | None = None) -> str:
    """The token's email, lower-cased, once the token is proven to be a Google sign-in for this project.
    Blocking (fetches Google's keys on first use): call it from a thread."""
    try:
        key = (jwks or _default_jwks()).get_signing_key_from_jwt(token).key
        claims = jwt.decode(
            token,
            key,
            algorithms=["RS256"],
            audience=project_id,
            issuer=f"https://securetoken.google.com/{project_id}",
            options={"require": ["exp", "iat", "aud", "iss", "sub"]},
        )
    except (jwt.PyJWTError, ValueError) as exc:
        raise GoogleTokenInvalid(str(exc)) from None
    email = str(claims.get("email") or "").strip().lower()
    provider = (claims.get("firebase") or {}).get("sign_in_provider")
    if not email or claims.get("email_verified") is not True or provider != "google.com":
        raise GoogleNotAllowed()
    return email


def get_google_verifier() -> Callable[[str], str]:
    """FastAPI dependency: the token checker for the configured Firebase project. Tests override it."""
    project_id = get_settings().firebase_project_id
    if not project_id:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "google login is not set up")
    return lambda token: verify_firebase_token(token, project_id)
