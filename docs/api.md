# 账号 API 契约

对话列表和单条对话返回 `pinned`。`PATCH /api/conversations/{id}` 接受
`{"pinned":true}`（或 `false`），以及 `{"title":"新名称"}`，可在一次请求中同时设置。
只有对话所有者能修改；名称去掉首尾空白后需为 1–80 字符。置顶对话全局优先排序，
两组内部均按最近活动时间排列。手动命名后，首条消息也不会覆盖名称。

历史图片加载：附件 JSON 新增 `preview_url`，对话内展示使用该小预览图；`url` 仍然是
原始图片的打开/下载地址。预览 JPEG 最长边768px、最多256KiB；原图和水印不变。
`GET /attachments/{id}/preview` 与原图接口都校验登录及归属，支持 ETag 条件请求304，
响应为 `Cache-Control: private, no-cache, must-revalidate`，`Vary: Cookie`；每次复用
都重新鉴权，未登录401、非本人或已删除404。其余账号/历史JSON响应继续 `no-store`。

前缀 `/api`。JSON 编码 UTF-8。默认浏览器通过 Vite 同源代理访问后端，使用 HttpOnly Cookie，不把令牌写入 localStorage。API 使用实际数据库持久化数据。

## 请求与响应

| 方法 | 路径 | 请求 | 响应 |
| --- | --- | --- | --- |
| GET | `/health` | 无 | `200 {"status":"ok"}`；未迁移/数据库异常返回 503 |
| POST | `/auth/email-code` | `{"email":"123456@qq.com"}` | 未设密码账号的注册验证码；返回 `{message,retry_after_seconds:60}`。已有密码返回409“该邮箱已有账号，请使用密码登录”，不发送邮件 |
| POST | `/auth/login` | `{"email":"123456@qq.com","code":"123456"}` | 注册/旧账号补设密码：返回 `has_password:false` 和受限 Cookie |
| POST | `/auth/password/setup` | `{"password":"你的登录密码"}` + 受限 Cookie | 首次设置密码后返回 `has_password:true`；轮换 Cookie，撤销同账号所有旧会话 |
| POST | `/auth/password-login` | `{"email":"123456@qq.com","password":"你的登录密码"}` | 正常密码登录；不发送邮件，返回用户和 Cookie |
| POST | `/auth/password/reset-code` | `{"email":"123456@qq.com"}` | 已设密码账号收到专用找回验证码；返回 `{message,retry_after_seconds:60}`；未知/未完成注册账号返回404、不发邮件 |
| POST | `/auth/password/reset` | `{"email":"123456@qq.com","code":"123456","password":"用户设置的新密码"}` | 验证后重置密码，撤销全部旧会话，清除当前Cookie；返回 `{message:"密码已重置，请使用新密码登录"}`，不会自动登录 |
| GET | `/auth/me` | Cookie | 当前用户对象；未登录或过期返回 401 |
| PATCH | `/users/me` | `{"nickname":"小画家"}` + Cookie | 更新后的用户对象 |
| POST | `/auth/logout` | Cookie（可选） | `{"message":"已退出登录"}`；撤销当前令牌、清除 Cookie；可重复调用 |

用户对象示例（标识和时间仅供说明）：

```json
{
  "id": "bd853d56-8197-4f53-9915-de2c53b29613",
  "email": "123456@qq.com",
  "nickname": "小画家",
  "has_password": true,
  "created_at": "2026-11-16T08:00:00Z",
  "updated_at": "2026-11-16T08:10:00Z",
  "last_login_at": "2026-11-16T08:00:00Z"
}
```

时间为 UTC ISO 8601，由前端按用户时区显示。邮箱去除首尾空格并转小写，限制 `@qq.com`；昵称去除首尾空格，1–40 字符，不含控制字符。请求不接受额外字段，不能提交 `user_id` 修改其他人。

`has_password:false` 时只可读取 `/auth/me`、退出或首次设置密码，创作/资料接口返回403。密码为8–128字符，不自动去除空格；仅存 Argon2id 摘要，不在响应/验证错误中返回原文或摘要。已设置密码后注册OTP不再登录或覆盖密码；重复设置返回409。找回密码必须使用 `/auth/password/reset-code` 发出的独立验证码，原始注册验证码不能用于找回密码。

