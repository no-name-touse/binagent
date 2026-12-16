# BinAgent · 灵感画室

**[Java 21 + Spring Boot 3 后端版本](binagent-java/README.md)**　[Windows 联调与排位查询压测](binagent-java/docs/windows-qa.md)　原版 Python 后端和 React 前端保留在本目录。

三人协作的生图 Agent 工程。**邮箱验证注册并设置密码，之后使用密码登录；支持创作对话、图片历史和用户资料**。独立后台 worker 调用服务器 MiniMax H3 CLI，文字提交后排队生成，图片自动返回对话。H3 支持文生图和参考图编辑，可选 1K、2K、4K 和五种画面比例。后台可启用提示词增强、内容审核和 TrustMark 隐形水印。[配置说明](docs/generation-integration.md)。本地默认关闭生图和水印，可保存请求并显示“等待模型服务接入”。

技术栈：React 19 + TypeScript + Vite；FastAPI + SQLAlchemy 2 + Alembic；SQLite / PostgreSQL。需要 **Node.js 24、Python 3.12 或 3.13**。本地运行不需要 GPU、模型权重或 Docker。

## 快速开始（Windows PowerShell）

```powershell
git clone -b wzh https://github.com/OrganeDog/binagent.git
cd binagent/backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[dev]'
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:create_app --factory --reload --host 127.0.0.1 --port 8000 --no-proxy-headers
```

第二个终端，从仓库根目录运行：

```powershell
cd frontend
npm ci
npm run dev
```

打开网站。已有密码直接输入 QQ 邮箱和密码登录；首次使用选择“注册 / 首次设置密码”，输入 QQ 邮箱并获取验证码。**默认是本地开发邮件模式，不会真实投递**；在后端终端的另一个窗口查看最新邮件：

```powershell
# 在 backend 目录执行，输出包含开发验证码，仅供你本地查看
Get-ChildItem .local/outbox/*.json | Sort-Object LastWriteTime -Descending | Select-Object -First 1 | Get-Content
```

验证邮件里的 6 位验证码后，设置并确认登录密码，然后进入对话页。以后登录不发送邮件；重复注册会提示已有账号并切换到密码登录。忘记密码可点击“忘记密码？”，通过注册邮箱收到的专用验证码设置并确认新密码；重置会撤销全部旧登录，保留资料、对话和图片。升级前的未设密码用户首次打开会补设密码，原资料和历史保留。密码仅保存 Argon2id 摘要，内部校验为8–128字符，前端不会代用户生成密码。

可新建/切换/删除历史会话，发送文字与参考图；图片可预览、移除，支持仅图片发送。输入框旁可选 `1:1、16:9、9:16、4:3、3:4`，比例随任务保存并传入后续模型适配器；实际像素尺寸由模型能力决定。Enter 发送、Shift+Enter 换行；账号资料在侧栏“账号设置”。用户数据、会话与图片保存在 `backend/.local/binagent.db`，重启服务后保留。验证码和会话令牌仅保存摘要。`.local/` 和 `.env` 均已被 Git 忽略。

每条消息最多 6000 字、4 张参考图；每张不超过 8 MB/2500 万像素，支持静态 PNG/JPEG/WebP。后端验证真实图片内容并去除元数据，图片接口需要当前用户登录态。小规模开发暂用数据库存图片，后续可替换对象存储，备份时请包含数据库资源。

macOS / Linux 对应使用 `python3 -m venv .venv`、`.venv/bin/python`、`cp .env.example .env`。其他命令相同；查看开发邮件用 `ls -t .local/outbox/*.json`，再读取最新文件。

## 接通真实 QQ 邮箱验证码

在**发件 QQ 邮箱**设置中启用 SMTP，获取 SMTP 授权码。在 `backend/.env` 填写：

```dotenv
MAIL_MODE=smtp
SMTP_HOST=smtp.qq.com
SMTP_PORT=465
SMTP_SECURITY=ssl
SMTP_USERNAME=你的发件邮箱@qq.com
SMTP_PASSWORD=SMTP授权码
SMTP_SENDER=你的发件邮箱@qq.com
SMTP_SENDER_NAME=BinAgent
```

重启后端，然后通过页面请求验证码。这里用的是 **SMTP 授权码，不是 QQ 账号密码**。收件地址目前只接受 `@qq.com`；发件服务也可以换成其他支持 SSL 或 STARTTLS 的 SMTP 服务。未提供真实 SMTP 凭据前，开发验证只证明本地邮件链路，不代表真实收件已验证。

`SMTP_SENDER_NAME` 控制收件箱显示的名称（默认 BinAgent），`SMTP_SENDER` 仍需使用与 SMTP 账号匹配的真实发件邮箱。以163邮箱发送时，修改显示名称不隐藏邮件详情中的163地址；使用 `noreply@你的域名` 需要另外接入支持域名验证的邮件服务。注册邮件与重置密码邮件使用不同主题和独立验证码。

