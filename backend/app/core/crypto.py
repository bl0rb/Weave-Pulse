import base64
import json
from typing import Any

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.config import settings

ANSWER_CONTENT_HKDF_INFO = b'answer-content'


def _fernet(info: bytes) -> Fernet:
    key_material = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=info).derive(
        settings.secret_key.encode('utf-8')
    )
    return Fernet(base64.urlsafe_b64encode(key_material))


def encrypt_content(value: Any) -> str:
    plaintext = json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    return _fernet(ANSWER_CONTENT_HKDF_INFO).encrypt(plaintext).decode('ascii')


def decrypt_content(token: str) -> Any:
    return json.loads(_fernet(ANSWER_CONTENT_HKDF_INFO).decrypt(token.encode('ascii')))