## Cookie 与来源

Cookie 名称默认 `binagent_session`，Path `/`，HttpOnly，SameSite=Lax，7 天有效；生产开启 Secure。数据库只存 SHA-256 摘要。退出会删除服务端当前会话，即使保留旧 Cookie 也无法使用。

POST/PATCH 等修改请求必须带 `Origin`，并精确匹配后端 `ALLOWED_ORIGINS`。缺失、不可信或 `null` 来源返回 403。命令行联调也应显式带这个头。跨域 CORS 默认关闭，推荐生产保持同源；不要直接把全网来源加入允许列表。

## 验证码与限流

- 安全随机 6 位数字，有效 300 秒，最多 5 次错误验证；成功后不可重用。
- 同邮箱成功发信至少间隔 60 秒；成功重发才使旧码失效；邮件失败保留旧码。
- 发送：邮箱最多 5 次/小时，来源 IP 最多 20 次/小时；失败投递也计入额度。
- 验证：邮箱最多 20 次/小时，IP 最多 60 次/小时；不存在的验证码也计数。
- 密码登录独立计数：邮箱20次/小时、IP60次/小时，成功及错误尝试均计数。错误或未知账号统一401“邮箱或密码错误”；未知账号也执行虚拟摘要校验。限流在昂贵校验前提交，Argon2 运算不占用数据库写锁。
- 重置验证码与注册验证码独立保存、使用不同HMAC用途；同样300秒/5次/60秒重发冷却。发送共用邮箱5次/IP20次每小时额度；验证独立使用邮箱20次/IP60次每小时额度。失效验证码不执行Argon2；密码计算后重新核验验证码和原密码状态，并发重置只能成功一次。邮件失败保留之前有效的重置验证码。
- 额度使用数据库中的一小时计数周期，从该邮箱/IP 首次请求起计；重启不清空。操作过于频繁返回 429 和 `Retry-After`。
- 当前客户端 IP 来自服务端请求连接；受信任反向代理配置见 README，不读取任意 `X-Forwarded-For`。

验证码和用户创建/密码修改操作通过事务串行处理同一邮箱，并发消费同一验证码只能成功一次。按产品要求，注册冲突/找回未注册账号的响应明确告知该邮箱当前是否已完成注册；这些请求同样计入发送额度。

## 错误

业务错误为 `{"detail":"中文提示"}`。参数格式错误采用 FastAPI 的 422 `detail` 列表，前端统一显示字段校验提示。

| 状态码 | 含义 |
| --- | --- |
| 400 | 验证码错误、过期、已使用或次数用尽 |
| 401 | 未登录、会话过期、被撤销或密码凭据不匹配 |
| 403 | 请求来源不受信任或尚未设置密码 |
| 404 | 找回密码邮箱不存在或尚未完成注册 |
| 409 | 账号已经设置密码 |
| 422 | 邮箱、密码、验证码、昵称或比例格式错误/额外请求字段 |
| 429 | 发送冷却或持久化限流 |
| 503 | 邮件服务不可用/数据库未就绪 |

本地 outbox 只写开发机器文件，接口不提供读取验证码的能力。真实邮件凭据与数据库密码不属于前端接口字段。

## 创作对话与参考图

以下接口都要求当前用户 Cookie；所有修改同样检查 Origin。其他用户的会话/图片/任务返回 404。会话 ID、消息 ID、附件 ID、任务 ID 均为服务端 UUID。

