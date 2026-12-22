import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.exc import DataError
from sqlalchemy.orm import Session

from app.core.crypto import encrypt_content
from app.models.models import ErasureMarker, EventInbox, ProcessingJob
from app.services.event_validation import ERASURE_EVENT, EventRejected, ValidatedEvent

ACCEPTED = 'accepted'
DUPLICATE = 'duplicate'
SUPPRESSED = 'suppressed'


@dataclass(frozen=True)
class IngestResult:
    event_id: uuid.UUID
    status: str


def _insert(db: Session, model):
    if db.get_bind().dialect.name == 'postgresql':
        return postgresql.insert(model)
    return sqlite.insert(model)


def erasure_scopes(db: Session, tenant_id: str, installation_id: str, answer_id: uuid.UUID) -> set[str]:
    return set(
        db.scalars(
            select(ErasureMarker.scope).where(
                ErasureMarker.tenant_id == tenant_id,
                ErasureMarker.installation_id == installation_id,
                ErasureMarker.answer_id == answer_id,
            )
        )
    )


def ingest_event(db: Session, event: ValidatedEvent, *, transport: str) -> IngestResult:
    scopes = erasure_scopes(db, event.tenant_id, event.installation_id, event.answer_id)
    if event.event_name != ERASURE_EVENT and 'all' in scopes:
        db.rollback()
        return IngestResult(event.event_id, SUPPRESSED)

    content = event.content
    now = datetime.now(timezone.utc)
    statement = (
        _insert(db, EventInbox)
        .values(
            tenant_id=event.tenant_id,
            installation_id=event.installation_id,
            event_id=event.event_id,
            answer_id=event.answer_id,
            event_name=event.event_name,
            schema_version=event.schema_version,
            occurred_at=event.occurred_at,
            received_at=now,
            transport=transport,
            content_hash=event.content_hash,
            status='pending',
            payload=event.without_content(),
            content_encrypted=encrypt_content(content) if content is not None and 'content' not in scopes else None,
        )
        .on_conflict_do_nothing(index_elements=['tenant_id', 'installation_id', 'event_id'])
        .returning(EventInbox.id)
    )
    try:
        inbox_id = db.execute(statement).scalar_one_or_none()
    except DataError:
        db.rollback()
        raise EventRejected(422, 'schema_invalid', '$: contains a value that cannot be stored') from None
    if inbox_id is None:
        stored_hash = db.scalar(
            select(EventInbox.content_hash).where(
                EventInbox.tenant_id == event.tenant_id,
                EventInbox.installation_id == event.installation_id,
                EventInbox.event_id == event.event_id,
            )
        )
        db.rollback()
        if stored_hash == event.content_hash:
            return IngestResult(event.event_id, DUPLICATE)
        raise EventRejected(409, 'conflict', 'event_id was already received with different content')

    db.add(ProcessingJob(inbox_id=inbox_id, available_at=now, created_at=now))
    if event.event_name == ERASURE_EVENT:
        db.execute(
            _insert(db, ErasureMarker)
            .values(
                tenant_id=event.tenant_id,
                installation_id=event.installation_id,
                answer_id=event.answer_id,
                scope=event.envelope['data']['scope'],
                event_id=event.event_id,
                requested_at=event.occurred_at,
                created_at=now,
            )
            .on_conflict_do_nothing(index_elements=['tenant_id', 'installation_id', 'answer_id', 'scope'])
        )
    db.commit()
    return IngestResult(event.event_id, ACCEPTED)
