import re
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator


class EmailInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(max_length=254)

    @field_validator("email")
    @classmethod
    def qq_email(cls, value: str) -> str:
        value = value.strip().lower()
        if not re.fullmatch(r"[a-z0-9][a-z0-9._+-]{0,63}@qq\.com", value):
            raise ValueError("请输入有效的 QQ 邮箱（@qq.com）")
        return value


class LoginInput(EmailInput):
    code: str = Field(pattern=r"^[0-9]{6}$")


class PasswordInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: SecretStr = Field(min_length=8, max_length=128)


class PasswordLoginInput(EmailInput):
    password: SecretStr = Field(min_length=1, max_length=128)


class PasswordResetInput(LoginInput):
    password: SecretStr = Field(min_length=8, max_length=128)


class ProfileInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nickname: str = Field(min_length=1, max_length=40)

    @field_validator("nickname")
    @classmethod
    def clean_nickname(cls, value: str) -> str:
        value = value.strip()
        if not value or any(ord(c) < 32 or ord(c) == 127 for c in value):
            raise ValueError("昵称不能为空或包含控制字符")
        return value


class UserOutput(BaseModel):
    id: str
    email: str
    nickname: str
    has_password: bool
    created_at: datetime
    updated_at: datetime
    last_login_at: datetime


class MessageOutput(BaseModel):
    message: str


class CodeOutput(MessageOutput):
    retry_after_seconds: int
