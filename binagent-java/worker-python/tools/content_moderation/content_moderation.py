"""Alibaba Cloud text and image moderation for trusted backend callers."""

import io
import json
import logging
import math
import os
import random
import re
import time
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import urlsplit
from uuid import uuid4

import oss2
from alibabacloud_credentials.client import Client as CredentialClient
from alibabacloud_green20220302.client import Client
from alibabacloud_green20220302.models import ImageModerationRequest, TextModerationPlusRequest
from alibabacloud_tea_openapi.utils_models import Config
from darabonba.exceptions import RetryError, UnretryableException
from darabonba.policy.retry import RetryOptions
from darabonba.runtime import RuntimeOptions
from PIL import Image
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)
Decision = Literal["allow", "block", "review", "error"]
Kind = Literal["text", "image"]

# Update the version when changing local rules. Product owners must confirm exceptions.
POLICY_VERSION = "aigc-v1"
RISK_DECISIONS: dict[str, Decision] = {
    "none": "allow",
    "low": "allow",
    "medium": "review",
    "high": "block",
}
CONTEXTUAL_LABELS = {
    "text": {"political_figure", "sexual_terms"},
    "image": {"political_politicalFigure", "sexual_pregnancy"},
}
NEUTRAL_LABELS = {"nonLabel", "nonLabel_lib"}
TRANSIENT_BUSINESS_CODES = {
    "text": {500, 581, 588},
    "image": {403, 404, 405, 500},
}
HTTP_RETRY_CODES = {408, 429, 500, 502, 503, 504}
SAFE_ID = re.compile(r"[a-zA-Z0-9_.-]{1,64}")
MAX_IMAGE_BYTES = 20_000_000
OSS_HOST = re.compile(r"oss-[a-z0-9-]+\.aliyuncs\.com")


class ModerationSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    alibaba_cloud_access_key_id: SecretStr = SecretStr("")
    alibaba_cloud_access_key_secret: SecretStr = SecretStr("")
    alibaba_cloud_security_token: SecretStr = SecretStr("")
    moderation_endpoint: str = "green-cip.cn-shanghai.aliyuncs.com"
    moderation_text_service: str = Field(default="llm_query_moderation", min_length=1)
    moderation_image_service: str = Field(default="aigcCheck", min_length=1)
    moderation_text_max_chars: int = Field(default=2000, ge=1, le=2000)
    moderation_connect_timeout_ms: int = Field(default=2000, ge=100, le=30000)
    moderation_read_timeout_ms: int = Field(default=6000, ge=100, le=30000)
    moderation_max_attempts: int = Field(default=3, ge=1, le=4)


@dataclass(frozen=True)
class ModerationResult:
    decision: Decision
    message: str
    labels: list[str] = field(default_factory=list)
    scores: dict[str, float] = field(default_factory=dict)
    provider_request_id: str | None = None
    policy_version: str = POLICY_VERSION
    error_code: str | None = None


def _error(code, message="内容审核暂不可用", *, request_id=None):
    return ModerationResult("error", message, provider_request_id=request_id, error_code=code)


def _request_id(value):
    # Only accept identifiers, never free text from an upstream exception/response.
    return (
        value if isinstance(value, str) and value != "None" and SAFE_ID.fullmatch(value) else None
    )


def _response_result(kind, response, params):
    body = response.body
    request_id = _request_id(getattr(body, "request_id", None))
    status = response.status_code
    if status != 200:
        return _error(
            f"provider_http_{status}" if type(status) is int else "provider_invalid_response",
            request_id=request_id,
        ), status in HTTP_RETRY_CODES
    code = getattr(body, "code", None)
    if type(code) is not int:
        return _error("provider_invalid_response", request_id=request_id), False
    if code != 200:
        return _error(f"provider_business_{code}", request_id=request_id), (
            code in TRANSIENT_BUSINESS_CODES[kind]
        )

    data = body.data
    risk = getattr(data, "risk_level", None)
    items = getattr(data, "result", None)
    if not isinstance(risk, str) or risk not in RISK_DECISIONS:
        return _error("provider_unknown_risk", request_id=request_id), False
    if not isinstance(items, list) or not items:
        return _error("provider_invalid_response", request_id=request_id), False
    if kind == "image" and data.data_id not in (None, "", params["dataId"]):
        return _error("provider_image_mismatch", request_id=request_id), False

    labels, scores = [], {}
    for item in items:
        label = getattr(item, "label", None)
        if not isinstance(label, str) or not label.strip():
            return _error("provider_invalid_response", request_id=request_id), False
        if label not in labels:
            labels.append(label)
        score = getattr(item, "confidence", None)
        if type(score) in (int, float) and math.isfinite(score):
            scores[label] = max(scores.get(label, score), score)
    decision = RISK_DECISIONS[risk]
    hits = set(labels) - NEUTRAL_LABELS
    if risk == "high" and hits and hits <= CONTEXTUAL_LABELS[kind]:
        decision = "review"
    return ModerationResult(
        decision,
        {"allow": "审核通过", "block": "内容未通过审核", "review": "内容待复核"}[decision],
        labels,
        scores,
        request_id,
    ), False


