import os
import re
import signal
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from app.core.config import Settings

REPO_DIR = Path(__file__).resolve().parents[2]
OPERATOR_LIMITS = (
    'min_group_size', 'max_group_values', 'request_body_timeout_seconds', 'content_retention_days',
    'pending_feedback_ttl_hours',
)


@pytest.mark.parametrize('name', OPERATOR_LIMITS)
def test_operator_limits_are_configurable_with_the_built_in_default(name):
    variable = f'PULSE_{name.upper()}'
    default = Settings.model_fields[name].default
    example = dict(
        line.split('=', 1) for line in (REPO_DIR / 'backend/.env.example').read_text().splitlines() if '=' in line
    )
    assert float(example[variable]) == default
    services = yaml.safe_load((REPO_DIR / 'deploy/docker-compose.yml').read_text())['services']
    for service in ('pulse-api', 'pulse-worker'):
        value = re.fullmatch(rf'\$\{{{variable}:-(.+)\}}', services[service]['environment'][variable])
        assert value and float(value[1]) == default


def test_compose_builds_every_image_with_the_version_of_its_tag():
    services = yaml.safe_load((REPO_DIR / 'deploy/docker-compose.yml').read_text())['services']
    built = {name: service for name, service in services.items() if 'build' in service}
    assert set(built) == {'pulse-api', 'pulse-frontend'}
    for service in built.values():
        assert service['build']['args'] == {'PULSE_VERSION': '${PULSE_VERSION:-dev}'}
        assert service['image'].endswith(':${PULSE_VERSION:-dev}')


def test_entrypoint_stops_on_sigterm_while_waiting_for_postgres():
    env = os.environ | {
        'PATH': f'{Path(sys.executable).parent}:{os.environ["PATH"]}',
        'PULSE_DATABASE_URL': 'postgresql+psycopg://pulse:pulse@127.0.0.1:1/pulse',
    }
    process = subprocess.Popen(
        ['sh', 'entrypoint.sh', 'true'], cwd=REPO_DIR / 'backend', env=env, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, text=True,
    )
    try:
        assert process.stdout.readline().startswith('Waiting for postgres')
        process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=20) == 143
    finally:
        process.kill()
        process.stdout.close()
