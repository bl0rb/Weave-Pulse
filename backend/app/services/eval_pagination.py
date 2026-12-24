import base64
import binascii
import json


class InvalidCursor(ValueError):
    pass


def encode_cursor(values: list) -> str:
    raw = json.dumps(values, separators=(',', ':')).encode('utf-8')
    return base64.urlsafe_b64encode(raw).decode('ascii').rstrip('=')


def decode_cursor(cursor: str, size: int) -> list:
    try:
        raw = base64.urlsafe_b64decode(cursor + '=' * (-len(cursor) % 4))
        values = json.loads(raw)
    except (binascii.Error, ValueError, UnicodeDecodeError) as exc:
        raise InvalidCursor('invalid cursor') from exc
    if not isinstance(values, list) or len(values) != size:
        raise InvalidCursor('invalid cursor')
    return values
