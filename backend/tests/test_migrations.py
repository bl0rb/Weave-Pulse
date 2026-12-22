from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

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
        command.downgrade(cfg, 'base')
        assert set(inspect(engine).get_table_names()) <= {'alembic_version'}
    finally:
        engine.dispose()
