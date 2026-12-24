import json
import random
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.api.golden_sets import GoldenSetCreate, create_golden_set
from app.core.auth import Principal
from app.services.event_validation import (
    EventRejected,
    check_credential_match,
    parse_event_json,
    validate_envelope,
)
from app.services.ingest import ingest_event
from app.worker import process_next_job

SEED_TRANSPORT = 'seed'
DEMO_GOLDEN_SET_NAME = 'demo-service'
DEMO_GOLDEN_SET_VERSION = 1


@dataclass(frozen=True)
class DemoDocument:
    lineage_id: str
    title: str
    document_type: str
    tags: tuple[str, ...]
    passage: str


@dataclass(frozen=True)
class DemoQuestion:
    query_id: str
    text: str
    collection: str
    lineage_ids: tuple[str, ...]
    answer: str
    gap: bool = False


@dataclass(frozen=True)
class DemoBot:
    bot_id: str
    collections: tuple[str, ...]
    versions: tuple[str, ...]
    profile: str
    share: float


DOCUMENTS: dict[str, tuple[DemoDocument, ...]] = {
    'service': (
        DemoDocument('svc-lieferadresse', 'Lieferadresse ändern', 'faq', ('konto', 'lieferung'),
                     'Die Lieferadresse lässt sich bis zum Versand im Kundenkonto unter „Bestellungen“ ändern.'),
        DemoDocument('svc-ruecksendung', 'Rücksendung anmelden', 'howto', ('retoure',),
                     'Rücksendungen werden im Kundenkonto angemeldet; das Etikett kommt per E-Mail.'),
        DemoDocument('svc-lieferzeiten', 'Lieferzeiten', 'faq', ('lieferung',),
                     'Standardlieferungen dauern zwei bis vier Werktage, Express einen Werktag.'),
        DemoDocument('svc-garantie', 'Garantiebedingungen', 'policy', ('garantie', 'premium'),
                     'Die Garantie beträgt zwei Jahre ab Kaufdatum, für Premium-Geräte drei Jahre.'),
        DemoDocument('svc-store-finder', 'Filialen und Öffnungszeiten', 'faq', ('filiale',),
                     'Filialen sind montags bis samstags von 9 bis 19 Uhr geöffnet.'),
    ),
    'billing': (
        DemoDocument('bil-zahlarten', 'Zahlungsarten', 'faq', ('zahlung',),
                     'Akzeptiert werden Rechnung, Lastschrift, Kreditkarte und PayPal.'),
        DemoDocument('bil-rechnungskopie', 'Rechnungskopie anfordern', 'howto', ('rechnung',),
                     'Rechnungskopien stehen im Kundenkonto unter „Dokumente“ als PDF bereit.'),
        DemoDocument('bil-mahnung', 'Mahnverfahren', 'policy', ('rechnung', 'mahnung'),
                     'Nach 14 Tagen folgt eine Zahlungserinnerung, nach weiteren 14 Tagen die erste Mahnung.'),
    ),
    'hr': (
        DemoDocument('hr-urlaub', 'Urlaubsantrag', 'howto', ('urlaub',),
                     'Urlaub wird im Mitarbeiterportal beantragt und von der Teamleitung freigegeben.'),
        DemoDocument('hr-homeoffice', 'Homeoffice-Regelung', 'policy', ('homeoffice',),
                     'Bis zu drei Tage pro Woche sind nach Absprache im Homeoffice möglich.'),
        DemoDocument('hr-reisekosten', 'Reisekostenabrechnung', 'howto', ('reise', 'abrechnung'),
                     'Reisekosten werden innerhalb von 30 Tagen mit Belegen im Portal abgerechnet.'),
    ),
    'it': (
        DemoDocument('it-vpn', 'VPN einrichten', 'howto', ('vpn', 'remote'),
                     'Der VPN-Client wird über das Softwareportal installiert; Anmeldung mit dem Firmenkonto.'),
        DemoDocument('it-passwort', 'Passwort zurücksetzen', 'howto', ('konto',),
                     'Passwörter lassen sich per Self-Service-Seite und hinterlegter Mobilnummer zurücksetzen.'),
        DemoDocument('it-drucker', 'Drucker verbinden', 'faq', ('drucker',),
                     'Netzwerkdrucker werden automatisch zugewiesen; bei Problemen hilft der IT-Service.'),
    ),
}

