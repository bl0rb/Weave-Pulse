import uuid
from typing import Literal

from pydantic import BaseModel


class EventAccepted(BaseModel):
    event_id: uuid.UUID
    status: Literal['accepted', 'duplicate', 'suppressed']


class EventError(BaseModel):
    detail: str
    code: str
