# 创作对话、参考图与历史记录设计

用户确认：登录后直接进入对话框，支持文字与图片，后续交由提示词增强和外部生图模型处理，结果在消息中展示。当前尚无模型 HTTP API，用户已选择先完成对话、图片上传、历史保存和接口接入位置，并授权执行。现有 React/TypeScript、FastAPI、SQLAlchemy/Alembic 和 wzh 分支继续使用；本地 .env 的 SMTP 凭据不改动、不提交。

## 方案

选择完整的持久化对话基础：侧栏会话、中间消息、底部编辑器、账号设置独立入口。仅修改界面无法为两位同学提供可靠的上下文和图片数据，因此不采用仅浏览器内存的演示。保留现有暖色设计，桌面侧栏、手机可折叠会话导航。

本次实际可用：创建/切换/删除会话、发送多轮文字和图片、预览与移除待发图、刷新后恢复历史、用户隔离、网络失败可重试。按最近更新排序，首条文字自动作为标题；支持仅图片请求。登录后恢复最近会话；无会话时显示欢迎页和输入框。

## 页面

```text
侧栏：新建对话 / 历史会话 / 账号设置 / 退出
主区：会话标题 / 用户文字和参考图 / 请求状态或真实模型结果
底部：待发图片缩略图 / 多行输入 / 上传图片 / 发送
```

Enter 发送、Shift+Enter 换行、中文输入法组合中不触发发送；内容为空且无图时禁用发送。发送中只锁定当前提交，错误保留文字与文件。删除需在页面确认。切换会话不会把旧请求回包展示到新会话。保存状态反馈区分网络失败、未登录、服务未接入和真实任务失败。

## 数据结构

- Conversation：UUID、user_id、title、created_at、updated_at。
- ChatMessage：UUID、conversation_id、role(user/system/assistant)、text、created_at、client_message_id；每会话的 client_message_id 唯一，避免重试重复消息。
- ChatAttachment：UUID、message_id、kind(reference/output)、mime_type、width、height、size_bytes、data（二进制）。本次小规模团队工程采用数据库二进制资源，随数据库备份且无需公开磁盘目录；以后可迁移对象存储。SQLite 与 PostgreSQL 共用 SQLAlchemy LargeBinary。
- GenerationJob：UUID、conversation_id、user_message_id、status_message_id、status(awaiting_service/queued/processing/succeeded/failed)、original_prompt、enhanced_prompt、error_message、created_at、updated_at。用户输入与优化结果分别保留。

上传每次最多 4 张，每张上传不超过 8 MiB，像素不超过 25MP，文字不超过 6000 字。后端读取受限字节并用 Pillow 解码，仅接受实际 PNG/JPEG/WebP，拒绝伪装、动画、损坏图和超大尺寸。重新编码、去除元数据并保存真实格式，不信任原始文件名/MIME。批次总上传上限 32MiB加表单开销，认证和 Origin 在读取大体积请求前检查，前端也做基础校验。

附件下载通过带 Cookie 的鉴权资源接口，按所属会话用户验证；不提供公开目录或客户端路径。删除会话级联删除消息、资源和任务，其他用户得到 404。历史消息按明确顺序呈现（递增序号/创建次序），不依赖随机 UUID 排序；会话列表分页，消息返回最近一页并支持加载更早记录。客户端分页不以本地缓存替代数据库。

## API

- GET/POST `/api/conversations`：分页列出/创建自己的会话。
- GET/DELETE `/api/conversations/{id}`：详情/删除自己的会话。
- GET `/api/conversations/{id}/messages`：按递增序号的历史页，返回 messages、next_before。
- POST `/api/conversations/{id}/messages`：multipart form：text、client_message_id、files[]，事务保存用户消息、参考图、状态消息与 awaiting_service 任务；相同幂等标识返回已保存的同一组结果。
- GET `/api/attachments/{id}`：鉴权二进制图片，正确 Content-Type 与 nosniff。
- GET `/api/generation/jobs/{id}`：自己的任务状态和结果消息引用，供后续任务查询。

消息响应包含 role、text、序号、附件元信息与鉴权 URL、关联任务状态。前端现有 JSON 客户端增加 FormData 支持，不为 FormData 手动设置 Content-Type。

## 提示词增强与生图接入

定义独立的类型契约和内部帮助函数：读取任务上下文（本人会话截至当前消息的文字与参考图），保存优化提示词与任务状态，发布真实生成结果（验证图片后持久化、追加 assistant 消息、标记 succeeded）。这些函数不是公网未鉴权回调；后台 worker/同学的适配器直接调用，事务不跨模型请求。

当前没有 HTTP 服务，因此不虚构请求端点、不生成演示图片、不输出冒充 AI 的回复。用户消息后展示 system 状态：“已保存，等待模型服务接入”。后续适配器调用接口契约可生成 queued/processing/failed/succeeded 状态；真实结果通过相同消息附件模型显示。前端对 queued/processing 任务定时刷新；awaiting_service 不持续轮询，可手动刷新；失败可在消息中查看并重新编辑发送。

模型 CLI 当前只接受 prompt，参考图是否可直接输入生图模型尚未确认。所有参考图仍保存并交给上下文接口；增强服务可先进行图片理解，最终模型适配器根据实际能力选择文字或图文输入。水印仍由同学后续模块添加，图片结果发布接口可接收水印处理后的 bytes。

## 验证与交付

后端测试：会话与图片所有权、跨用户读删隔离、分页顺序、文字/仅图片/混合发送、格式/大小/空消息校验、幂等重复与并发发送、原有用户数据迁移、内部上下文与真实结果发布。前端测试：登录即输入框、发消息与参考图预览/移除、发送失败保留草稿、切换历史、账号设置、真实结果渲染与过期登录。SQLite/PostgreSQL CI、构建/格式/审计、真实 HTTP 上传/刷新/下载/隔离联调；更新中文说明并推送 wzh，不合并 main。

一般实施选择（文件拆分、Pillow版本、消息序号实现、分页大小与样式细节）交由实施者，用户授权的功能边界以本文为准。
