from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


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
