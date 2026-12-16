import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    database_path: Path = Path("data/db/app.sqlite3")
    media_root: Path = Path("data/media")
    redis_url: str | None = None
    secure_cookie: bool = False

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            database_path=Path(os.getenv("DATABASE_PATH", str(cls.database_path))),
            media_root=Path(os.getenv("MEDIA_ROOT", str(cls.media_root))),
            redis_url=os.getenv("REDIS_URL"),
            secure_cookie=os.getenv("COOKIE_SECURE", "").lower() in ("1", "true"),
        )
