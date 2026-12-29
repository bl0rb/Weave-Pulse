import pytest

from app.core.db import engine_kwargs

URL = 'postgresql+psycopg://pulse:pulse@db:5432/pulse'


def test_postgres_connections_have_time_limits():
    connect_args = engine_kwargs(URL)['connect_args']
    assert set(connect_args) == {
        'connect_timeout', 'keepalives_idle', 'keepalives_interval', 'keepalives_count', 'tcp_user_timeout',
        'target_session_attrs',
    }
    assert all(value > 0 for name, value in connect_args.items() if name != 'target_session_attrs')


@pytest.mark.parametrize('name', ['connect_timeout', 'tcp_user_timeout', 'target_session_attrs'])
def test_time_limits_in_the_url_take_precedence(name):
    connect_args = engine_kwargs(f'{URL}?{name}=77')['connect_args']
    assert name not in connect_args
    assert len(connect_args) == 5


def test_sqlite_gets_no_connect_args():
    assert 'connect_args' not in engine_kwargs('sqlite:///pulse.db')
