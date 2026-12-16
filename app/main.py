import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.exc import OperationalError

from app.activity import activity_calendar
from app.api.accounts import Current, current_user, find_user, profile, router
from app.api.boards import router as board_router
from app.api.directory import router as directory_router
from app.api.directory import user_zone
from app.api.events import router as event_router
from app.api.health import router as health_router
from app.api.notifications import router as notification_router
from app.api.tasks import Filters
from app.api.tasks import router as task_router
from app.board_schemas import default_columns
from app.config import Settings
from app.db.accounts import SqlAccounts
from app.db.boards import BoardNotFound, BoardStore
from app.db.database import connect, migrate
from app.db.directory import Directory
from app.db.notifications import NotificationStore
from app.db.task_links import InvalidLink
from app.db.tasks import InvalidReference, TaskNotFound, TaskStore
from app.events import Events
from app.markdown import render_markdown
from app.services.accounts import AccountService
from app.services.archive import ArchiveTimers
from app.services.avatars import AvatarService, InvalidImage
from app.services.ports import FileStorage, LoginTaken, StorageError, Unauthorized
from app.storage.local import LocalStorage
from app.task_schemas import LINK_KINDS, STATUSES, TASK_TYPES, Identifier

WEB = Path(__file__).parent / "web"
templates = Jinja2Templates(directory=WEB.parent / "templates")
templates.env.globals["task_types"] = TASK_TYPES
templates.env.globals["assets"] = {
    path.name: f"/static/{path.name}?v={path.stat().st_mtime_ns}"
    for path in WEB.iterdir()
    if path.is_file()
}
templates.env.filters["markdown"] = render_markdown
logger = logging.getLogger(__name__)


async def cleanup_loop(avatars: AvatarService) -> None:
    while True:
        try:
            await avatars.cleanup()
        except Exception:
            logger.exception("File cleanup failed, retrying in 30 seconds")
        await asyncio.sleep(30)