| 方法 | 路径（加 `/api`） | 请求/用途 |
| --- | --- | --- |
| GET | `/conversations?offset=0&limit=30` | 自己的最近会话，最多100条/页；`{items,next_offset}` |
| POST | `/conversations` | 新建，返回201和 `{id,title,created_at,updated_at}` |
| GET | `/conversations/{id}` | 读取自己会话的基本信息 |
| DELETE | `/conversations/{id}` | 级联删除消息、图片、任务；204 |
| GET | `/conversations/{id}/messages?limit=40&before=序号` | 最近/更早消息页（最多100）；结果按序号递增，返回 `{messages,next_before,next_after}` |
| GET | `/conversations/{id}/messages?limit=100&after=序号` | 从该序号之后向前补齐新增消息；沿 `next_after` 取至 null，不能同时传 before |
| POST | `/conversations/{id}/messages` | FormData：`text`、`client_message_id`（UUID）、`aspect_ratio`、可重复的 `files` 字段 |
| GET | `/attachments/{id}` | 鉴权图片二进制，当前保存为去元数据 PNG |
| GET | `/generation/jobs/{id}` | 任务状态、原始/增强提示词、错误和结果消息 ID |
| GET | `/generation/capabilities` | 当前模型、可用比例、参考图支持及限制说明 |

能力响应增加 `watermark_enabled`。图片附件响应增加 `watermark_id`（字符串或null）、
`watermark_verified`（布尔）及 `output_sha256`（最终下载文件SHA-256或null）。
只对已成功验证的水印图片显示true，旧图为null/false/null；接口仍需所属用户登录。

消息发送成功返回201：`{conversation,messages:[用户消息,系统状态消息]}`。相同会话下相同 `client_message_id` 重试返回200和同一组数据，不再次写消息/创建任务；**编辑内容后必须使用新 ID**。每条消息字段：`id/sequence/role/text/created_at/attachments/job`；role 为 user/system/assistant。附件包含 `id/kind/mime_type/width/height/size_bytes/url`，kind 为 reference/output。`url` 为带 Cookie 请求的相对 API 地址。

`aspect_ratio` 是单个字符串，仅支持 `1:1、16:9、9:16、4:3、3:4`，省略默认 `1:1`。文字字段不可重复，重复或文件形式的比例拒绝（解析上限可能返回400）。任务对象与历史中的 `job.aspect_ratio` 返回已保存比例；同一消息 ID 重试保留原比例，修改比例必须换新 ID。旧任务升级后默认为 `1:1`。

文字最多6000字符，空文字时必须有图。每次最多4图，每图8MiB/2500万像素；真实格式必须是静态PNG/JPEG/WebP。整个上传体限制34MiB（含multipart开销），文件超限413，图片无效422；错误的multipart本身可能返回400。上传前检查身份和来源，再受限读取正文，失败不部分写入消息。数据库并发锁保证一会话的序号和重复提交一致。

启用 H3 后新任务从 queued 开始，由独立 worker 调用本地 CLI，仅接受文字与 1:1；同账号最多三条未完成任务，超额返回429。前端对 queued/processing 定时刷新，成功显示 assistant 消息与完整4096×4096 PNG；failed 展示安全错误。禁用时任务从 awaiting_service 开始，仅保存内容。历史待接入任务不会自动执行。结果图片最多64 MiB，参考图上传仍限8 MiB。内部写状态/发布结果函数没有开放公网端点，见[模型接入说明](generation-integration.md)。

前端刷新以历史 GET 已确认的序号继续读取，直到 `next_after=null`，并单独更新已加载的未完成任务。POST 返回的消息不会直接推进同步序号，避免多标签页发送造成缺口。成功状态读取后再补读历史，确保同时发布的结果能显示出来。
# Image editing / resolution additions (2026-11-17)

`POST /api/conversations/{id}/messages` additionally accepts one `resolution`
form field: `1K`, `2K`, `4K` (default `4K`). Existing `aspect_ratio` options are
all enabled. Active generation accepts up to four reference uploads and requires
a text instruction. No client filesystem paths are accepted.

Job JSON adds `resolution`, `width`, `height`; the dimensions represent exact
output pixels. Capability JSON adds `resolutions` and `paused`; `reference_images`
is now true. A paused service saves work as queued and does not run inference.
Account pending limit and idempotency behavior remain in force.

Public `http://zzuabin.com` redirects to HTTPS before authentication. Mutations
with HTTP, absent, null or foreign Origin remain rejected. Do not add HTTP to
`ALLOWED_ORIGINS` to work around Secure-cookie failures.
