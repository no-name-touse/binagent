# 阿里云内容审核

BinAgent 在提示词入队前调用 `TextModerationPlus / llm_query_moderation`。提示词增强产生的新文本会在发给生图模型前再审核。原始提示词最多 2000 字，增强结果超过同一上限时退回提交时已审核的原文。

Worker 在图片生成后、加水印和发布前调用 `ImageModeration / aigcCheck`，按阿里云规则返回图片风险标签。图片由后端使用 `DescribeUploadToken` 上传至内容审核服务自带的临时 OSS，阿里云说明该副本保留 30 分钟。超过 20 MB 时只压缩全尺寸审核副本；加水印和下载仍使用原图。线上请求只提交本轮提示词、实际使用的增强文本和生成图。

仅 `allow` 继续。沿用 `aigc-v1` 的风险映射，`none/low` 放行，`medium` 和默认标签例外标记 `review`，其余 `high` 拦截。当前无人工复核入口，`review` 同样阻止入队或发布。接口故障、上传失败、超时或未知响应也会阻止入队或发布。日志记录阶段、请求 ID 和决策，避免写入内容和密钥。

## 启用

1. 在阿里云开通文本审核 PLUS 和图片审核增强版，给同一个专用 RAM 用户授予内容审核 API 权限。阿里云文档示例使用 `AliyunYundunGreenWebFullAccess`。
2. 在服务器 `/root/autodl-tmp/binagent/shared/.env` 填写 `ALIBABA_CLOUD_ACCESS_KEY_ID` 和 `ALIBABA_CLOUD_ACCESS_KEY_SECRET`。使用 STS 临时凭证时，再填写 `ALIBABA_CLOUD_SECURITY_TOKEN`。临时 OSS 上传凭证由阿里云运行时签发。
3. 确认没有任务处于处理中，再设置 `MODERATION_ENABLED=true` 并重启 `backend` 和 `generation`，使两者同时读取配置。启用后先用一条普通提示词和一张生成图确认两种接口可用，再开放给用户。审核服务按阿里云规则计费。

仅启用文本审核时，设置 `MODERATION_ENABLED=true` 和 `MODERATION_IMAGE_ENABLED=false`。提交的提示词和实际用于推理的增强提示词仍按原流程审核。图片接口实测可用后，将 `MODERATION_IMAGE_ENABLED` 改回 `true`。

从仓库的 `backend` 目录运行测试。测试模拟云接口，不产生真实审核请求。

```sh
python -m pip install -e ".[dev]"
python -m pytest -q tests/test_moderation_integration.py tools/content_moderation/test_content_moderation.py
```

相关文档：[文本审核](https://help.aliyun.com/zh/document_detail/2671445.html) · [AIGC 图片审核](https://help.aliyun.com/zh/document_detail/2672918.html) · [本地图片上传 SDK](https://help.aliyun.com/zh/document_detail/467828.html)
