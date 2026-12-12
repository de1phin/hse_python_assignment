from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    Field,
    StringConstraints,
    model_validator,
)

from app.schemas import Input, Profile

Status = Literal[
    "backlog",
    "todo",
    "in_progress",
    "review",
    "testing",
    "deploying",
    "done",
    "cancelled",
]
STATUSES = {
    "backlog": "Бэклог",
    "todo": "К выполнению",
    "in_progress": "В работе",
    "review": "На проверке",
    "testing": "Тестируется",
    "deploying": "Выкладывается",
    "done": "Выполнено",
    "cancelled": "Отменено",
}

Identifier = Annotated[int, Field(gt=0, le=2**63 - 1)]


def check_text(value: str) -> str:
    # В SQLite length() считает только символы до первого нулевого байта.
    if "\x00" in value:
        raise ValueError("Недопустимый символ")
    return value


Text = Annotated[str, AfterValidator(check_text)]
Title = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    AfterValidator(check_text),
]
Description = Annotated[Text, Field(max_length=20_000)]
Tag = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_-]{2,10}$")]
Tags = Annotated[list[Tag], AfterValidator(lambda tags: sorted(set(tags)))]


class TaskCreate(Input):
    queue_id: Identifier
    title: Title
    description: Description = ""
    assignee_id: Identifier | None = None
    tags: Tags = Field(default_factory=list)


class TaskEdit(Input):
    title: Title | None = None
    description: Description | None = None
    assignee_id: Identifier | None = None
    tags: Tags | None = None
    status: Status | None = None

    @model_validator(mode="after")
    def check_patch(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("Нет изменений")
        for key in self.model_fields_set - {"assignee_id"}:
            if getattr(self, key) is None:
                raise ValueError("Пустое значение разрешено только для исполнителя")
        return self


class TaskFilters(Input):
    q: str = ""
    queue_id: list[Identifier] = Field(default_factory=list)
    author_id: list[Identifier] = Field(default_factory=list)
    assignee_id: list[Identifier | Literal["none"]] = Field(default_factory=list)
    tag: list[Tag] = Field(default_factory=list)
    status: list[Status] = Field(default_factory=list)
    sort: Literal["created_at", "updated_at"] = "created_at"
    direction: Literal["asc", "desc"] = "desc"
    since: AwareDatetime | None = None
    until: AwareDatetime | None = None
    page: int = Field(default=1, ge=1, le=100_000_000)
    page_size: int = Field(default=25, ge=1, le=100)

    @model_validator(mode="after")
    def check_interval(self) -> Self:
        if self.since and self.until and self.since >= self.until:
            raise ValueError("Проверьте границы периода")
        return self


LinkKind = Literal["parent", "subtask", "blocks", "waits_for", "related"]
LINK_KINDS = {
    "parent": "Родительская задача",
    "subtask": "Подзадача",
    "blocks": "Блокирует",
    "waits_for": "Ожидает",
    "related": "Связана",
}


class LinkInput(Input):
    kind: LinkKind


class TaskRef(BaseModel):
    id: int
    key: str
    title: str


class LinkInfo(TaskRef):
    kind: LinkKind


class TaskSummary(TaskRef):
    queue_id: int
    author: Profile
    assignee: Profile | None
    status: Status
    tags: list[str]
    created_at: datetime
    updated_at: datetime


class TaskInfo(TaskSummary):
    description: str
    links: list[LinkInfo]


class TaskPage(BaseModel):
    items: list[TaskSummary]
    total: int
    page: int
    page_size: int


class CommentBody(Input):
    body: Text = Field(min_length=1, max_length=2048, pattern=r"\S")


class CommentInfo(BaseModel):
    id: int
    new_status: Status | None = None
    body: str
    author: Profile
    created_at: datetime
