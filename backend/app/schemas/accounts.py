from typing import Annotated

from pydantic import AfterValidator, Field, SecretStr, StringConstraints, computed_field, model_validator

from app.schemas.archive import Contract


def valid_secret(value: SecretStr) -> SecretStr:
    # 拒绝 JSON 转义后留下的孤立代理码位，避免将损坏的凭据传入哈希函数。
    try:
        value.get_secret_value().encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("凭据包含不完整的字符") from None
    return value


UserId = Annotated[int, Field(strict=True, ge=1, le=2**63-1)]
AvatarId = Annotated[int, Field(strict=True, ge=1, le=2**31-1)]
# 按 Node 24 的 Unicode 17 展开 Unified_Ideograph，兼容不支持 \p{…} 的 JSON Schema 校验器。
NAME_PATTERN = (
    "^[〇a-zA-Z0-9_\u3400-\u4dbf\u4e00-\u9fff"
    "\ufa0e\ufa0f\ufa11\ufa13\ufa14\ufa1f\ufa21\ufa23\ufa24\ufa27-\ufa29"
    "\U00020000-\U0002a6df\U0002a700-\U0002b81d\U0002b820-\U0002cead"
    "\U0002ceb0-\U0002ebe0\U0002ebf0-\U0002ee5d"
    "\U00030000-\U0003134a\U00031350-\U00033479]+$"
)
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=20,
                                        pattern=NAME_PATTERN)]
Password = Annotated[SecretStr, Field(min_length=6, max_length=128, description="新密码为 6–128 个字符，拒绝常见弱密码和纯空白"),
                     AfterValidator(valid_secret)]
# Login and current-password checks must still accept pre-existing passwords.
Credential = Annotated[SecretStr, Field(min_length=1, max_length=128), AfterValidator(valid_secret)]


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