QUESTIONS: tuple[DemoQuestion, ...] = (
    DemoQuestion('svc-001', 'Wie ändere ich meine Lieferadresse?', 'service', ('svc-lieferadresse',),
                 'Im Kundenkonto unter „Bestellungen“, solange die Bestellung noch nicht versendet ist.'),
    DemoQuestion('svc-002', 'Wie melde ich eine Rücksendung an?', 'service', ('svc-ruecksendung',),
                 'Im Kundenkonto; das Rücksendeetikett kommt anschließend per E-Mail.'),
    DemoQuestion('svc-003', 'Wie lange dauert die Lieferung?', 'service', ('svc-lieferzeiten',),
                 'Zwei bis vier Werktage, mit Express einen Werktag.'),
    DemoQuestion('svc-004', 'Wie lange gilt die Garantie für Premium-Geräte?', 'service', ('svc-garantie',),
                 'Drei Jahre ab Kaufdatum.'),
    DemoQuestion('svc-005', 'Wann haben die Filialen geöffnet?', 'service', ('svc-store-finder',),
                 'Montags bis samstags von 9 bis 19 Uhr.'),
    DemoQuestion('svc-006', 'Kann ich meine Bestellung in eine Packstation liefern lassen?', 'service', (),
                 '', gap=True),
    DemoQuestion('svc-007', 'Gibt es einen Studentenrabatt?', 'service', (), '', gap=True),
    DemoQuestion('bil-001', 'Welche Zahlungsarten gibt es?', 'billing', ('bil-zahlarten',),
                 'Rechnung, Lastschrift, Kreditkarte und PayPal.'),
    DemoQuestion('bil-002', 'Wo finde ich eine Kopie meiner Rechnung?', 'billing', ('bil-rechnungskopie',),
                 'Im Kundenkonto unter „Dokumente“.'),
    DemoQuestion('bil-003', 'Wann kommt die erste Mahnung?', 'billing', ('bil-mahnung',),
                 'Etwa 28 Tage nach Fälligkeit, nach einer vorherigen Zahlungserinnerung.'),
    DemoQuestion('bil-004', 'Kann ich in Raten zahlen?', 'billing', (), '', gap=True),
    DemoQuestion('hr-001', 'Wie beantrage ich Urlaub?', 'hr', ('hr-urlaub',),
                 'Im Mitarbeiterportal; die Teamleitung gibt den Antrag frei.'),
    DemoQuestion('hr-002', 'Wie viele Homeoffice-Tage sind erlaubt?', 'hr', ('hr-homeoffice',),
                 'Bis zu drei Tage pro Woche nach Absprache.'),
    DemoQuestion('hr-003', 'Bis wann muss ich Reisekosten abrechnen?', 'hr', ('hr-reisekosten',),
                 'Innerhalb von 30 Tagen mit allen Belegen.'),
    DemoQuestion('hr-004', 'Gibt es ein Jobrad-Angebot?', 'hr', (), '', gap=True),
    DemoQuestion('it-001', 'Wie richte ich das VPN ein?', 'it', ('it-vpn',),
                 'VPN-Client im Softwareportal installieren und mit dem Firmenkonto anmelden.'),
    DemoQuestion('it-002', 'Wie setze ich mein Passwort zurück?', 'it', ('it-passwort',),
                 'Über die Self-Service-Seite mit der hinterlegten Mobilnummer.'),
    DemoQuestion('it-003', 'Wie verbinde ich einen Drucker?', 'it', ('it-drucker',),
                 'Netzwerkdrucker werden automatisch zugewiesen.'),
    DemoQuestion('it-004', 'Wie bekomme ich einen zweiten Monitor?', 'it', (), '', gap=True),
)

