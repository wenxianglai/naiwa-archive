from typing import Annotated

from pydantic import Field, SecretStr, StringConstraints, computed_field, model_validator

from app.schemas.archive import Contract

UserId = Annotated[int, Field(strict=True, ge=1, le=2**63-1)]
AvatarId = Annotated[int, Field(strict=True, ge=1, le=2**31-1)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=20,
                                        pattern=r"^[一-鿿a-zA-Z0-9_]+$")]
Password = Annotated[SecretStr, Field(min_length=6, max_length=15, description="新密码为 6–15 个字符")]
# Login and current-password checks must still accept pre-existing long passwords.
Credential = Annotated[SecretStr, Field(min_length=1, max_length=128)]


class Register(Contract):
    username: Name
    password: Password
    avatar_id: AvatarId | None = None


class Login(Contract):
    user_id: UserId
    password: Credential


class PasswordProof(Contract):
    current_password: Credential


class ChangePassword(PasswordProof):
    new_password: Password


class ResetPassword(Contract):
    user_id: UserId
    recovery_code: Credential
    new_password: Password


class EditProfile(Contract):
    username: Name | None = None
    avatar_id: AvatarId | None = None

    @model_validator(mode="after")
    def validate_patch(self):
        if not self.model_fields_set or ("username" in self.model_fields_set and self.username is None):
            raise ValueError("请填写用户名或头像")
        return self


class Profile(Contract):
    id: int
    username: str
    avatar_id: int | None

    @property
    def display_name(self) -> str:
        return f"{self.username}#{self.id}"

    display_name = computed_field(description="展示用用户名，格式为 username#用户ID")(display_name)


class Me(Contract):
    data: Profile


class WithRecovery(Me):
    recovery_code: str


class AvatarChoice(Contract):
    id: int
    name: str


class Avatars(Contract):
    data: list[AvatarChoice]


class Success(Contract):
    ok: bool = True
