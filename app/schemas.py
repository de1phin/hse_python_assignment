from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints

Password = Annotated[SecretStr, Field(min_length=8, max_length=128)]
ProfileText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Credentials(Input):
    login: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            to_lower=True,
            pattern=r"^[a-zA-Z0-9_.-]{3,64}$",
        ),
    ]
    password: Password


class PasswordChange(Input):
    current_password: Password
    new_password: Password


class ProfileUpdate(Input):
    name: ProfileText = ""
    last_name: ProfileText = ""
    position: ProfileText = ""
    team: ProfileText = ""


class Profile(BaseModel):
    id: int
    login: str
    name: str
    last_name: str
    position: str
    team: str
    avatar_url: str | None
