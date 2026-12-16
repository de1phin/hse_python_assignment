from typing import Annotated

from pydantic import (
    AfterValidator,
    BaseModel,
    Field,
    StringConstraints,
    field_validator,
)

from app.schemas import Input, Profile
from app.task_schemas import (
    STATUSES,
    JsonIdentifier,
    Status,
    Tag,
    TaskRef,
    TaskSummary,
    Text,
    check_text,
)


class ColumnConfig(Input):
    name: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
        AfterValidator(check_text),
    ]
    statuses: list[Status] = Field(min_length=1, max_length=len(STATUSES))


def default_columns() -> list[ColumnConfig]:
    return [
        ColumnConfig(name="Ожидает выполнения", statuses=["backlog", "todo"]),
        ColumnConfig(name="В работе", statuses=["in_progress", "review", "testing"]),
        ColumnConfig(name="Ждет выкладки", statuses=["deploying"]),
        ColumnConfig(name="Завершены", statuses=["done", "cancelled"]),
    ]


class BoardFilters(Input):
    queue_ids: list[JsonIdentifier] = Field(default_factory=list, max_length=3)
    tags: list[Tag] = Field(default_factory=list, max_length=5)
    archive_days: int = Field(default=7, ge=0, le=2**31 - 1, strict=True)
    columns: list[ColumnConfig] = Field(
        default_factory=default_columns, min_length=1, max_length=len(STATUSES)
    )

    @field_validator("columns")
    @classmethod
    def validate_columns(cls, columns: list[ColumnConfig]) -> list[ColumnConfig]:
        if len({column.name.casefold() for column in columns}) != len(columns):
            raise ValueError("Названия колонок должны различаться.")
        statuses = [status for column in columns for status in column.statuses]
        if sorted(statuses) != sorted(STATUSES):
            raise ValueError("У каждого статуса должна быть ровно одна колонка.")
        return columns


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
    columns: list[ColumnConfig]


class BoardTicket(TaskSummary):
    parent: TaskRef | None


class BoardColumn(ColumnConfig):
    items: list[BoardTicket] = Field(default_factory=list)


class BoardView(BoardInfo):
    columns: list[BoardColumn]
    refresh_after: int | None = Field(default=None, exclude=True)

    def by_assignee(self) -> list[tuple[Profile | None, list[BoardColumn]]]:
        rows = {}
        for index, column in enumerate(self.columns):
            for item in column.items:
                for person in item.assignees or [None]:
                    key = person.id if person else None
                    if key not in rows:
                        rows[key] = (
                            person,
                            [c.model_copy(update={"items": []}) for c in self.columns],
                        )
                    rows[key][1][index].items.append(item)

        def order(row):
            user, columns = row
            if not user:
                return (True, 0, "", "")
            count = sum(len(column.items) for column in columns)
            name = f"{user.name} {user.last_name}".strip() or user.login
            return (False, -count, name.casefold(), user.login)

        return sorted(rows.values(), key=order)
