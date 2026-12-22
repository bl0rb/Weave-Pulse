import os


def pulse_version() -> str | None:
    value = os.environ.get('PULSE_VERSION', '').strip()
    return value or None