def create_app(
    settings: Settings | None = None, storage: FileStorage | None = None
) -> FastAPI:
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await asyncio.to_thread(migrate, settings.database_path)
        files = storage or LocalStorage(settings.media_root)
        engine = connect(settings.database_path)
        app.state.engine = engine
        accounts = SqlAccounts(engine)
        app.state.secure_cookie = settings.secure_cookie
        app.state.accounts = accounts
        app.state.directory = Directory(engine)
        app.state.tasks = TaskStore(engine)
        app.state.boards = BoardStore(engine)
        app.state.notifications = NotificationStore(engine)
        app.state.auth = AccountService(accounts)
        app.state.avatars = AvatarService(accounts, files)
        app.state.events = Events(settings.redis_url)
        timers = ArchiveTimers(app.state.boards, app.state.events)
        try:
            async with app.state.events.run(), asyncio.TaskGroup() as group:
                cleanup = group.create_task(cleanup_loop(app.state.avatars))
                archive = group.create_task(timers.run())
                try:
                    yield
                finally:
                    archive.cancel()
                    cleanup.cancel()
        finally:
            await engine.dispose()

    app = FastAPI(title="Поток", lifespan=lifespan)
    app.include_router(router)
    app.include_router(directory_router)
    app.include_router(task_router)
    app.include_router(board_router)
    app.include_router(event_router)
    app.include_router(health_router)
    app.include_router(notification_router)
    app.mount("/static", StaticFiles(directory=WEB), name="static")

    @app.get("/", include_in_schema=False)
    async def home(request: Request):
        try:
            viewer = await current_user(request)
        except Unauthorized:
            return templates.TemplateResponse(
                request=request, name="index.html", context={}
            )
        return RedirectResponse(f"/users/{viewer.login}", status_code=303)

    @app.get("/users", include_in_schema=False)
    async def users_page(request: Request, viewer: Current):
        return templates.TemplateResponse(
            request=request,
            name="users.html",
            context={
                "viewer": viewer.login,
                "users": await app.state.directory.users(),
            },
        )

    @app.get("/queues", include_in_schema=False)
    async def queues_page(request: Request, viewer: Current):
        return templates.TemplateResponse(
            request=request,
            name="queues.html",
            context={
                "viewer": viewer.login,
                "queues": await app.state.directory.queues(),
            },
        )

    @app.get("/boards", include_in_schema=False)
    async def boards_page(request: Request, viewer: Current):
        return templates.TemplateResponse(
            request=request,
            name="boards.html",
            context={
                "viewer": viewer.login,
                "boards": await app.state.boards.list_boards(),
                "queues": await app.state.directory.queues(),
            },
        )

    @app.get("/boards/{board_id}", include_in_schema=False)
    async def board_page(
        board_id: Identifier,
        request: Request,
        viewer: Current,
        view: Literal["all", "assignee"] = "all",
    ):
        try:
            board = await app.state.boards.get(board_id)
        except BoardNotFound:
            board = None
        context = {"viewer": viewer.login, "board": board, "statuses": STATUSES}
        if board:
            context["grouped"] = view == "assignee"
            context["rows"] = board.by_assignee() if view == "assignee" else []
            context["layout"] = board.model_dump(
                include={"columns": {"__all__": {"name", "statuses"}}}
            )["columns"]
        if board and request.headers.get("X-Board-Content"):
            return templates.TemplateResponse(
                request=request, name="board_content.html", context=context
            )
        if board:
            context["queues"] = await app.state.directory.queues()
            context["default_columns"] = [c.model_dump() for c in default_columns()]
        return templates.TemplateResponse(
            request=request,
            name="board.html",
            context=context,
            status_code=200 if board else 404,
        )

    @app.get("/tasks", include_in_schema=False)
    async def tasks_page(request: Request, viewer: Current, filters: Filters):
        context = {
            "viewer": viewer.login,
            "filters": filters,
            "statuses": STATUSES,
            "result": await app.state.tasks.list_tasks(filters),
        }
        if request.headers.get("X-Task-List"):
            return templates.TemplateResponse(
                request=request, name="task_list.html", context=context
            )
        context.update(
            users=await app.state.directory.users(),
            queues=await app.state.directory.queues(),
        )
        return templates.TemplateResponse(
            request=request, name="tasks.html", context=context
        )

    @app.get("/tasks/{ref}", include_in_schema=False)
    async def task_page(ref: str, request: Request, viewer: Current):
        context = {"viewer": viewer.login, "statuses": STATUSES}
        try:
            task = await app.state.tasks.get(ref)
        except TaskNotFound:
            return templates.TemplateResponse(
                request=request, name="task.html", context=context, status_code=404
            )
        context.update(
            task=task,
            link_kinds=LINK_KINDS,
            users=await app.state.directory.users(),
            comments=await app.state.tasks.comments(task.id),
        )
        return templates.TemplateResponse(
            request=request, name="task.html", context=context
        )

    @app.get("/users/{login}", include_in_schema=False)
    async def user_page(
        login: str, request: Request, viewer: Current, year: int | None = None
    ):
        user = await find_user(request, viewer, login)
        context = {
            "viewer": viewer.login,
            "user": profile(user) if user else None,
            "owner": user is not None and user.id == viewer.id,
        }
        template = "index.html"
        if user:
            zone = user_zone(request.headers.get("X-Timezone", "UTC"))
            stats = await app.state.tasks.profile_stats(user.id, zone)
            context.update(activity_calendar(stats, datetime.now(zone).date(), year))
            context["timezone"] = zone.key
            if request.headers.get("X-Profile-Activity"):
                template = "profile_stats.html"
        return templates.TemplateResponse(
            request=request,
            name=template,
            context=context,
            status_code=200 if user else 404,
        )

    @app.middleware("http")
    async def protect(request: Request, call_next):
        # Блокируем попытки изменить данные с другого сайта.
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            origin = request.headers.get("origin")
            site = request.headers.get("sec-fetch-site")
            if site in {"cross-site", "same-site"} or (
                origin is not None and origin != str(request.base_url).rstrip("/")
            ):
                return JSONResponse({"detail": "Запрос отклонён."}, status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        page = request.url.path in {
            "/",
            "/users",
            "/queues",
            "/tasks",
            "/boards",
        } or request.url.path.startswith(("/users/", "/tasks/", "/boards/"))
        if page or request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "private, no-store"
        if page:
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; object-src 'none'; base-uri 'none'; "
                "frame-ancestors 'none'; form-action 'self'"
            )
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_input(_request, exc):
        # В стандартный ответ FastAPI может попасть введённый пароль.
        return JSONResponse(
            {
                "detail": "Проверьте заполнение полей.",
                "fields": [str(error["loc"][-1]) for error in exc.errors()],
            },
            status_code=422,
        )

    @app.exception_handler(Unauthorized)
    async def unauthorized(request, _exc):
        if not request.url.path.startswith("/api/"):
            return RedirectResponse("/", status_code=303)
        detail = "Войдите в аккаунт."
        if request.url.path.endswith("/auth/login"):
            detail = "Неверный логин или пароль."
        return JSONResponse({"detail": detail}, status_code=401)

    @app.exception_handler(BoardNotFound)
    async def board_not_found(_request, _exc):
        return JSONResponse({"detail": "Доска не найдена."}, status_code=404)

    @app.exception_handler(TaskNotFound)
    async def task_not_found(_request, _exc):
        return JSONResponse({"detail": "Задача не найдена."}, status_code=404)

    @app.exception_handler(InvalidLink)
    @app.exception_handler(InvalidReference)
    async def unknown_reference(_request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=422)

    @app.exception_handler(LoginTaken)
    async def duplicate(_request, _exc):
        return JSONResponse(
            {"detail": "Этот логин уже занят. Попробуйте другой."}, status_code=409
        )

    @app.exception_handler(InvalidImage)
    async def invalid_image(_request, _exc):
        return JSONResponse(
            {"detail": "Выберите фото JPEG, PNG или WebP до 20 Мп без анимации."},
            status_code=415,
        )

    @app.exception_handler(OperationalError)
    @app.exception_handler(StorageError)
    async def unavailable(_request, _exc):
        return JSONResponse(
            {"detail": "Сервис временно недоступен. Попробуйте ещё раз."},
            status_code=503,
        )

    return app


app = create_app()
