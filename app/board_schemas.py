from typing import Annotated

from pydantic import AfterValidator, BaseModel, Field, StringConstraints

from app.schemas import Input, Profile
from app.task_schemas import Identifier, Tag, TaskRef, TaskSummary, Text, check_text


class BoardFilters(Input):
    queue_ids: list[Identifier] = Field(default_factory=list, max_length=3)
    tags: list[Tag] = Field(default_factory=list, max_length=5)
    archive_days: int = Field(default=7, ge=0, le=2**31 - 1, strict=True)


class BoardCreate(BoardFilters):
    name: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
        AfterValidator(check_text),
    ]
    description: Text = Field(default="", max_length=255)


class BoardInfo(BaseModel):
    id: int
    name: str
    description: str
    author: Profile
    queue_ids: list[int]
    queue_names: list[str]
    tags: list[str]
    archive_days: int


class BoardTicket(TaskSummary):
    parent: TaskRef | None


class BoardColumn(BaseModel):
    name: str
    items: list[BoardTicket] = Field(default_factory=list)


class BoardView(BoardInfo):
    columns: list[BoardColumn]
    refresh_after: int | None = Field(default=None, exclude=True)
