from pathlib import Path

from pydantic import StrictBool, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_SECRET_KEY = 'dev-only-insecure-secret-key-do-not-use-in-production'
MIN_SECRET_KEY_LENGTH = 32
MIN_SECRET_KEY_DISTINCT_CHARS = 8
REPO_EVENT_SCHEMA_PATH = Path(__file__).resolve().parents[3] / 'contracts' / 'events' / 'quality-event.v1.schema.json'


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix='PULSE_', env_file='.env', env_file_encoding='utf-8', extra='ignore', hide_input_in_errors=True
    )

    app_name: str = 'Weave Pulse'
    database_url: str = 'sqlite:///./pulse.db'
    db_pool_size: int = 5
    db_max_overflow: int = 10
    db_pool_recycle_seconds: int = 1800
    db_pool_timeout_seconds: int = 30

    secret_key: str = DEFAULT_SECRET_KEY
    allow_insecure_dev_secret_key: bool = False
    api_docs_enabled: bool = False

    max_request_body_bytes: int = 8 * 1024 * 1024
    event_max_bytes: int = 256 * 1024
    event_schema_path: str = str(REPO_EVENT_SCHEMA_PATH)
    event_max_future_skew_seconds: int = 300
    request_body_timeout_seconds: float = 30.0

    content_retention_days: int = 30
    pending_feedback_ttl_hours: int = 168
    min_group_size: int = 5
    max_group_values: int = 40
    weave_targets: dict[str, dict[str, str | StrictBool]] = {}

    worker_poll_interval_seconds: float = 2.0
    worker_batch_size: int = 100
    job_max_attempts: int = 10
    job_retry_base_seconds: int = 5
    job_retry_max_seconds: int = 3600

    @field_validator('weave_targets')
    @classmethod
    def require_target_tenant(cls, targets: dict[str, dict[str, str | bool]]) -> dict[str, dict[str, str | bool]]:
        for installation_id, target in targets.items():
            tenant_id = target.get('tenant_id')
            if not isinstance(tenant_id, str) or not tenant_id.strip():
                raise ValueError(f'Weave target {installation_id!r} requires a tenant_id')
        return targets


def insecure_secret_key_reason(config: Settings) -> str | None:
    if config.allow_insecure_dev_secret_key:
        return None
    key = config.secret_key.strip()
    if key == DEFAULT_SECRET_KEY:
        return 'PULSE_SECRET_KEY is the public built-in default'
    if len(key) < MIN_SECRET_KEY_LENGTH:
        return f'PULSE_SECRET_KEY is shorter than {MIN_SECRET_KEY_LENGTH} characters'
    if len(set(key)) < MIN_SECRET_KEY_DISTINCT_CHARS:
        return f'PULSE_SECRET_KEY has fewer than {MIN_SECRET_KEY_DISTINCT_CHARS} distinct characters'
    return None


def require_secure_secret_key(config: Settings) -> None:
    problem = insecure_secret_key_reason(config)
    if problem:
        raise RuntimeError(
            f'{problem} -- refusing to start. Set PULSE_SECRET_KEY to a random value of at least 32 '
            'characters (e.g. `openssl rand -hex 32`), or PULSE_ALLOW_INSECURE_DEV_SECRET_KEY=true for a local '
            'dev server only.'
        )


settings = Settings()
