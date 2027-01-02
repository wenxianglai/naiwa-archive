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


def normalize_login_name(value: str) -> str:
    if not value.strip("0123456789_"):
        raise ValueError("用户名至少要有一个汉字或英文字母")
    return value.lower()


LoginName = Annotated[Name, AfterValidator(normalize_login_name),
                      Field(description="2 到 20 个字，须含汉字或英文字母，英文不区分大小写")]
Password = Annotated[SecretStr, Field(min_length=6, max_length=128, description="新密码为 6 到 128 个字符"),
                     AfterValidator(valid_secret)]
Credential = Annotated[SecretStr, Field(min_length=1, max_length=128), AfterValidator(valid_secret)]


class Register(Contract):
    username: Name
    login_name: LoginName | None = None
    password: Password
    avatar_id: AvatarId | None = None


class AccountLookup(Contract):
    user_id: UserId | None = None
    login_name: LoginName | None = None

    @model_validator(mode="after")
    def one_identifier(self):
        if (self.user_id is None) == (self.login_name is None):
            raise ValueError("请填写用户名或数字账号，两者选一")
        return self


class Login(AccountLookup):
    password: Credential


class PasswordProof(Contract):
    current_password: Credential


class ChangePassword(PasswordProof):
    new_password: Password


class ResetPassword(AccountLookup):
    recovery_code: Credential
    new_password: Password


class EditProfile(Contract):
    username: Name | None = None
    avatar_id: AvatarId | None = None
    login_name: LoginName | None = None
    current_password: Credential | None = None
    bio: Annotated[str, StringConstraints(strip_whitespace=True, max_length=80, pattern=r"^[^\x00-\x1f]*$")] | None = None
    profile_public: bool | None = Field(None, strict=True)
    likes_public: bool | None = Field(None, strict=True)

    @model_validator(mode="after")
    def validate_patch(self):
        if {"login_name", "current_password"} & self.model_fields_set:
            if (self.model_fields_set != {"login_name", "current_password"}
                    or self.login_name is None or self.current_password is None):
                raise ValueError("设置用户名时只需提供用户名和当前密码")
            return self
        if not self.model_fields_set or any(
            getattr(self, key) is None for key in self.model_fields_set - {"avatar_id"}
        ):
            raise ValueError("请填写要修改的资料")
        return self


class Profile(Contract):
    id: int
    username: str
    login_name: str | None = None
    avatar_id: int | None
    custom_avatar: str | None = None
    bio: str = ""
    profile_public: bool = False
    likes_public: bool = False

    @property
    def display_name(self) -> str:
        return f"{self.username}#{self.id}"

    display_name = computed_field(description="展示用昵称，格式为 username#用户ID")(display_name)


class Me(Contract):
    data: Profile


class WithRecovery(Me):
    recovery_code: str


class AvatarChoice(Contract):
    id: int
    name: str


class Avatars(Contract):
    data: list[AvatarChoice]
    allow_custom_avatar: bool


class Success(Contract):
    ok: bool = True
