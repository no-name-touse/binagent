import json
from unittest.mock import Mock
from urllib.parse import parse_qs

import pytest
from alibabacloud_green20220302.client import Client
from alibabacloud_green20220302.models import (
    ImageModerationResponse,
    TextModerationPlusResponse,
)
from alibabacloud_tea_openapi.exceptions import ClientException
from darabonba.core import DaraCore
from darabonba.exceptions import RetryError, UnretryableException
from darabonba.policy.retry import RetryPolicyContext
from darabonba.response import DaraResponse

from tools.content_moderation.content_moderation import ContentModerator, ModerationSettings


def provider_response(kind, *, risk="none", labels=("nonLabel",), code=200, status=200):
    model = TextModerationPlusResponse if kind == "text" else ImageModerationResponse
    return model().from_map(
        {
            "statusCode": status,
            "body": {
                "Code": code,
                "RequestId": "req-123",
                "FutureField": "ignored",
                "Data": {
                    "RiskLevel": risk,
                    "Result": [
                        {
                            "Label": label,
                            "FutureField": 42,
                            **({"Confidence": 84.25} if not label.startswith("nonLabel") else {}),
                        }
                        for label in labels
                    ],
                },
            },
        }
    )


@pytest.fixture
def moderation(monkeypatch):
    monkeypatch.setattr("tools.content_moderation.content_moderation.time.sleep", lambda _: None)
    client = Mock(spec=Client)
    return ContentModerator(
        ModerationSettings(_env_file=None, moderation_max_attempts=3), client=client
    ), client


@pytest.mark.parametrize(
    "risk,labels,expected",
    [
        ("none", ("nonLabel",), "allow"),
        ("low", ("sexual_terms",), "allow"),
        ("medium", ("political_figure",), "review"),
        ("high", ("political_figure", "sexual_terms"), "review"),
        ("high", ("political_figure", "pornographic_adult"), "block"),
        ("future-value", ("nonLabel",), "error"),
        (None, ("nonLabel",), "error"),
        ("none", (), "error"),
    ],
)
def test_text_policy_and_actual_scores(moderation, risk, labels, expected):
    tool, client = moderation
    call = client.text_moderation_plus_with_options
    call.return_value = provider_response("text", risk=risk, labels=labels)
    result = tool.check_text("本轮请求原文", "前一轮上下文")
    assert result.decision == expected and result.provider_request_id == "req-123"
    assert result.policy_version == "aigc-v1"
    if expected != "error":
        assert result.labels == list(labels)
        assert result.scores == {label: 84.25 for label in labels if label != "nonLabel"}
    assert call.call_count == 1
    request, runtime = call.call_args.args
    assert request.service == "llm_query_moderation"
    assert json.loads(request.service_parameters)["content"].endswith("本轮请求原文")
    assert "前一轮上下文" in json.loads(request.service_parameters)["content"]
    assert runtime.connect_timeout == 2000 and runtime.read_timeout == 6000
    assert runtime.autoretry is False


def test_text_limits_include_context_and_do_not_truncate(moderation):
    tool, client = moderation
    call = client.text_moderation_plus_with_options
    call.return_value = provider_response("text")
    text = "字" * 2000
    assert tool.check_text(text, "相关背景").error_code == "text_too_long"
    assert tool.check_text(text + "字").error_code == "text_too_long"
    assert tool.check_text("   ").error_code == "invalid_text"
    call.assert_not_called()
    assert tool.check_text(text).decision == "allow"
    assert json.loads(call.call_args.args[0].service_parameters) == {"content": text}


@pytest.mark.parametrize(
    "status,code,retries",
    [(200, 400, 1), (200, 408, 1), (503, 200, 3), (200, 581, 3), (200, 588, 3), (401, 200, 1)],
)
def test_http_and_business_errors(moderation, status, code, retries):
    tool, client = moderation
    call = client.text_moderation_plus_with_options
    call.return_value = provider_response("text", status=status, code=code)
    result = tool.check_text("画小猫")
    assert result.decision == "error" and result.provider_request_id == "req-123"
    assert result.error_code == (
        f"provider_http_{status}" if status != 200 else f"provider_business_{code}"
    )
    assert call.call_count == retries


def test_sdk_exception_and_wrapped_transport_retry(moderation, caplog):
    tool, client = moderation
    call = client.image_moderation_with_options
    secret_url = "https://storage.example.com/raw.png?signature=sensitive"
    call.side_effect = [
        ClientException(status_code=429, request_id="rate-limit", message=secret_url),
        UnretryableException(RetryPolicyContext(exception=RetryError(secret_url))),
        TimeoutError(secret_url),
    ]
    with caplog.at_level("INFO", logger=ContentModerator.__module__):
        result = tool.check_image_url(secret_url, "asset-42", job_id="job-1")
    assert result.decision == "error" and result.error_code == "provider_timeout"
    assert call.call_count == 3
    for args in call.call_args_list:
        request = args.args[0]
        assert request.service == "aigcCheck"
        assert json.loads(request.service_parameters) == {
            "imageUrl": secret_url,
            "dataId": "asset-42",
        }
    assert "job_id=job-1" in caplog.text and "request_id=rate-limit" in caplog.text
    assert secret_url not in caplog.text


