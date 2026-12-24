import json
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any

from fastapi import Query
from sqlalchemy import ColumnElement, and_, exists, false

from app.core.auth import Principal
from app.models.models import (
    METADATA_KEY_LENGTH,
    OPAQUE_ID_LENGTH,
    Answer,
    AnswerCollection,
    AnswerMetadata,
    ErasureMarker,
    EvalRun,
    EvalRunCollection,
    EventInbox,
    FeedbackHistory,
)

METADATA_FILTER_LENGTH = METADATA_KEY_LENGTH


class FilterRejected(Exception):
    def __init__(self, status_code: int, code: str, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class AnswerFilters:
    installation_id: str | None = None
    from_: datetime | None = None
    to: datetime | None = None
    bot_id: str | None = None
    collection: str | None = None
    metadata_key: str | None = None
    metadata_value: str | None = None


def as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def utc_iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return as_utc(value).isoformat().replace('+00:00', 'Z')


def answer_filter_params(
    installation_id: str | None = Query(None, min_length=1, max_length=OPAQUE_ID_LENGTH),
    from_: datetime | None = Query(None, alias='from'),
    to: datetime | None = Query(None),
    bot_id: str | None = Query(None, min_length=1, max_length=OPAQUE_ID_LENGTH),
    collection: str | None = Query(None, min_length=1, max_length=OPAQUE_ID_LENGTH),
    metadata_key: str | None = Query(None, min_length=1, max_length=METADATA_FILTER_LENGTH),
    metadata_value: str | None = Query(None, max_length=METADATA_FILTER_LENGTH),
) -> AnswerFilters:
    return AnswerFilters(
        installation_id=installation_id,
        from_=from_,
        to=to,
        bot_id=bot_id,
        collection=collection,
        metadata_key=metadata_key,
        metadata_value=metadata_value,
    )


def validate_filters(principal: Principal, filters: AnswerFilters) -> AnswerFilters:
    if filters.installation_id is not None and not principal.can_read_installation(filters.installation_id):
        raise FilterRejected(403, 'installation_forbidden', 'Credential does not cover this installation')
    texts = (
        filters.installation_id, filters.bot_id, filters.collection, filters.metadata_key, filters.metadata_value
    )
    if any('\x00' in text for text in texts if text is not None):
        raise FilterRejected(422, 'invalid_filter', 'Filters must not contain NUL characters')
    try:
        filters = replace(
            filters,
            from_=as_utc(filters.from_) if filters.from_ is not None else None,
            to=as_utc(filters.to) if filters.to is not None else None,
        )
    except OverflowError as exc:
        raise FilterRejected(422, 'invalid_range', '`from` and `to` must be representable in UTC') from exc
    if filters.from_ is not None and filters.to is not None and filters.from_ >= filters.to:
        raise FilterRejected(422, 'invalid_range', '`from` must be earlier than `to`')
    if filters.metadata_value is not None and filters.metadata_key is None:
        raise FilterRejected(422, 'metadata_key_required', 'metadata_value requires metadata_key')
    return filters


def effective_installation(principal: Principal, filters: AnswerFilters) -> str | None:
    return filters.installation_id or principal.installation_id


def erasure_requested(record: type[Answer] | type[FeedbackHistory] | type[EventInbox]) -> ColumnElement[bool]:
    return exists().where(
        ErasureMarker.tenant_id == record.tenant_id,
        ErasureMarker.installation_id == record.installation_id,
        ErasureMarker.answer_id == record.answer_id,
        ErasureMarker.scope == 'all',
    )


def visible_answer_clauses(principal: Principal) -> list[ColumnElement[bool]]:
    clauses: list[ColumnElement[bool]] = [Answer.tenant_id == principal.tenant_id, ~erasure_requested(Answer)]
    if principal.installation_id is not None:
        clauses.append(Answer.installation_id == principal.installation_id)
    allowed = sorted(principal.allowed_collections)
    if not allowed:
        clauses.append(false())
        return clauses
    clauses.append(exists().where(AnswerCollection.answer_ref == Answer.id))
    clauses.append(
        ~exists().where(AnswerCollection.answer_ref == Answer.id, AnswerCollection.collection.not_in(allowed))
    )
    return clauses


def production_answers() -> ColumnElement[bool]:
    return and_(Answer.purpose == 'production', Answer.is_benchmark.is_(False))


def visible_run_clauses(principal: Principal) -> list[ColumnElement[bool]]:
    clauses: list[ColumnElement[bool]] = [EvalRun.tenant_id == principal.tenant_id]
    if principal.installation_id is not None:
        clauses.append(EvalRun.installation_id == principal.installation_id)
    allowed = sorted(principal.allowed_collections)
    if not allowed:
        clauses.append(false())
        return clauses
    clauses.append(
        ~exists().where(EvalRunCollection.run_id == EvalRun.id, EvalRunCollection.collection.not_in(allowed))
    )
    return clauses


def answer_filter_clauses(filters: AnswerFilters) -> list[ColumnElement[bool]]:
    clauses: list[ColumnElement[bool]] = []
    if filters.installation_id is not None:
        clauses.append(Answer.installation_id == filters.installation_id)
    if filters.from_ is not None:
        clauses.append(Answer.occurred_at >= filters.from_)
    if filters.to is not None:
        clauses.append(Answer.occurred_at < filters.to)
    if filters.bot_id is not None:
        clauses.append(Answer.bot_id == filters.bot_id)
    if filters.collection is not None:
        clauses.append(
            exists().where(AnswerCollection.answer_ref == Answer.id, AnswerCollection.collection == filters.collection)
        )
    return clauses


def metadata_filter_clauses(filters: AnswerFilters) -> list[ColumnElement[bool]]:
    if filters.metadata_key is None:
        return []
    entry = exists().where(AnswerMetadata.answer_ref == Answer.id, AnswerMetadata.key == filters.metadata_key)
    if filters.metadata_value is not None:
        entry = entry.where(AnswerMetadata.value == filters.metadata_value)
    return [entry]


def metadata_text_values(value: Any) -> list[str]:
    if isinstance(value, list):
        return [item if isinstance(item, str) else json.dumps(item) for item in value]
    if isinstance(value, str):
        return [value]
    return [json.dumps(value)]


def answer_metadata_entries(sources: Iterable[dict[str, Any]]) -> list[tuple[str, str | None]]:
    values: dict[str, set[str]] = {}
    for metadata in sources:
        for key, value in metadata.items():
            if len(key) <= METADATA_KEY_LENGTH:
                values.setdefault(key, set()).update(metadata_text_values(value))
    return [(key, value) for key in sorted(values) for value in sorted(values[key]) or [None]]
