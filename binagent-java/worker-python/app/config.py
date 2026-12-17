from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator

from tools.content_moderation.content_moderation import ModerationSettings


class Settings(ModerationSettings):
    moderation_enabled: bool = False
    moderation_image_enabled: bool = True

    environment: Literal["development", "production"] = "development"
    database_url: str = "sqlite:///./.local/binagent.db"
    secret_key: str = Field(default="", repr=False)
    allowed_origins: list[str] = Field(
        default_factory=lambda: ["http://127.0.0.1:5173", "http://localhost:5173"]
    )
    cookie_secure: bool = True
    cookie_name: str = "binagent_session"
    session_seconds: int = Field(default=604800, ge=60, le=2592000)
    mail_mode: Literal["outbox", "smtp"] = "outbox"
    outbox_dir: Path = Path(".local/outbox")
    smtp_host: str = "smtp.qq.com"
    smtp_port: int = 465
    smtp_security: Literal["ssl", "starttls"] = "ssl"
    smtp_username: str = ""
    smtp_password: str = Field(default="", repr=False)
    smtp_sender: str = ""
    smtp_sender_name: str = Field(default="BinAgent", min_length=1, max_length=100)
    submit_rate_limit_redis_url: SecretStr = SecretStr("")
    submit_rate_limit_max_requests: int = Field(default=5, ge=1)
    submit_rate_limit_window_seconds: int = Field(default=60, ge=1)
    generation_enabled: bool = False
    generation_paused: bool = False
    prompt_pe_enabled: bool = False
    context_enabled: bool = False
    intent_analysis_enabled: bool = False
    intent_model: str = Field(default="deepseek-flash", min_length=1, max_length=128)
    intent_timeout_seconds: int = Field(default=30, ge=5, le=120)
    deepseek_api_key: str = Field(default="", repr=False)
    pe_root: Path = Path("/root/autodl-tmp/jdy")
    h3_python: Path = Path("/root/vllm-omni-env/bin/python")
    h3_repo: Path = Path("/root/autodl-tmp/minimax-h3-image-engine")
    h3_fast_enabled: bool = False
    h3_fast_resident: bool = False
    h3_fast_repo: Path | None = None
    h3_nvfp4_checkpoint: Path | None = None
    h3_fast_cuda_home: Path | None = None
    h3_model_dir: Path = Path("/root/autodl-tmp/huggingface/hub")
    generation_work_dir: Path = Path(".local/generation")
    generation_timeout_seconds: int = Field(default=1800, ge=1, le=7200)
    generation_max_pending_per_user: int = Field(default=3, ge=1, le=10)
    watermark_enabled: bool = False
    watermark_python: Path = Path("/root/autodl-tmp/binagent/watermark-venv/bin/python")
    watermark_tool: Path = (
        Path(__file__).resolve().parents[1] / "tools/image-postprocess/image_postprocess.py"
    )
    watermark_timeout_seconds: int = Field(default=120, ge=1, le=600)

    @field_validator("smtp_sender_name")
    @classmethod
    def safe_sender_name(cls, value: str) -> str:
        if not value.strip() or any(ord(c) < 32 or ord(c) == 127 for c in value):
            raise ValueError("邮件发件人名称不能包含控制字符或为空")
        return value.strip()

    @model_validator(mode="after")
    def validate_production(self):
        if self.moderation_enabled and not all(
            field.get_secret_value().strip()
            for field in (self.alibaba_cloud_access_key_id, self.alibaba_cloud_access_key_secret)
        ):
            raise ValueError("启用内容审核需要配置阿里云 AccessKey ID 和 AccessKey Secret")
        if self.environment == "production":
            if len(self.secret_key) < 32 or self.secret_key.lower().startswith("change"):
                raise ValueError("生产环境需要至少 32 字符的随机 SECRET_KEY")
            if self.mail_mode != "smtp" or not self.cookie_secure:
                raise ValueError("生产环境必须使用 SMTP 和 Secure Cookie")
            if not all((self.smtp_username, self.smtp_password, self.smtp_sender)):
                raise ValueError("生产环境必须配置 SMTP 发件凭据")
            if not self.allowed_origins or any(
                not o.startswith("https://") for o in self.allowed_origins
            ):
                raise ValueError("生产环境 ALLOWED_ORIGINS 必须为明确的 HTTPS 来源")
        return self

    @property
    def fast_generation_available(self) -> bool:
        repo, checkpoint, cuda = self.h3_fast_repo, self.h3_nvfp4_checkpoint, self.h3_fast_cuda_home
        return (
            self.generation_enabled
            and self.h3_fast_enabled
            and repo is not None
            and repo.is_absolute()
            and repo.is_dir()
            and checkpoint is not None
            and checkpoint.is_absolute()
            and checkpoint.suffix == ".safetensors"
            and checkpoint.is_file()
            and cuda is not None
            and cuda.is_absolute()
            and (cuda / "bin/nvcc").is_file()
        )

    @property
    def secure_cookie(self) -> bool:
        return self.environment == "production" and self.cookie_secure