BOTS: tuple[DemoBot, ...] = (
    DemoBot(
        'service-assistant', ('service', 'billing'), ('cfg-4f1c2a9b7d3e5f60', 'cfg-8a2d6e1f0b4c9d73'), 'full', 0.55
    ),
    DemoBot('hr-assistant', ('hr',), ('cfg-1b7e3c5a9d2f4e86',), 'quality', 0.25),
    DemoBot('it-helpdesk', ('it',), ('cfg-6d0a8f2c4e1b3a95',), 'quality', 0.20),
)

CHANNELS = (('chat_stream', 0.6), ('chat', 0.2), ('openai', 0.15), ('openai_stream', 0.05))
RATABLE_CHANNELS = ('chat', 'chat_stream')
FAILURE_CODES = ('llm_unavailable', 'timeout', 'runtime_unavailable', 'llm_failed', 'internal')


@dataclass
class SeedReport:
    answers: int = 0
    events: int = 0
    statuses: Counter = field(default_factory=Counter)
    processed: int = 0
    golden_set: str | None = None
    rejected: list[str] = field(default_factory=list)


def _pick(rng: random.Random, weighted: tuple[tuple[str, float], ...]) -> str:
    return rng.choices([value for value, _ in weighted], weights=[weight for _, weight in weighted])[0]


def _uuid(rng: random.Random) -> str:
    return str(uuid.UUID(int=rng.getrandbits(128), version=4))


def _timestamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _document(lineage_id: str) -> tuple[str, DemoDocument]:
    for collection, documents in DOCUMENTS.items():
        for document in documents:
            if document.lineage_id == lineage_id:
                return collection, document
    raise KeyError(lineage_id)


def _sources(rng: random.Random, bot: DemoBot, question: DemoQuestion, outcome: str) -> list[dict[str, Any]]:
    pool = [doc for collection in bot.collections for doc in DOCUMENTS[collection]]
    expected = [_document(lineage_id)[1] for lineage_id in question.lineage_ids]
    others = [doc for doc in pool if doc not in expected]
    rng.shuffle(others)
    if outcome == 'no_context':
        ranked = others[: rng.randint(0, 2)]
    elif outcome == 'answered' and expected and rng.random() < 0.85:
        ranked = expected + others[: rng.randint(1, 3)]
    else:
        ranked = others[: rng.randint(1, 3)] + expected
    sources = []
    with_citations = outcome == 'answered' and rng.random() < 0.88
    score = rng.uniform(0.82, 0.95) if outcome == 'answered' else rng.uniform(0.35, 0.6)
    for rank, document in enumerate(ranked, start=1):
        collection, _ = _document(document.lineage_id)
        used = outcome in ('answered', 'clarify') and rank <= 2
        sources.append({
            'lineage_id': document.lineage_id,
            'source_job_id': f'job-{document.lineage_id}',
            'document_version': str(rng.randint(1, 4)),
            'citation_id': f'c-{rank}' if used else None,
            'collection': collection,
            'rank': rank,
            'score_type': 'rerank',
            'score': round(score, 3),
            'used': used,
            'cited': used and with_citations,
            'metadata': {'document_type': document.document_type, 'tags': list(document.tags)},
        })
        score *= rng.uniform(0.7, 0.92)
    return sources


def _outcome(rng: random.Random, question: DemoQuestion) -> str:
    if question.gap:
        return _pick(rng, (('no_context', 0.6), ('clarify', 0.2), ('answered', 0.15), ('refused', 0.05)))
    return _pick(rng, (('answered', 0.85), ('clarify', 0.08), ('no_context', 0.04), ('other', 0.03)))


def _envelope(
    *,
    tenant_id: str,
    installation_id: str,
    answer_id: str,
    event_id: str,
    event_name: str,
    occurred_at: datetime,
    profile: str,
    collection_scope: list[str],
    data: dict[str, Any],
) -> dict[str, Any]:
    return {
        'schema_version': '1.0',
        'event_id': event_id,
        'event_name': event_name,
        'occurred_at': _timestamp(occurred_at),
        'installation_id': installation_id,
        'tenant_id': tenant_id,
        'answer_id': answer_id,
        'purpose': 'production',
        'profile': profile,
        'collection_scope': collection_scope,
        'data': data,
    }


