import uuid
from datetime import datetime, timezone
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, insert, inspect, select

from app.core.config import settings
from app.core.db import Base

BACKEND_DIR = Path(__file__).resolve().parent.parent


def test_migration_round_trip_on_sqlite(tmp_path, monkeypatch):
    db_url = f'sqlite:///{tmp_path / "migration.db"}'
    monkeypatch.setattr(settings, 'database_url', db_url)
    cfg = Config()
    cfg.set_main_option('script_location', str(BACKEND_DIR / 'alembic'))

    command.upgrade(cfg, 'head')
    engine = create_engine(db_url)
    try:
        tables = set(inspect(engine).get_table_names())
        assert set(Base.metadata.tables) <= tables
        for name, table in Base.metadata.tables.items():
            assert {column['name'] for column in inspect(engine).get_columns(name)} == set(table.columns.keys())
            assert {index.name for index in table.indexes} <= {
                index['name'] for index in inspect(engine).get_indexes(name)
            }
        assert ['case_id'] in [index['column_names'] for index in inspect(engine).get_indexes('eval_results')]
        command.downgrade(cfg, 'base')
        assert set(inspect(engine).get_table_names()) <= {'alembic_version'}
    finally:
        engine.dispose()


def _placeholder(column):
    if column.name == 'collection_scope' or column.name == 'conflict_event_ids':
        return []
    kind = column.type.python_type
    return {
        bool: lambda: False,
        int: lambda: 0,
        str: lambda: 'x',
        uuid.UUID: uuid.uuid4,
        datetime: lambda: datetime(2026, 12, 1, tzinfo=timezone.utc),
    }[kind]()


def test_answer_metadata_is_backfilled_from_stored_sources(tmp_path, monkeypatch):
    db_url = f'sqlite:///{tmp_path / "backfill.db"}'
    monkeypatch.setattr(settings, 'database_url', db_url)
    cfg = Config()
    cfg.set_main_option('script_location', str(BACKEND_DIR / 'alembic'))
    command.upgrade(cfg, '0002_feedback_history_purpose')
    engine = create_engine(db_url)
    answers, sources = Base.metadata.tables['answers'], Base.metadata.tables['answer_sources']
    stored = [
        *([{'tier': 'bulk'}] for _ in range(60)),
        [{'tier': ['b', 'a']}, {'tier': 'a', 'region': 2}],
        [{'tier': []}, {'x' * 501: 'ignored'}],
        [{}],
    ]
    try:
        with engine.begin() as connection:
            refs = []
            for metadata in stored:
                values = {column.name: _placeholder(column) for column in answers.columns if not column.nullable}
                refs.append(values['id'])
                connection.execute(insert(answers).values(**values))
                for position, entry in enumerate(metadata):
                    connection.execute(
                        insert(sources).values(
                            answer_ref=values['id'],
                            tenant_id='x',
                            installation_id='x',
                            position=position,
                            metadata=entry,
                        )
                    )
        command.upgrade(cfg, 'head')
        entries = Base.metadata.tables['answer_metadata'].c
        with engine.connect() as connection:
            rows = {tuple(row) for row in connection.execute(select(entries.answer_ref, entries.key, entries.value))}
        bulk, typed, empty = refs[:60], refs[60], refs[61]
        assert rows == {
            *((ref, 'tier', 'bulk') for ref in bulk),
            (typed, 'tier', 'a'),
            (typed, 'tier', 'b'),
            (typed, 'region', '2'),
            (empty, 'tier', None),
        }
    finally:
        engine.dispose()


def test_answers_without_a_collection_are_attributed_to_none(tmp_path, monkeypatch):
    db_url = f'sqlite:///{tmp_path / "unattributed.db"}'
    monkeypatch.setattr(settings, 'database_url', db_url)
    cfg = Config()
    cfg.set_main_option('script_location', str(BACKEND_DIR / 'alembic'))
    command.upgrade(cfg, '0003_answer_metadata')
    engine = create_engine(db_url)
    answers, collections = Base.metadata.tables['answers'], Base.metadata.tables['answer_collections']
    try:
        assert_unattributed_answers_are_backfilled(engine, answers, collections, lambda: command.upgrade(cfg, 'head'))
    finally:
        engine.dispose()


def test_unattributed_answers_migration_renders_as_sql(monkeypatch, capsys):
    monkeypatch.setattr(settings, 'database_url', 'postgresql+psycopg://x:x@localhost/x')
    cfg = Config()
    cfg.set_main_option('script_location', str(BACKEND_DIR / 'alembic'))
    command.upgrade(cfg, '0003_answer_metadata:0004_unattributed_answers', sql=True)
    assert "SET collection_scope = '[\"__none__\"]'" in capsys.readouterr().out


def assert_unattributed_answers_are_backfilled(engine, answers, collections, upgrade):
    scopes = {uuid.uuid4(): scope for scope in ([], [], ['service'], ['service', '__none__'])}
    with engine.begin() as connection:
        for ref, scope in scopes.items():
            values = {column.name: _placeholder(column) for column in answers.columns if not column.nullable}
            connection.execute(insert(answers).values(**{**values, 'id': ref, 'collection_scope': scope}))
            for name in scope:
                connection.execute(insert(collections).values(answer_ref=ref, collection=name))
    upgrade()
    expected = {ref: scope or ['__none__'] for ref, scope in scopes.items()}
    with engine.connect() as connection:
        assert dict(connection.execute(select(answers.c.id, answers.c.collection_scope)).all()) == expected
        rows = {tuple(row) for row in connection.execute(select(collections.c.answer_ref, collections.c.collection))}
    assert rows == {(ref, name) for ref, scope in expected.items() for name in scope}
