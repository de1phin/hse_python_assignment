from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from starlette.requests import HTTPConnection

from app.schemas import Credentials, PasswordChange, Profile, ProfileUpdate
from app.services.accounts import SESSION_SECONDS, WrongPassword
from app.services.avatars import MAX_BYTES
from app.services.ports import Account, Unauthorized
from app.services.security import session_digest

router = APIRouter(prefix="/api/v1")
COOKIE = "panel_session"


def profile(account: Account) -> Profile:
    return Profile(
        id=account.id,
        login=account.login,
        name=account.name,
        last_name=account.last_name,
        position=account.position,
        team=account.team,
        avatar_url="/api/v1/me/avatar" if account.avatar_key else None,
    )


def token(request: HTTPConnection) -> str:
    return request.cookies.get(COOKIE, "")


async def current_user(request: HTTPConnection) -> Account:
    if not token(request):
        raise Unauthorized
    digest = session_digest(token(request))
    return await request.app.state.accounts.authenticated(digest)


Current = Annotated[Account, Depends(current_user)]


async def find_user(request: Request, viewer: Account, login: str) -> Account | None:
    login = login.lower()
    if login == viewer.login:
        return viewer
    return await request.app.state.accounts.find(login)


def set_cookie(request: Request, response: Response, value: str) -> None:
    response.set_cookie(
        COOKIE,
        value,
        httponly=True,
        secure=request.app.state.secure_cookie,
        samesite="lax",
        max_age=SESSION_SECONDS,
        path="/",
    )


@router.post("/auth/register", status_code=201)
async def register(data: Credentials, request: Request) -> Profile:
    account = await request.app.state.auth.register(
        data.login, data.password.get_secret_value()
    )
    return profile(account)


@router.post("/auth/login")
async def login(data: Credentials, request: Request, response: Response) -> Profile:
    account, value = await request.app.state.auth.login(
        data.login, data.password.get_secret_value(), token(request)
    )
    set_cookie(request, response, value)
    return profile(account)


@router.post("/auth/refresh")
async def refresh(request: Request, response: Response, user: Current) -> Profile:
    value = await request.app.state.auth.issue_session(
        user, token(request), rotating=True
    )
    set_cookie(request, response, value)
    return profile(user)


@router.post("/auth/logout", status_code=204)
async def logout(request: Request, response: Response, user: Current) -> None:
    await request.app.state.accounts.logout(session_digest(token(request)))
    response.delete_cookie(COOKIE)


@router.get("/me")
async def me(user: Current) -> Profile:
    return profile(user)


@router.patch("/me")
async def edit(data: ProfileUpdate, request: Request, user: Current) -> Profile:
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(422, "Укажите хотя бы одно поле профиля.")
    return profile(await request.app.state.accounts.update(user.id, changes))


@router.put("/me/password", status_code=204)
async def password(
    data: PasswordChange, request: Request, response: Response, user: Current
) -> None:
    try:
        await request.app.state.auth.change_password(
            user,
            data.current_password.get_secret_value(),
            data.new_password.get_secret_value(),
        )
    except WrongPassword as exc:
        raise HTTPException(400, "Текущий пароль неверный.") from exc
    response.delete_cookie(COOKIE)


@router.get("/users/{login}/avatar")
async def user_avatar(login: str, request: Request, viewer: Current) -> Response:
    user = await find_user(request, viewer, login)
    if not user:
        raise HTTPException(404, "Пользователь не найден.")
    return await avatar(request, user)


@router.get("/me/avatar")
async def avatar(request: Request, user: Current) -> Response:
    if not user.avatar_key:
        raise HTTPException(404, "Фотография не установлена.")
    content = await request.app.state.avatars.read(user.avatar_key)
    return Response(content, media_type="image/png")


@router.put(
    "/me/avatar",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                mime: {"schema": {"type": "string", "format": "binary"}}
                for mime in ("image/jpeg", "image/png", "image/webp")
            },
        }
    },
)
async def upload_avatar(request: Request, user: Current) -> Profile:
    # Проверяем размер по мере загрузки, даже если нет Content-Length.
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_BYTES:
            raise HTTPException(413, "Фото должно быть не больше 5 МБ.")
        data.extend(chunk)
    return profile(await request.app.state.avatars.replace(user.id, bytes(data)))


@router.delete("/me/avatar", status_code=204)
async def delete_avatar(request: Request, user: Current) -> None:
    await request.app.state.avatars.remove(user.id)