def _feedback_events(
    rng: random.Random, base: dict[str, Any], outcome: str, answered_at: datetime, now: datetime
) -> list[dict[str, Any]]:
    if outcome == 'answered':
        rating = _pick(rng, (('helpful', 0.74), ('wrong', 0.14), ('outdated', 0.12)))
    elif outcome == 'no_context':
        rating = _pick(rng, (('wrong', 0.8), ('helpful', 0.2)))
    else:
        rating = _pick(rng, (('helpful', 0.45), ('wrong', 0.55)))
    reasons = {
        'helpful': None,
        'wrong': _pick(rng, (('incorrect', 0.4), ('incomplete', 0.3), ('missing_source', 0.3))),
        'outdated': 'outdated_source',
    }
    occurred_at = min(answered_at + timedelta(minutes=rng.randint(1, 90)), now)
    data: dict[str, Any] = {'revision': 1, 'rating': rating, 'reason_code': reasons[rating]}
    if base['profile'] == 'full' and rating != 'helpful' and rng.random() < 0.6:
        data['content'] = {'feedback_text': rng.choice((
            'Die Antwort passt nicht zu meiner Frage.',
            'Die Information ist nicht mehr aktuell.',
            'Es fehlt der Link zum Formular.',
        ))}
    events = [{**base, 'event_id': _uuid(rng), 'event_name': 'weave.feedback.upserted',
               'occurred_at': _timestamp(occurred_at), 'data': data}]
    if rating != 'helpful' and rng.random() < 0.15:
        revised_at = min(occurred_at + timedelta(minutes=rng.randint(5, 120)), now)
        events.append({**base, 'event_id': _uuid(rng), 'event_name': 'weave.feedback.upserted',
                       'occurred_at': _timestamp(revised_at),
                       'data': {'revision': 2, 'rating': 'helpful', 'reason_code': None}})
    return events


def demo_events(
    *, tenant_id: str, installation_id: str, days: int, answers_per_day: int, now: datetime, random_seed: int
) -> tuple[list[dict[str, Any]], int]:
    anchor = now.replace(minute=0, second=0, microsecond=0)
    rng = random.Random(f'{random_seed}:{tenant_id}:{installation_id}:{anchor.isoformat()}')
    events: list[dict[str, Any]] = []
    answers = 0
    start = anchor - timedelta(days=days)
    for day in range(days + 1):
        day_start = start + timedelta(days=day)
        volume = max(1, round(answers_per_day * rng.uniform(0.6, 1.3) * (0.45 if day_start.weekday() >= 5 else 1)))
        for _ in range(volume):
            occurred_at = day_start + timedelta(seconds=rng.randint(7 * 3600, 19 * 3600))
            if occurred_at >= anchor:
                continue
            answers += 1
            bot = rng.choices(BOTS, weights=[bot.share for bot in BOTS])[0]
            question = rng.choice([q for q in QUESTIONS if q.collection in bot.collections])
            channel = _pick(rng, CHANNELS)
            base = {
                'schema_version': '1.0',
                'installation_id': installation_id,
                'tenant_id': tenant_id,
                'answer_id': _uuid(rng),
                'purpose': 'production',
                'profile': bot.profile,
                'collection_scope': list(bot.collections),
            }
            duration = int(rng.lognormvariate(7.4, 0.45))
            status = _pick(rng, (('completed', 0.93), ('failed', 0.045), ('cancelled', 0.025)))
            if status == 'failed':
                events.append({**base, 'event_id': _uuid(rng), 'event_name': 'weave.answer.failed',
                               'occurred_at': _timestamp(occurred_at),
                               'data': {'channel': channel, 'bot_id': bot.bot_id, 'duration_ms': duration,
                                        'error_code': rng.choice(FAILURE_CODES),
                                        'stage': _pick(rng, (('generation', 0.6), ('retrieval', 0.3),
                                                             ('unknown', 0.1)))}})
                continue
            if status == 'cancelled':
                events.append({**base, 'event_id': _uuid(rng), 'event_name': 'weave.answer.cancelled',
                               'occurred_at': _timestamp(occurred_at),
                               'data': {'channel': channel, 'bot_id': bot.bot_id, 'duration_ms': duration // 3,
                                        'stage': 'stream'}})
                continue
            outcome = _outcome(rng, question)
            sources = _sources(rng, bot, question, outcome)
            version_index = 0 if len(bot.versions) == 1 or day < days * 0.6 else 1
            usage_known = rng.random() > 0.08
            data: dict[str, Any] = {
                'channel': channel,
                'bot_id': bot.bot_id,
                'bot_version': bot.versions[version_index],
                'model': 'local/model-a' if day < days * 0.3 else 'local/model-b',
                'index_version': 'idx-41' if day < days * 0.5 else 'idx-42',
                'outcome': outcome,
                'guard_reason': 'policy' if outcome == 'refused' else None,
                'duration_ms': duration,
                'ttft_ms': int(duration * rng.uniform(0.15, 0.35)) if channel.endswith('stream') else None,
                'input_tokens': rng.randint(900, 4200) if usage_known else None,
                'output_tokens': rng.randint(80, 650) if usage_known else None,
                'retrieval': {'result_count': len(sources), 'scorer': 'reranker-a'},
                'sources': sources,
            }
            if bot.profile == 'full':
                data['content'] = {
                    'question': question.text,
                    'answer': question.answer or 'Dazu habe ich in den freigegebenen Quellen nichts gefunden.',
                    'passages': [
                        {'citation_id': source['citation_id'], 'source_job_id': source['source_job_id'],
                         'text': _document(source['lineage_id'])[1].passage}
                        for source in sources if source['citation_id']
                    ],
                }
            events.append({**base, 'event_id': _uuid(rng), 'event_name': 'weave.answer.completed',
                           'occurred_at': _timestamp(occurred_at), 'data': data})
            if channel in RATABLE_CHANNELS and rng.random() < (0.6 if outcome != 'answered' else 0.3):
                events.extend(_feedback_events(rng, base, outcome, occurred_at, anchor))
    events.sort(key=lambda event: event['occurred_at'])
    return events, answers


