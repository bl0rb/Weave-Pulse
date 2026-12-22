import hashlib
import secrets
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.models.models import ApiToken

SCOPES = ('events:write', 'analytics:read', 'answers:read', 'content:read', 'eval:run', 'quality:admin')
TOKEN_PREFIX = 'pulse_'
LAST_USED_TOUCH_SECONDS = 60


@dataclass(frozen=True)
class Principal:
    token_id: uuid.UUID
    tenant_id: str
    installation_id: str | None
    scopes: frozenset[str]
    allowed_collections: frozenset[str]

    def can_read_scope(self, collection_scope: Iterable[str]) -> bool:
        scope = set(collection_scope)
        return bool(scope) and bool(self.allowed_collections) and scope <= self.allowed_collections

    def can_read_installation(self, installation_id: str) -> bool:
        return self.installation_id is None or self.installation_id == installation_id


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode('utf-8')).hexdigest()


def issue_token(
    db: Session,
    *,
    label: str,
    tenant_id: str,
    installation_id: str | None,
    scopes: Iterable[str],
    allowed_collections: Iterable[str] = (),
    expires_days: int | None = None,
) -> tuple[ApiToken, str]:
    scope_list = sorted(set(scopes))
    unknown = [scope for scope in scope_list if scope not in SCOPES]
    if unknown:
        raise ValueError(f'unknown scopes: {", ".join(unknown)}')
    if not scope_list:
        raise ValueError('at least one scope is required')
    if not tenant_id.strip():
        raise ValueError('the tenant must not be empty')
    if installation_id is not None and not installation_id.strip():
        raise ValueError('the installation must not be empty')
    if 'events:write' in scope_list and installation_id is None:
        raise ValueError('events:write requires an installation')
    if expires_days is not None and expires_days < 1:
        raise ValueError('expires_days must be at least 1')
    raw_token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    expires_at = datetime.now(timezone.utc) + timedelta(days=expires_days) if expires_days is not None else None
    token = ApiToken(
        token_sha256=hash_token(raw_token),
        label=label,
        tenant_id=tenant_id,
        installation_id=installation_id,
        scopes=scope_list,
        allowed_collections=sorted(set(allowed_collections)),
        expires_at=expires_at,
    )
    db.add(token)
    db.flush()
    return token, raw_token


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail='Missing or invalid credential',
        headers={'WWW-Authenticate': 'Bearer'},
    )


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def resolve_principal(db: Session, raw_token: str) -> Principal | None:
    token = db.scalar(select(ApiToken).where(ApiToken.token_sha256 == hash_token(raw_token)))
    now = datetime.now(timezone.utc)
    if token is None or token.revoked_at is not None:
        return None
    if token.expires_at is not None and _as_utc(token.expires_at) <= now:
        return None
    if token.last_used_at is None or (now - _as_utc(token.last_used_at)).total_seconds() > LAST_USED_TOUCH_SECONDS:
        token.last_used_at = now
        db.commit()
    return Principal(
        token_id=token.id,
        tenant_id=token.tenant_id,
        installation_id=token.installation_id,
        scopes=frozenset(token.scopes or ()),
        allowed_collections=frozenset(token.allowed_collections or ()),
    )


def current_principal(request: Request, db: Session = Depends(get_db)) -> Principal:
    header = request.headers.get('authorization', '')
    scheme, _, raw_token = header.partition(' ')
    if scheme.lower() != 'bearer' or not raw_token.strip():
        raise _unauthorized()
    principal = resolve_principal(db, raw_token.strip())
    db.rollback()
    if principal is None:
        raise _unauthorized()
    return principal


def require_scope(scope: str) -> Callable[..., Principal]:
    if scope not in SCOPES:
        raise ValueError(f'unknown scope {scope}')

    def dependency(principal: Principal = Depends(current_principal)) -> Principal:
        if scope not in principal.scopes:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f'Scope {scope} required')
        return principal

    return dependency
