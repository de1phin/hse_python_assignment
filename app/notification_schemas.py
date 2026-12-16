from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.schemas import Input, Profile
from app.task_schemas import JsonIdentifier, TaskRef

Kind = Literal["created", "assigned", "unassigned", "status", "comment", "updated"]


class NotificationInfo(BaseModel):
    id: int
    kind: Kind
    actor: Profile
    task: TaskRef
    status_label: str | None
    comment_id: int | None
    created_at: datetime
    read: bool


class Inbox(BaseModel):
    unread: int
    items: list[NotificationInfo]
    has_more: bool


class ReadOne(Input):
    id: JsonIdentifier


class ReadThrough(Input):
    through_id: JsonIdentifier