def demo_golden_set() -> GoldenSetCreate:
    return GoldenSetCreate.model_validate({
        'name': DEMO_GOLDEN_SET_NAME,
        'version': DEMO_GOLDEN_SET_VERSION,
        'cases': [
            {
                'query_id': question.query_id,
                'question': question.text,
                'expected_outcome': 'no_context' if question.gap else 'answered',
                'expected_lineage_ids': list(question.lineage_ids),
                'labels': {'collection': question.collection},
            }
            for question in QUESTIONS
            if question.collection in ('service', 'billing')
        ],
    })


def seed_demo(
    session_factory: Callable[[], Session],
    *,
    tenant_id: str,
    installation_id: str,
    days: int,
    answers_per_day: int,
    random_seed: int,
    process: bool,
    golden_set: bool,
    now: datetime | None = None,
) -> SeedReport:
    current = now or datetime.now(timezone.utc)
    events, answers = demo_events(
        tenant_id=tenant_id,
        installation_id=installation_id,
        days=days,
        answers_per_day=answers_per_day,
        now=current,
        random_seed=random_seed,
    )
    report = SeedReport(answers=answers, events=len(events))
    with session_factory() as db:
        for envelope in events:
            try:
                event = validate_envelope(parse_event_json(json.dumps(envelope)), now=current)
                check_credential_match(event, tenant_id=tenant_id, installation_id=installation_id)
                result = ingest_event(db, event, transport=SEED_TRANSPORT)
            except EventRejected as rejection:
                db.rollback()
                report.rejected.append(f'{envelope["event_id"]}: {rejection.code}')
                continue
            report.statuses[result.status] += 1
        if golden_set:
            principal = Principal(
                token_id=None,
                tenant_id=tenant_id,
                installation_id=None,
                scopes=frozenset({'quality:admin'}),
                allowed_collections=frozenset(),
            )
            response = create_golden_set(body=demo_golden_set(), principal=principal, db=db)
            report.golden_set = f'{DEMO_GOLDEN_SET_NAME} v{DEMO_GOLDEN_SET_VERSION} (HTTP {response.status_code})'
        if process:
            while process_next_job(db):
                report.processed += 1
    return report
