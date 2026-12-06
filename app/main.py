import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.exc import OperationalError

from app.api.accounts import Current, current_user, find_user, profile, router
from app.config import Settings
from app.db.accounts import SqlAccounts
from app.db.database import connect, migrate
from app.services.accounts import AccountService
from app.services.avatars import AvatarService, InvalidImage
from app.services.ports import FileStorage, LoginTaken, StorageError, Unauthorized
from app.storage.local import LocalStorage

WEB = Path(__file__).parent / "web"
templates = Jinja2Templates(directory=WEB.parent / "templates")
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
        accounts = SqlAccounts(engine)
        app.state.secure_cookie = settings.secure_cookie
        app.state.accounts = accounts
        app.state.auth = AccountService(accounts)
        app.state.avatars = AvatarService(accounts, files)
        worker = asyncio.create_task(cleanup_loop(app.state.avatars))
        try:
            yield
        finally:
            worker.cancel()
            with suppress(asyncio.CancelledError):
                await worker
            await engine.dispose()

    app = FastAPI(title="Поток", lifespan=lifespan)
    app.include_router(router)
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

    @app.get("/users/{login}", include_in_schema=False)
    async def user_page(login: str, request: Request, viewer: Current):
        user = await find_user(request, viewer, login)
        return templates.TemplateResponse(
            request=request,
            name="index.html",
            context={
                "viewer": viewer.login,
                "user": profile(user) if user else None,
                "owner": user is not None and user.id == viewer.id,
            },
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
        page = request.url.path == "/" or request.url.path.startswith("/users/")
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
        if request.url.path.startswith("/users/"):
            return RedirectResponse("/", status_code=303)
        detail = "Войдите в аккаунт."
        if request.url.path.endswith("/auth/login"):
            detail = "Неверный логин или пароль."
        return JSONResponse({"detail": detail}, status_code=401)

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
