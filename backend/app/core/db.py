from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.core.config import settings

POSTGRES_CONNECT_ARGS = {
    'connect_timeout': 10,
    'keepalives_idle': 30,
    'keepalives_interval': 10,
    'keepalives_count': 3,
    'tcp_user_timeout': 60_000,
    'target_session_attrs': 'read-write',
}


class Base(DeclarativeBase):
    pass


def engine_kwargs(database_url: str) -> dict:
    kwargs: dict = {'future': True, 'pool_pre_ping': True, 'hide_parameters': True}
    if database_url.startswith('sqlite'):
        return kwargs
    url_options = make_url(database_url).query
    kwargs.update(
        connect_args={name: value for name, value in POSTGRES_CONNECT_ARGS.items() if name not in url_options},
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_recycle=settings.db_pool_recycle_seconds,
        pool_timeout=settings.db_pool_timeout_seconds,
    )
    return kwargs


engine = create_engine(settings.database_url, **engine_kwargs(settings.database_url))
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