def _exception_result(exc):
    if isinstance(exc, UnretryableException):
        exc = exc.inner_exception
    status = getattr(exc, "status_code", None)
    data = getattr(exc, "data", None)
    request_id = _request_id(getattr(exc, "request_id", None))
    if isinstance(data, dict):
        request_id = request_id or _request_id(data.get("RequestId") or data.get("requestId"))
    if type(status) is int:
        return _error(f"provider_http_{status}", request_id=request_id), status in HTTP_RETRY_CODES
    if isinstance(exc, TimeoutError):
        return _error("provider_timeout", request_id=request_id), True
    if isinstance(exc, (RetryError, ConnectionError)):
        return _error("provider_transport", request_id=request_id), True
    return _error("provider_call_failed", request_id=request_id), False


def _sdk_debug_enabled() -> bool:
    return os.getenv("DEBUG", "").lower() == "sdk"


def _upload_image_bytes(data: bytes) -> tuple[bytes, str, str]:
    if len(data) <= MAX_IMAGE_BYTES:
        return data, ".png", "image/png"
    # Preserve full dimensions. Only the moderation copy is re-encoded.
    with Image.open(io.BytesIO(data)) as source, source.convert("RGB") as image:
        for quality in (90, 75, 55):
            with io.BytesIO() as output:
                image.save(output, format="JPEG", quality=quality)
                if output.tell() <= MAX_IMAGE_BYTES:
                    return output.getvalue(), ".jpg", "image/jpeg"
    raise ValueError("Image exceeds moderation upload size")


