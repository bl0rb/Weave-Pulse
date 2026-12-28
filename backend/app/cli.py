import argparse
import sys
import uuid
from datetime import datetime, timezone

from sqlalchemy import delete, select

from app.core.auth import SCOPES, issue_token
from app.core.db import SessionLocal
from app.models.models import ApiToken, EvalReport
from app.services.demo_seed import seed_demo
from app.worker import reopen_failed_jobs


def run_create_token(
    *,
    label: str,
    tenant_id: str,
    installation_id: str | None,
    scopes: list[str],
    allowed_collections: list[str],
    expires_days: int | None,
) -> int:
    with SessionLocal() as db:
        try:
            token, raw_token = issue_token(
                db,
                label=label,
                tenant_id=tenant_id,
                installation_id=installation_id,
                scopes=scopes,
                allowed_collections=allowed_collections,
                expires_days=expires_days,
            )
        except ValueError as exc:
            print(f'error: {exc}', file=sys.stderr)
            return 1
        db.commit()
        print(f'created token {token.id} ({label})')
        print(f'token (shown once, store it now): {raw_token}')
    return 0


def run_revoke_token(*, token_id: str) -> int:
    try:
        parsed = uuid.UUID(token_id)
    except ValueError:
        print(f'error: {token_id!r} is not a token id', file=sys.stderr)
        return 1
    with SessionLocal() as db:
        token = db.get(ApiToken, parsed)
        if token is None:
            print(f'error: token {token_id} not found', file=sys.stderr)
            return 1
        if token.revoked_at is None:
            token.revoked_at = datetime.now(timezone.utc)
        reports = db.execute(delete(EvalReport).where(EvalReport.created_by_token_id == parsed)).rowcount
        db.commit()
        print(f'revoked token {token_id}')
        if reports:
            print(f'removed {reports} report links created with it')
    return 0


def run_list_tokens(*, tenant_id: str | None) -> int:
    with SessionLocal() as db:
        query = select(ApiToken).order_by(ApiToken.created_at)
        if tenant_id:
            query = query.where(ApiToken.tenant_id == tenant_id)
        for token in db.scalars(query):
            state = 'revoked' if token.revoked_at else 'active'
            expires = token.expires_at.isoformat() if token.expires_at else '-'
            print(
                f'{token.id}\t{token.label}\t{token.tenant_id}\t{token.installation_id or "*"}\t'
                f'{",".join(token.scopes)}\t{",".join(token.allowed_collections) or "-"}\t{expires}\t{state}'
            )
    return 0


def run_retry_failed_events() -> int:
    with SessionLocal() as db:
        reopened = reopen_failed_jobs(db)
        db.commit()
    print(f'reopened {reopened} failed events')
    return 0


def run_seed_demo(
    *,
    tenant_id: str,
    installation_id: str,
    days: int,
    answers_per_day: int,
    random_seed: int,
    process: bool,
    golden_set: bool,
) -> int:
    if days < 1 or answers_per_day < 1:
        print('error: --days and --answers-per-day must be at least 1', file=sys.stderr)
        return 1
    report = seed_demo(
        SessionLocal,
        tenant_id=tenant_id,
        installation_id=installation_id,
        days=days,
        answers_per_day=answers_per_day,
        random_seed=random_seed,
        process=process,
        golden_set=golden_set,
    )
    statuses = ', '.join(f'{status} {count}' for status, count in sorted(report.statuses.items())) or '-'
    print(f'seeded {report.answers} answers in {report.events} events for {tenant_id}/{installation_id}: {statuses}')
    if report.golden_set:
        print(f'golden set {report.golden_set}')
    if process:
        print(f'processed {report.processed} jobs')
    for rejection in report.rejected:
        print(f'rejected {rejection}', file=sys.stderr)
    return 1 if report.rejected else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog='python -m app.cli')
    commands = parser.add_subparsers(dest='command', required=True)

    create = commands.add_parser('create-token')
    create.add_argument('--label', required=True)
    create.add_argument('--tenant', required=True)
    create.add_argument('--installation')
    create.add_argument('--scope', action='append', required=True, choices=SCOPES, dest='scopes')
    create.add_argument('--collection', action='append', default=[], dest='collections')
    create.add_argument('--expires-days', type=int)

    revoke = commands.add_parser('revoke-token')
    revoke.add_argument('--id', required=True)

    listing = commands.add_parser('list-tokens')
    listing.add_argument('--tenant')

    commands.add_parser('retry-failed-events')

    seed = commands.add_parser('seed-demo')
    seed.add_argument('--tenant', default='demo')
    seed.add_argument('--installation', default='weave-demo-01')
    seed.add_argument('--days', type=int, default=60)
    seed.add_argument('--answers-per-day', type=int, default=24)
    seed.add_argument('--random-seed', type=int, default=7)
    seed.add_argument('--skip-processing', action='store_true')
    seed.add_argument('--skip-golden-set', action='store_true')
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == 'create-token':
        return run_create_token(
            label=args.label,
            tenant_id=args.tenant,
            installation_id=args.installation,
            scopes=args.scopes,
            allowed_collections=args.collections,
            expires_days=args.expires_days,
        )
    if args.command == 'revoke-token':
        return run_revoke_token(token_id=args.id)
    if args.command == 'retry-failed-events':
        return run_retry_failed_events()
    if args.command == 'seed-demo':
        return run_seed_demo(
            tenant_id=args.tenant,
            installation_id=args.installation,
            days=args.days,
            answers_per_day=args.answers_per_day,
            random_seed=args.random_seed,
            process=not args.skip_processing,
            golden_set=not args.skip_golden_set,
        )
    return run_list_tokens(tenant_id=args.tenant)


if __name__ == '__main__':
    raise SystemExit(main())
