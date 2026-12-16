from datetime import date, datetime
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    Field,
    StringConstraints,
    computed_field,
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

TaskType = Literal["task", "bug", "research", "incident"]
TASK_TYPES = {
    "task": "Задача",
    "bug": "Ошибка",
    "research": "Исследование",
    "incident": "Инцидент",
}

Identifier = Annotated[int, Field(gt=0, le=2**63 - 1)]
JsonIdentifier = Annotated[Identifier, Field(strict=True)]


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


AssigneeIds = Annotated[
    list[JsonIdentifier], AfterValidator(lambda ids: list(dict.fromkeys(ids)))
]


class TaskCreate(Input):
    queue_id: JsonIdentifier
    title: Title
    description: Description = ""
    type: TaskType = "task"
    assignee_ids: AssigneeIds = Field(default_factory=list)
    tags: Tags = Field(default_factory=list)


class TaskEdit(Input):
    title: Title | None = None
    description: Description | None = None
    type: TaskType | None = None
    assignee_ids: AssigneeIds | None = None
    tags: Tags | None = None
    status: Status | None = None

    @model_validator(mode="after")
    def check_patch(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("Нет изменений")
        for key in self.model_fields_set:
            if getattr(self, key) is None:
                raise ValueError("Пустое значение недопустимо")
        return self


class TaskFilters(Input):
    q: str = ""
    queue_id: list[Identifier] = Field(default_factory=list)
    author_id: list[Identifier] = Field(default_factory=list)
    assignee_id: list[Identifier | Literal["none"]] = Field(default_factory=list)
    tag: list[Tag] = Field(default_factory=list)
    status: list[Status] = Field(default_factory=list)
    type: list[TaskType] = Field(default_factory=list)
    sort: Literal["created_at", "updated_at", "type"] = "created_at"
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


class Recommendation(TaskRef):
    matched_words: list[str]


class Recommendations(BaseModel):
    has_history: bool
    items: list[Recommendation]


class LinkInfo(TaskRef):
    kind: LinkKind


class TaskSummary(TaskRef):
    queue_id: int
    author: Profile
    type: TaskType
    assignees: list[Profile]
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


class ProfileStats(BaseModel):
    created: dict[date, int]
    completed: dict[date, int]

    @computed_field
    @property
    def total(self) -> int:
        return sum(self.created.values())

    @computed_field
    @property
    def done(self) -> int:
        return sum(self.completed.values())

    @computed_field
    @property
    def done_percent(self) -> float:
        return round(100 * self.done / self.total, 1) if self.total else 0.0


class CommentBody(Input):
    body: Text = Field(min_length=1, max_length=2048, pattern=r"\S")


class CommentInfo(BaseModel):
    id: int
    new_status: Status | None = None
    body: str
    author: Profile
    created_at: datetime
