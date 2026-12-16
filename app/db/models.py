from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    Column,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    __table_args__ = {"sqlite_autoincrement": True}

    id: Mapped[int] = mapped_column(primary_key=True)
    login: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(String(80), server_default="")
    last_name: Mapped[str] = mapped_column(String(80), server_default="")
    position: Mapped[str] = mapped_column(String(80), server_default="")
    team: Mapped[str] = mapped_column(String(80), server_default="")
    avatar_key: Mapped[str | None] = mapped_column(Text, unique=True)


class Session(Base):
    __tablename__ = "sessions"

    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    expires: Mapped[int] = mapped_column(index=True)


class PendingDeletion(Base):
    __tablename__ = "pending_file_deletions"

    object_key: Mapped[str] = mapped_column(Text, primary_key=True)
    delete_after: Mapped[int]


class Queue(Base):
    __tablename__ = "queues"
    __table_args__ = (
        CheckConstraint("length(name) BETWEEN 3 AND 16 AND name NOT GLOB '*[^A-Z]*'"),
        CheckConstraint("length(description) <= 255"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(16), unique=True)
    description: Mapped[str] = mapped_column(String(255), server_default="")
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    last_number: Mapped[int] = mapped_column(server_default="0")


class Task(Base):
    __tablename__ = "tasks"
    __table_args__ = (
        UniqueConstraint("queue_id", "number"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    queue_id: Mapped[int] = mapped_column(ForeignKey("queues.id"))
    number: Mapped[int]
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    type: Mapped[str] = mapped_column(String(16), server_default="task")
    deleted_at: Mapped[datetime | None]
    status: Mapped[str] = mapped_column(String(16), index=True)
    status_changed_at: Mapped[datetime]
    created_at: Mapped[datetime] = mapped_column(index=True)
    updated_at: Mapped[datetime] = mapped_column(index=True)

    queue: Mapped[Queue] = relationship(lazy="raise")
    author: Mapped[User] = relationship(foreign_keys=[author_id], lazy="raise")
    assignments: Mapped[list["TaskAssignee"]] = relationship(
        cascade="all, delete-orphan", lazy="raise", order_by="TaskAssignee.position"
    )
    tags: Mapped[list["TaskTag"]] = relationship(
        cascade="all, delete-orphan", lazy="raise", order_by="TaskTag.tag"
    )


class TaskAssignee(Base):
    __tablename__ = "task_assignees"

    task_id: Mapped[int] = mapped_column(
        ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"), primary_key=True, index=True
    )
    position: Mapped[int]
    user: Mapped[User] = relationship(lazy="raise")


class TaskLink(Base):
    __tablename__ = "task_links"

    source_id: Mapped[int] = mapped_column(
        ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True
    )
    target_id: Mapped[int] = mapped_column(
        ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    kind: Mapped[str] = mapped_column(String(10))

    __table_args__ = (
        CheckConstraint("source_id <> target_id"),
        CheckConstraint("kind IN ('parent', 'blocks', 'related')"),
        Index("uq_task_parent", source_id, unique=True, sqlite_where=kind == "parent"),
        Index(
            "uq_task_pair",
            func.min(source_id, target_id),
            func.max(source_id, target_id),
            unique=True,
        ),
    )


class TaskTag(Base):
    __tablename__ = "task_tags"

    task_id: Mapped[int] = mapped_column(
        ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True
    )
    tag: Mapped[str] = mapped_column(String(10), primary_key=True, index=True)


class Comment(Base):
    __tablename__ = "comments"
    __table_args__ = {"sqlite_autoincrement": True}

    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(
        ForeignKey("tasks.id", ondelete="CASCADE"), index=True
    )
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    body: Mapped[str] = mapped_column(Text)
    new_status: Mapped[str | None] = mapped_column(String(16))
    created_at: Mapped[datetime]
    author: Mapped[User] = relationship(lazy="raise")


board_queues = Table(
    "board_queues",
    Base.metadata,
    Column("board_id", ForeignKey("boards.id", ondelete="CASCADE"), primary_key=True),
    Column("queue_id", ForeignKey("queues.id"), primary_key=True),
)


class Board(Base):
    __tablename__ = "boards"
    __table_args__ = {"sqlite_autoincrement": True}

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(String(255), server_default="")
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    archive_days: Mapped[int] = mapped_column(server_default="7")

    author: Mapped[User] = relationship(lazy="raise")
    queues: Mapped[list[Queue]] = relationship(
        secondary=board_queues, lazy="raise", order_by="Queue.name"
    )
    tags: Mapped[list["BoardTag"]] = relationship(
        cascade="all, delete-orphan", lazy="raise", order_by="BoardTag.tag"
    )
    columns: Mapped[list["BoardLane"]] = relationship(
        cascade="all, delete-orphan", lazy="raise", order_by="BoardLane.position"
    )


class BoardLane(Base):
    __tablename__ = "board_columns"
    __table_args__ = (UniqueConstraint("board_id", "name"),)

    board_id: Mapped[int] = mapped_column(
        ForeignKey("boards.id", ondelete="CASCADE"), primary_key=True
    )
    position: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    statuses: Mapped[list["BoardStatus"]] = relationship(
        cascade="all, delete-orphan", lazy="raise"
    )


class BoardStatus(Base):
    __tablename__ = "board_statuses"
    __table_args__ = (
        ForeignKeyConstraint(
            ["board_id", "position"],
            ["board_columns.board_id", "board_columns.position"],
            ondelete="CASCADE",
        ),
    )

    board_id: Mapped[int] = mapped_column(primary_key=True)
    status: Mapped[str] = mapped_column(String(16), primary_key=True)
    position: Mapped[int]


class BoardTag(Base):
    __tablename__ = "board_tags"

    board_id: Mapped[int] = mapped_column(
        ForeignKey("boards.id", ondelete="CASCADE"), primary_key=True
    )
    tag: Mapped[str] = mapped_column(String(10), primary_key=True)


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        CheckConstraint("recipient_id <> actor_id"),
        Index("ix_notifications_recipient", "recipient_id", "id"),
        Index("ix_notifications_task", "task_id"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    recipient_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(16))
    status: Mapped[str | None] = mapped_column(String(16))
    comment_id: Mapped[int | None] = mapped_column(
        ForeignKey("comments.id", ondelete="CASCADE")
    )
    created_at: Mapped[datetime]
    read_at: Mapped[datetime | None]
