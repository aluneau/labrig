"""Login / logout / status and API tokens (docs/auth.md)"""
import asyncio
import pwd
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models.auth import ApiToken
from app.schemas.auth import AuthStatus, AuthUserOut, LoginRequest, TokenCreate, TokenCreated, TokenOut
from app.services import auth_service
from app.services.auth_service import SESSION_COOKIE, AuthUser, audit_log, limiter
from app.auth_middleware import client_ip

router = APIRouter()

FAILURE_FLOOR = 1.5  # seconds: unknown users answer as slowly as PAM's failure delay


def current_user(request: Request) -> Optional[AuthUser]:
    return request.scope.get("state", {}).get("user")


def require_user(request: Request) -> AuthUser:
    user = current_user(request)
    if user is None:
        raise HTTPException(status_code=401, detail="not authenticated")
    return user


def _secure(request: Request) -> bool:
    if settings.AUTH_COOKIE_SECURE.lower() in ("true", "1", "yes"):
        return True
    if settings.AUTH_COOKIE_SECURE.lower() in ("false", "0", "no"):
        return False
    return request.url.scheme == "https"


def _split(groups: str) -> List[str]:
    return [g.strip() for g in groups.split(",") if g.strip()]


@router.get("/status", response_model=AuthStatus)
def auth_status(request: Request):
    """Public: is login required, and who am I (null when not logged in)"""
    user = current_user(request)
    return AuthStatus(
        enabled=settings.AUTH_ENABLED,
        user=AuthUserOut(name=user.name, role=user.role, via=user.via) if user else None,
        admin_groups=_split(settings.AUTH_ADMIN_GROUPS) if settings.AUTH_ENABLED else [],
        viewer_groups=_split(settings.AUTH_VIEWER_GROUPS) if settings.AUTH_ENABLED else [],
    )


@router.post("/login", response_model=AuthStatus)
async def login(request: Request, response: Response, body: Optional[LoginRequest] = None,
                db: Session = Depends(get_db)):
    """Log in with a Linux account (PAM) and get a session cookie. With an empty body and
    `Authorization: Bearer <token>`, opens a browser session for the token's user (scripts / e2e)."""
    if not settings.AUTH_ENABLED:
        raise HTTPException(status_code=400, detail="authentication is disabled (AUTH_ENABLED=false)")
    ip = client_ip(request.scope)
    user = current_user(request)
    if body is None:
        if user is None or user.via != "token":
            raise HTTPException(status_code=422, detail="username and password are required")
        username, role = user.name, user.role
    else:
        name = body.username.strip()
        wait = limiter.attempt(ip, name)  # counted as a failure until it succeeds
        if wait:
            audit_log.info(f"login throttled user={name} ip={ip} retry_after={wait}s")
            raise HTTPException(status_code=429, detail=f"Too many failed attempts: try again in {wait} s",
                                headers={"Retry-After": str(wait)})
        try:
            username = pwd.getpwnam(name).pw_name
        except KeyError:
            username = None
        loop = asyncio.get_running_loop()
        started = loop.time()
        # Role first: the password of an account that may not use the app is never checked, so the login
        # page is not a password oracle (nor a pam_faillock lock-out lever) for every account on the host
        role = await run_in_threadpool(auth_service.role_of, username, False) if username else None
        if username is None:
            ok, reason = False, "unknown user"
        elif role is None:
            ok, reason = False, "not in an admin or viewer group (password not checked)"
        else:
            ok, reason = await run_in_threadpool(auth_service.check_password, username, body.password)
        if not ok:
            await asyncio.sleep(max(0.0, FAILURE_FLOOR - (loop.time() - started)))
            audit_log.info(f"login failed user={name} ip={ip}: {reason}")
            raise HTTPException(status_code=401, detail="Invalid user name or password, or the account is not in "
                                                        "a VM Manager group (ask an admin)")
        limiter.succeeded(ip, name)
    value = await run_in_threadpool(auth_service.create_session, db, username, ip,
                                    request.headers.get("user-agent", ""))
    response.set_cookie(SESSION_COOKIE, value, httponly=True, samesite="strict", secure=_secure(request),
                        path="/", max_age=int(settings.AUTH_SESSION_MAX_DAYS * 86400))
    audit_log.info(f"login user={username} role={role} ip={ip}{' (token)' if body is None else ''}")
    return AuthStatus(enabled=True, user=AuthUserOut(name=username, role=role, via="session"),
                      admin_groups=_split(settings.AUTH_ADMIN_GROUPS), viewer_groups=_split(settings.AUTH_VIEWER_GROUPS))


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    value = request.cookies.get(SESSION_COOKIE)
    if value:
        auth_service.delete_session(db, value)
    response.delete_cookie(SESSION_COOKIE, path="/")
    user = current_user(request)
    if user and settings.AUTH_ENABLED:
        audit_log.info(f"logout user={user.name} ip={client_ip(request.scope)}")