## 数据库与迁移

默认 SQLite 适合个人开发。三人各用自己的本地数据库，通过 Git 同步迁移文件，避免分享 SQLite 文件。

要使用 PostgreSQL，可自行提供实例，或安装 Docker 后从仓库根目录运行：

```powershell
# 先修改 backend/.env 中 POSTGRES_PASSWORD
docker compose --env-file backend/.env up -d db
```

将后端环境变量改为匹配的连接串，然后重新运行迁移：

```dotenv
DATABASE_URL=postgresql+psycopg://binagent:你的数据库密码@127.0.0.1:5432/binagent
```

密码中的特殊字符需 URL 编码。切换数据库会使用独立数据，不会自动搬迁原 SQLite 账号。

```powershell
# backend 目录
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic revision --autogenerate -m "add your module"
# 检查生成的迁移，再 upgrade。不要用 create_all 替代迁移。
.\.venv\Scripts\python.exe -m app.cli cleanup
```

生产环境每日定时执行 `cleanup` 清理过期会话、验证码及限流记录。开发 outbox 中的邮件请自行定期删除，避免明文验证码长期留存。

## 接口与协作

- 自动交互文档：[http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)。修改接口需在请求头填写受信任的 `Origin`；直接从该地址操作时，先在 `ALLOWED_ORIGINS` 增加 `http://127.0.0.1:8000`。
- [接口契约](docs/api.md)：请求、响应、错误、Cookie 和限流规则。
- [团队接入指南](docs/collaboration.md)：目录边界、用户身份依赖、迁移协作和模型 API 对接清单。
- [验证记录](docs/verification.md)：本地测试、真实 HTTP 联调、PostgreSQL CI 和验证边界。
- [已确认设计](docs/superpowers/specs/2026-11-16-auth-foundation-design.md)。

```text
frontend/src/chat/    对话首页、输入框、会话/结果展示和账号设置
frontend/src/         登录页面、客户端和 UI 测试
backend/app/         配置、鉴权、邮件、用户资料、数据库模型
backend/app/chat/    会话/图片 API、图片验证、模型接入契约
backend/migrations/  Alembic 迁移（必须提交）
backend/tests/       SQLite / PostgreSQL 共用集成测试
docs/                接口及团队协作约定
```

模型仓库 [minimax-h3-image-engine](https://github.com/OrganeDog/minimax-h3-image-engine) 提供 `generate / encode / render` 命令。本工程使用独立 worker 的子进程调用 `generate`，Web 后端不加载推理模块；启用提示词增强后，文生图和参考图编辑分别走各自的增强流程。内部 `load_context / set_job_state / publish_result` 提供读取上下文、更新任务和发布真实图片的边界，见[模型接入说明](docs/generation-integration.md)。

## 检查

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check app tests
.\.venv\Scripts\python.exe -m ruff format --check app tests migrations
# 8000 端口空闲时，可运行真实 HTTP 登录/持久化/重启/退出冒烟测试。
.\.venv\Scripts\python.exe scripts/smoke_http.py
cd ../frontend
npm test -- --run
npm run build
npm run format:check
```

CI 同时对 SQLite 和 PostgreSQL 17 执行后端测试及迁移升级/回滚，并检查前端测试、构建和依赖审计。PostgreSQL 测试必须使用**可清空的专用测试数据库**：设置 `TEST_DATABASE_URL` 后，测试会回滚并重建其中的表，不能指向业务数据库。

## 部署约定

生产环境必须设置 `ENVIRONMENT=production`、至少 32 字符的随机 `SECRET_KEY`、真实 SMTP 配置和明确的 HTTPS `ALLOWED_ORIGINS`，保留 `COOKIE_SECURE=true`。生成密钥可用 `python -c "import secrets; print(secrets.token_urlsafe(48))"`，将结果仅写入服务器环境变量。生产模式会拒绝缺少这些配置的启动。

`npm run build` 产物在 `frontend/dist/`。由 Nginx 等反向代理提供静态文件，把同一站点 `/api/` 转发到后端；前端使用相对地址，不需要把密钥或后端地址打入浏览器。启用 HTTPS，SPA 路由回退到 `index.html`。

默认使用 `--no-proxy-headers`，忽略客户端伪造的转发 IP。生产如果位于受信任反向代理后，可使用 `--proxy-headers --forwarded-allow-ips=127.0.0.1`，同时限制后端仅代理可达，并确保代理重写 `X-Forwarded-For`。否则所有请求可能共享代理 IP 的发送配额。禁止使用任意来源的转发头作为限流依据。

当前项目是基础版本，不包含服务器发布、实际模型接入和生产数据库运维。不要将开发服务或 outbox 文件目录直接公开。