def test_invalid_image_parameters_do_not_call_provider(moderation):
    tool, client = moderation
    assert (
        tool.check_image_url("/api/attachments/example", "asset").error_code == "invalid_image_url"
    )
    assert (
        tool.check_image_url("https://storage.example.com", "无效").error_code == "invalid_asset_id"
    )
    client.image_moderation_with_options.assert_not_called()


def test_official_sdk_signs_and_parses_both_operations_without_network(monkeypatch):
    monkeypatch.setenv("ALIBABA_CLOUD_ACCESS_KEY_ID", "test-id")
    monkeypatch.setenv("ALIBABA_CLOUD_ACCESS_KEY_SECRET", "test-secret")
    monkeypatch.setenv("ALIBABA_CLOUD_SECURITY_TOKEN", "test-token")
    monkeypatch.delenv("DEBUG", raising=False)
    actions = []

    def fake_transport(request, runtime):
        assert request.headers["host"] == "green-cip.cn-shanghai.aliyuncs.com"
        assert request.headers["Authorization"]
        assert request.headers["x-acs-security-token"] == "test-token"
        action = request.headers["x-acs-action"]
        params = parse_qs(request.body if isinstance(request.body, str) else request.body.decode())
        actions.append((action, params["Service"][0], json.loads(params["ServiceParameters"][0])))
        result = DaraResponse()
        result.status_code = 200
        result.headers = {}
        result.body = json.dumps(
            {
                "Code": 200,
                "RequestId": "mock-request",
                "Data": {"RiskLevel": "none", "Result": [{"Label": "nonLabel"}]},
            }
        ).encode()
        return result

    monkeypatch.setattr(DaraCore, "do_action", fake_transport)
    tool = ContentModerator(ModerationSettings(_env_file=None, moderation_max_attempts=1))
    url = "https://storage.example.com/example.png?signature=test"
    assert tool.check_text("画小猫").decision == "allow"
    assert tool.check_image_url(url, "id-1").decision == "allow"
    assert actions == [
        ("TextModerationPlus", "llm_query_moderation", {"content": "画小猫"}),
        ("ImageModeration", "aigcCheck", {"imageUrl": url, "dataId": "id-1"}),
    ]


def test_generated_image_uses_temporary_provider_bucket(moderation, monkeypatch):
    import io
    from types import SimpleNamespace

    from PIL import Image

    from tools.content_moderation import content_moderation as module

    tool, client = moderation
    tmp_token = SimpleNamespace(
        access_key_id="temporary-id",
        access_key_secret="temporary-secret",
        security_token="temporary-token",
        oss_internet_end_point="http://oss-cn-shanghai.aliyuncs.com",
        bucket_name="provider-bucket",
        file_name_prefix="temporary/prefix/",
    )
    client.describe_upload_token_with_options.return_value = SimpleNamespace(
        status_code=200, body=SimpleNamespace(code=200, data=tmp_token)
    )
    bucket = Mock()
    bucket.put_object.return_value.status = 200
    bucket_factory = Mock(return_value=bucket)
    monkeypatch.setattr(module.oss2, "Bucket", bucket_factory)
    client.image_moderation_with_options.return_value = provider_response("image")
    output = io.BytesIO()
    Image.new("RGB", (205, 205)).save(output, format="PNG")
    image = output.getvalue()

    assert tool.check_generated_png(image, job_id="test-job").decision == "allow"
    assert bucket_factory.call_args.args[1:] == (
        "https://oss-cn-shanghai.aliyuncs.com",
        "provider-bucket",
    )
    object_name, data = bucket.put_object.call_args.args
    params = json.loads(client.image_moderation_with_options.call_args.args[0].service_parameters)
    assert object_name.startswith("temporary/prefix/") and object_name.endswith(".png")
    assert data == image
    assert params == {
        "ossBucketName": "provider-bucket",
        "ossObjectName": object_name,
        "dataId": "test-job",
    }


def test_oversize_png_copy_preserves_image_dimensions(monkeypatch):
    import io
    import random

    from PIL import Image

    from tools.content_moderation import content_moderation as module

    out = io.BytesIO()
    size = (256, 256)
    Image.frombytes("RGB", size, random.Random(10).randbytes(256 * 256 * 3)).save(out, format="PNG")
    original = out.getvalue()
    monkeypatch.setattr(module, "MAX_IMAGE_BYTES", 50_000)
    data, suffix, mime = module._upload_image_bytes(original)
    assert len(data) <= 50_000 < len(original)
    assert suffix == ".jpg" and mime == "image/jpeg"
    with Image.open(io.BytesIO(data)) as image:
        assert image.size == size and image.format == "JPEG"