# ---- API tokens -------------------------------------------------------------------------------

def _require_enabled():
    if not settings.AUTH_ENABLED:
        raise HTTPException(status_code=400, detail="authentication is disabled (AUTH_ENABLED=false): "
                                                    "API tokens are not needed")


def _caller_token_expiry(db: Session, user: AuthUser) -> Optional[datetime]:
    """When the API token of this request expires (None: never, or a browser session)"""
    row = db.get(ApiToken, user.token_id) if user.via == "token" and user.token_id else None
    return row.expires_at if row else None


def _refuse_expiring(db: Session, user: AuthUser) -> None:
    if _caller_token_expiry(db, user) is not None:
        raise HTTPException(status_code=403, detail="This API token expires: it can't get the default token, "
                                                    "which never does (log in, or use a token without expiry)")


@router.get("/tokens", response_model=List[TokenOut])
def list_tokens(request: Request, all_users: bool = Query(False, alias="all"), db: Session = Depends(get_db)):
    """My tokens; admins can list everyone's with ?all=true"""
    user = require_user(request)
    query = db.query(ApiToken)
    if not (all_users and user.is_admin):
        query = query.filter(ApiToken.username == user.name)
    return query.order_by(ApiToken.username, ApiToken.id).all()


@router.post("/tokens", response_model=TokenCreated, status_code=201)
def create_token(data: TokenCreate, request: Request, db: Session = Depends(get_db)):
    """New token for the current user. The token is in this response only (stored hashed). Made with an API
    token that expires, it expires at the same time at the latest."""
    _require_enabled()
    user = require_user(request)
    days, limit = data.expires_days, _caller_token_expiry(db, user)
    if limit is not None:
        left = max((limit - datetime.utcnow()).total_seconds(), 1) / 86400
        days = min(days, left) if days else left
    row, value = auth_service.create_token(db, user.name, data.name.strip(), days)
    audit_log.info(f"token created id={row.id} name={row.name!r} user={user.name}")
    return TokenCreated(**TokenOut.model_validate(row).model_dump(), token=value)


@router.get("/tokens/cli", response_model=TokenCreated)
def get_cli_token(request: Request, db: Session = Depends(get_db)):
    """My default token (name "cli", made on first use): the UI puts it in its copy-paste commands
    (kubeconfig downloads...). Same value until rotated (POST) or revoked."""
    _require_enabled()
    user = require_user(request)
    _refuse_expiring(db, user)
    row, value, created = auth_service.cli_token(db, user.name)
    if created:
        audit_log.info(f"cli token created id={row.id} user={user.name}")
    return TokenCreated(**TokenOut.model_validate(row).model_dump(), token=value)


@router.post("/tokens/cli", response_model=TokenCreated, status_code=201)
def rotate_cli_token(request: Request, db: Session = Depends(get_db)):
    """Rotate my default token (name "cli", no expiry): the previous value stops working."""
    _require_enabled()
    user = require_user(request)
    _refuse_expiring(db, user)
    row, value = auth_service.rotate_cli_token(db, user.name)
    audit_log.info(f"cli token rotated id={row.id} user={user.name}")
    return TokenCreated(**TokenOut.model_validate(row).model_dump(), token=value)


@router.delete("/tokens/{token_id}", status_code=204)
def revoke_token(token_id: int, request: Request, db: Session = Depends(get_db)):
    """Revoke one of my tokens (admins: anyone's)"""
    user = require_user(request)
    row = db.get(ApiToken, token_id)
    if row is None or (row.username != user.name and not user.is_admin):
        raise HTTPException(status_code=404, detail="Token not found")
    db.delete(row)
    db.commit()
    audit_log.info(f"token revoked id={token_id} name={row.name!r} owner={row.username} by={user.name}")