class ContentModerator:
    """Synchronous SDK wrapper. Run in a worker or offload from the event loop."""

    def __init__(self, settings: ModerationSettings, *, client: Client | None = None):
        self.settings = settings
        self._client = client
        self._runtime = RuntimeOptions(
            connect_timeout=settings.moderation_connect_timeout_ms,
            read_timeout=settings.moderation_read_timeout_ms,
            autoretry=False,
        )

    def _get_client(self):
        if self._client is None:
            key_id = self.settings.alibaba_cloud_access_key_id.get_secret_value()
            key_secret = self.settings.alibaba_cloud_access_key_secret.get_secret_value()
            token = self.settings.alibaba_cloud_security_token.get_secret_value()
            if any((key_id, key_secret, token)) and not (key_id and key_secret):
                raise ValueError("Incomplete Alibaba Cloud environment credentials")
            self._client = Client(
                Config(
                    access_key_id=key_id,
                    access_key_secret=key_secret,
                    security_token=token,
                    credential=None if key_id else CredentialClient(),
                    endpoint=self.settings.moderation_endpoint,
                    protocol="HTTPS",
                    retry_options=RetryOptions(retryable=False),
                )
            )
        return self._client

    def check_text(
        self, text: str, context: str | None = None, *, job_id: str | None = None
    ) -> ModerationResult:
        if (
            not isinstance(text, str)
            or not text.strip()
            or (context is not None and not isinstance(context, str))
        ):
            return _error("invalid_text", "待审核提示词无效")
        content = f"相关上下文：\n{context}\n\n本轮请求：\n{text}" if context else text
        if len(content) > self.settings.moderation_text_max_chars:
            limit = self.settings.moderation_text_max_chars
            return _error("text_too_long", f"本轮提示词与审核上下文合计不能超过 {limit} 字")
        return self._check("text", {"content": content}, job_id)

    def check_image_url(
        self, image_url: str, asset_id: str, *, job_id: str | None = None
    ) -> ModerationResult:
        """Use a short lived HTTPS URL from trusted storage; never accept a user URL."""
        if not isinstance(asset_id, str) or not SAFE_ID.fullmatch(asset_id):
            return _error("invalid_asset_id", "图片标识无效")
        if (
            not isinstance(image_url, str)
            or len(image_url) > 2048
            or not re.fullmatch(r"[!-~]+", image_url)
        ):
            return _error("invalid_image_url", "图片审核地址无效")
        try:
            url = urlsplit(image_url)
            valid = (
                url.scheme == "https"
                and url.hostname
                and url.username is None
                and not url.fragment
                and "\\" not in image_url
            )
        except ValueError:
            valid = False
        if not valid:
            return _error("invalid_image_url", "图片审核地址无效")
        return self._check("image", {"imageUrl": image_url, "dataId": asset_id}, job_id)

    def check_generated_png(self, data: bytes, *, job_id: str) -> ModerationResult:
        """Scan a trusted generated PNG using the provider's temporary upload bucket."""
        if _sdk_debug_enabled():
            return _error("sdk_debug_enabled")
        if not SAFE_ID.fullmatch(job_id) or not data.startswith(b"\x89PNG\r\n\x1a\n"):
            return _error("invalid_generated_image")
        try:
            upload, suffix, content_type = _upload_image_bytes(data)
            response = self._get_client().describe_upload_token_with_options(self._runtime)
            body = response.body
            if response.status_code != 200 or body.code != 200 or body.data is None:
                return _error(
                    "provider_upload_token_failed", request_id=_request_id(body.request_id)
                )
            token = body.data
            endpoint = token.oss_internet_end_point
            host = urlsplit(endpoint if "://" in endpoint else "//" + endpoint).hostname
            if host is None or not OSS_HOST.fullmatch(host):
                return _error("provider_invalid_upload_host")
            credentials = (token.access_key_id, token.access_key_secret, token.security_token)
            if not all((*credentials, token.bucket_name, token.file_name_prefix)):
                return _error("provider_invalid_upload_token")
            bucket = oss2.Bucket(
                oss2.StsAuth(*credentials),
                f"https://{host}",
                token.bucket_name,
                connect_timeout=self.settings.moderation_read_timeout_ms / 1000,
            )
            object_name = token.file_name_prefix + uuid4().hex + suffix
            uploaded = bucket.put_object(
                object_name, upload, headers={"Content-Type": content_type}
            )
            if uploaded.status != 200:
                return _error("provider_upload_failed")
        except Exception:  # noqa: BLE001 - never expose upload credentials or endpoints
            logger.warning("moderation job_id=%s kind=image stage=upload failed", job_id)
            return _error("provider_upload_failed")
        return self._check(
            "image",
            {"ossBucketName": token.bucket_name, "ossObjectName": object_name, "dataId": job_id},
            job_id,
        )

    def _check(self, kind: Kind, params: dict, job_id: str | None) -> ModerationResult:
        if _sdk_debug_enabled():
            # The SDK debug dump includes request bodies and authorization headers.
            return _error("sdk_debug_enabled")
        payload = json.dumps(params, ensure_ascii=False)
        if kind == "text":
            request = TextModerationPlusRequest(
                service=self.settings.moderation_text_service, service_parameters=payload
            )
        else:
            request = ImageModerationRequest(
                service=self.settings.moderation_image_service, service_parameters=payload
            )
        for attempt in range(1, self.settings.moderation_max_attempts + 1):
            started = time.monotonic()
            try:
                client = self._get_client()
                if kind == "text":
                    response = client.text_moderation_plus_with_options(request, self._runtime)
                else:
                    response = client.image_moderation_with_options(request, self._runtime)
                result, retry = _response_result(kind, response, params)
            except Exception as exc:  # noqa: BLE001 - keep SDK failures out of the business layer
                result, retry = _exception_result(exc)
            logger.info(
                "moderation job_id=%s kind=%s request_id=%s duration_ms=%d "
                "decision=%s error_code=%s attempt=%d",
                _request_id(job_id),
                kind,
                result.provider_request_id,
                (time.monotonic() - started) * 1000,
                result.decision,
                result.error_code,
                attempt,
            )
            if not retry or attempt == self.settings.moderation_max_attempts:
                return result
            time.sleep(0.25 * 2 ** (attempt - 1) + random.uniform(0, 0.15))
