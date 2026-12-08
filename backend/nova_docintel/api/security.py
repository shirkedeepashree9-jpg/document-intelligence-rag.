from time import time
from typing import Annotated

import jwt
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import ValidationError

from .http import ApiError
from .schemas import Identity, Role
from .settings import Settings

BEARER = HTTPBearer(auto_error=False, scheme_name="NovaJWT")
MAX_TOKEN_SECONDS = 3600


def issue_token(settings: Settings, subject: str, role: Role, seconds: int) -> str:
    if settings.jwt_secret is None or not 1 <= seconds <= MAX_TOKEN_SECONDS:
        raise ValueError("configure the signing secret and choose a lifetime from 1 to 3600 seconds")
    issued = int(time())
    claims = Identity(sub=subject, role=role, iat=issued, exp=issued + seconds)
    return jwt.encode(
        {**claims.model_dump(), "iss": settings.jwt_issuer, "aud": settings.jwt_audience},
        settings.jwt_secret.get_secret_value(), algorithm="HS256",
    )


def authenticate(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(BEARER)],
) -> Identity:
    settings: Settings = request.app.state.settings
    if settings.jwt_secret is None:
        raise ApiError(503, "authentication_unconfigured", "Authentication is unavailable.")
    if credentials is None or len(credentials.credentials) > 4096:
        raise ApiError(401, "invalid_token", "A valid bearer token is required.", {"WWW-Authenticate": "Bearer"})
    try:
        claims = jwt.decode(
            credentials.credentials, settings.jwt_secret.get_secret_value(), algorithms=["HS256"],
            issuer=settings.jwt_issuer, audience=settings.jwt_audience,
            options={"require": ["sub", "role", "iat", "exp", "iss", "aud"]},
        )
        identity = Identity.model_validate(claims, strict=True)
        if not 0 < identity.exp - identity.iat <= MAX_TOKEN_SECONDS:
            raise ValueError("invalid token lifetime")
    except (jwt.InvalidTokenError, ValidationError, ValueError):
        raise ApiError(401, "invalid_token", "A valid bearer token is required.", {"WWW-Authenticate": "Bearer"}) from None
    request.app.state.subject_limiter.check(identity.sub)
    return identity


Actor = Annotated[Identity, Depends(authenticate)]


def admin(actor: Actor) -> Identity:
    if actor.role != "admin":
        raise ApiError(403, "role_forbidden", "This operation requires the admin role.")
    return actor


Admin = Annotated[Identity, Depends(admin)]
