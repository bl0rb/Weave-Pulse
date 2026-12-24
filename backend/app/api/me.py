from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth import Principal, current_principal
from app.core.config import settings
from app.core.db import get_db
from app.models.models import Answer, ApiToken
from app.services.access import utc_iso, visible_answer_clauses
from app.services.eval_runner import target_available

router = APIRouter()


def visible_installations(db: Session, principal: Principal) -> list[str]:
    if principal.installation_id is not None:
        return [principal.installation_id]
    installations = set(db.scalars(select(Answer.installation_id).where(*visible_answer_clauses(principal)).distinct()))
    installations.update(eval_target_installations(principal))
    return sorted(installations)


def eval_target_installations(principal: Principal) -> list[str]:
    if 'eval:run' not in principal.scopes:
        return []
    return sorted(installation for installation in settings.weave_targets if target_available(principal, installation))


@router.get('/v1/me')
def get_me(principal: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    token = db.get(ApiToken, principal.token_id)
    return {
        'tenant_id': principal.tenant_id,
        'installation_id': principal.installation_id,
        'scopes': sorted(principal.scopes),
        'allowed_collections': sorted(principal.allowed_collections),
        'installations': visible_installations(db, principal),
        'eval_targets': eval_target_installations(principal),
        'label': token.label if token is not None else None,
        'expires_at': utc_iso(token.expires_at) if token is not None else None,
        'min_group_size': settings.min_group_size,
    }
