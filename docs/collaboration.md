# 三人协作接入指南

## 分支与模块

本次账号基础在 `wzh` 分支。各自使用个人分支，经 Pull Request 合并；不要直接覆盖同学分支或强推。建议基础版本合入 `main` 后，两位同学从统一基线继续开发，避免各自复制一套登录、配置和数据库连接。

建议模块边界：

| 模块 | 接入位置 | 依赖 |
| --- | --- | --- |
| 登录/用户资料 | 已有 `backend/app/auth.py`、`models.py` | 当前基础工程 |
| 会话/消息/私有图片 | 已有 `backend/app/chat/`、`models.py` | 当前用户 ID、共享数据库 |
| H3与水印 | 已有 `backend/app/generation/`，调用 `chat/pipeline.py` | 独立模型环境、CPU水印环境、数据库任务 |
| 提示词优化/外部模型 | 可新增 `backend/app/integrations/` | 实际模型 API、已保存上下文 |
| 创作页面 | 已有 `frontend/src/chat/` 组件和 typed API | 对话/附件/任务契约 |

目前已实现账号、持久化对话和结果存储，并通过独立 worker 接入服务器 H3 CLI 与zgb的TrustMark隐形水印。启用H3后仅支持文字与1:1，水印回读验证后保存完整4K PNG。提示词优化和参考图理解待接入。后续按[模型接入说明](generation-integration.md)扩展现有 worker/适配器，不要重复建立消息/图片表。未启用模型时前端明确显示等待接入。

## 使用现有身份和数据库

新增 FastAPI router，在 `create_app()` 中 `include_router`。读取数据库用 `Session(request.app.state.engine)`；修改用 `transaction(request.app.state.engine)`。`current_user(request, db)` 验证 Cookie 并返回当前 `User`，无有效会话自动抛401，尚未设置密码抛403。只有账号恢复/首次设置密码等少数端点可以使用 `require_password=False`；新业务接口保留默认限制。

```python
from fastapi import APIRouter, Request
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.auth import current_user

router = APIRouter(prefix="/api/conversations")

# 自定义模块中的示例。现有会话 API 已由 chat/routes.py 实现，不要重复注册。
@router.get("")
def list_conversations(request: Request):
    with Session(request.app.state.engine) as db:
        user = current_user(request, db)
        return db.scalars(select(Conversation).where(Conversation.user_id == user.id)).all()
```

所有会话、图片和任务查询都用服务端 `user.id` 过滤；不能相信客户端提交的 `user_id`。更新/删除任务时同样验证所属关系。不要把外部模型密钥发给浏览器。后台长任务使用独立短事务，**不在数据库事务中等待整个推理过程**。

当前发验证码的短事务为同邮箱并发一致性持锁等待 SMTP，连接操作超时为 10 秒；这是账号模块的选择，不能照搬到耗时数分钟的生图流程。

## 新增数据库表

1. 导入统一 `Base` 定义模型。若拆分到新文件，确保 `migrations/env.py` 能导入它，让自动迁移发现模型。
2. 从最新基线拉取其他人的迁移，再运行 `alembic revision --autogenerate -m "add conversations"`。
3. 检查 migration 的字段、索引、外键、upgrade 和 downgrade，提交迁移文件。
4. 如出现多头迁移，团队先确认合并顺序，再用 Alembic merge 创建合并迁移；不要修改同学已经应用的迁移历史。
5. 测试必须使用专用数据库。不要提交 SQLite 文件或发件凭据。

账号表包含 UUID 用户 ID、唯一邮箱、昵称及 UTC 时间戳。0002迁移已实现用户 → 会话 → 消息/图片，以及会话 → 生图任务；0003增加密码摘要和每次任务的 `aspect_ratio`。原始提示词与优化提示词分开保存；生图适配器从 `GenerationContext.aspect_ratio` 读取比例，再映射为支持的宽高。图片标记为reference或output；水印模块后续可处理output并增加自己的资源元数据。

0004增加独立 `password_reset_codes` 表，邮箱找回密码不得复用注册验证码。重置成功撤销账号所有会话；对话、图片和用户ID不变。邮件显示名称通过 `SMTP_SENDER_NAME` 配置，默认 BinAgent，发件地址继续使用实际SMTP账号。

## 模型 HTTP API 必须先确认

目前 [模型仓库](https://github.com/OrganeDog/minimax-h3-image-engine) 只有 CLI。请模型部署方提供以下内容后，再实现适配器：

- API base URL、认证方式，以及开发/生产各自的访问凭据。
- 提交任务所需的 prompt、宽高、seed 等字段、范围与默认值。
- 返回的外部任务 ID、查询任务状态接口、成功与失败结构。
- 图片返回为下载 URL、对象存储 key、base64 还是二进制；资源有效期和访问权限。
- 并发/排队规则、取消、超时、重试和幂等语义。

README 给出的生成时间以分钟计，建议业务 API 用 `提交 → 查询状态 → 获取结果`；任务状态和错误写数据库，不让前端请求一直等待 GPU。失败重试不能产生重复收费/重复任务；由外部接口的幂等能力决定策略。

0005为任务增加预留水印ID，为附件增加水印ID、验证状态和最终文件SHA-256。隐形水印通过独立CPU环境处理，不往Web环境安装Torch；失败不返回原图。原样保存通过验证的PNG，不能再编码后继续沿用旧哈希或验证状态。后续如增加可见水印，应在最终隐形水印嵌入之前完成所有图像修改，再提取验证与计算最终哈希。下载链接继续按用户权限生成。
