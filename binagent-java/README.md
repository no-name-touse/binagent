# BinAgent (Java + Python 双后端架构版)

将原全栈 Python/FastAPI 版 BinAgent 重构为 **Spring Boot 3 (Java 21) 业务后端 + Python GPU Worker** 双后端架构，迁入 React 前端并接入任务 SSE与 PostgreSQL 队列性能优势，同时引入高并发工程组件（Redis Lua、Transactional Outbox + RabbitMQ、MinIO、SSE）。

---

## 一、目录结构与低耦合设计

```text
binagent-java/
├── frontend/                     # React 19 + TypeScript + Vite
├── compose.yaml                  # PostgreSQL 17 + Redis 7 + RabbitMQ 3 + MinIO
├── backend-java/                 # Spring Boot 3 + MyBatis-Plus + Flyway 业务后端
│   ├── pom.xml
│   └── src/main/
│       ├── resources/
│       │   ├── application.yml
│       │   ├── db/migration/     # V1 10张业务表+Outbox表, V2 队列条件部分索引
│       │   └── mapper/           # ChatJobMapper.xml（部分索引字面量谓词查询）
│       └── java/com/binagent/
│           ├── config/           # 属性配置、SecurityFilterChain、RabbitMQ、MyBatis-Plus
│           ├── common/           # 统一异常、CryptoUtils(Argon2id/HMAC)、Redis Lua 限流
│           ├── auth/             # 无状态 HttpOnly Cookie 鉴权、注册/登录/重置密码
│           ├── storage/          # AttachmentStorage 抽象（DB BYTEA / MinIO 可插拔）
│           ├── moderation/       # TextModerator 审核接口（默认仅检查空字符，未接入审核服务）
│           ├── intent/           # DeepSeek 意图路由 + 原子需求快照归并引擎
│           ├── chat/             # 会话、幂等防重、配额行锁、排位查询、图像预处理
│           ├── mq/               # Transactional Outbox 发布器 + SSE 实时推送中心
│           └── health/           # DB + Redis 就绪检查
└── worker-python/                # RabbitMQ 桥接、app/ 推理适配与 tools/ 工具
    ├── generation_runtime.py  # 持有 Linux 单例锁，返回实际领取的任务 ID
    └── mq_worker.py
```

**低耦合体现在哪？**
1. **存储解耦**（`AttachmentStorage`）：通过 `@ConditionalOnProperty("binagent.minio.enabled")` 在 PostgreSQL `BYTEA` 和 MinIO 对象存储之间无缝切换，业务层 `ChatService` 不感知底层存储介质。
2. **异步通知解耦**（`OutboxPublisher` + `JobSseRegistry`）：`ChatService` 只管在事务内写 `outbox_events`，不直接耦合 RabbitMQ 发送与异常重试逻辑。
3. **推理完全隔离**（`worker-python/mq_worker.py`）：Java 端不碰任何 PyTorch/GPU 依赖；Python 端专注消费任务、管理 GPU 独占锁、MiniMax H3 推理和 TrustMark 水印回读校验。

---

## 二、简历要点与代码 1:1 映射（面试可解释性速查）

| 简历描述 | 对应代码位置 | 核心设计细节 |
| :--- | :--- | :--- |
| **Spring Boot + Python 双后端解耦架构** | `backend-java/` + `worker-python/mq_worker.py` | Java 负责鉴权、限流、意图路由与状态机；Python Worker 消费 RabbitMQ 并执行 GPU 推理，Web 副本不持 GPU 资源。 |
| **账号级并发配额限流 & Redis 限流** | `RateLimiterService.java` + `ChatService.saveGenerationTurn` | 入口走 Redis Lua 原子固定窗口限流；入队事务内先对 `users` 行 `SELECT ... FOR UPDATE` 串行化同一账号跨对话并发，再统计 `queued/processing` 上限。 |
| **幂等防重** | `V1__init_schema.sql` (`uq_message_client_id`) + `ChatController` + `ChatService.existingTurnInTx` | 前端传固定 `client_message_id`；外部审核/LLM 前先只读判重，事务内锁 `conversations` 行二次判重，DB 唯一约束兜底。 |
| **PostgreSQL 部分索引调优 & 防 Generic Plan 失效** | `V2__queue_partial_indexes.sql` + `ChatJobMapper.xml` | 针对 `queued`/`processing` 建部分索引；XML 内使用字面量 `status = 'queued'` 规避 `pgjdbc` `prepareThreshold=5` 切换 Generic Plan 后索引失效。 |
| **Transactional Outbox + RabbitMQ 可靠投递** | `ChatService` + `OutboxPublisher.java` + `RabbitMqConfig.java` | 任务与 `outbox_events` 同事务落库，每 250 ms 调度一次，每批最多 50 条。逐条以独立事务和 FOR UPDATE SKIP LOCKED 领取，确认 ACK 且未退回后标记 SENT。允许重复通知。 |
| **SSE 实时推送** | `ChatController.streamJobEvents` + `JobSseRegistry.java` | 客户端订阅 `/api/generation/jobs/{id}/events`，Worker 完成后经 `binagent.generation.events` 队列通知 Java `SseEmitter` 实时推送。 |
| **意图路由与防分支串台快照** | `DeepSeekIntentClient.java` + `RequirementEngine.java` | 外部调用 DeepSeek（严格在事务外），校验变更的 `evidence` 必须逐字出现在用户输入中，按图片版本保存不可变 `requirements` 快照。 |
| **私有图片安全缓存与存储抽象** | `AuthSessionFilter.java` + `ChatController.serveAttachment` + `storage/` | HttpOnly Cookie 鉴权无缝兼容浏览器原生 `<img>` 请求，结合 `ETag` / `304 Not Modified` 与去 EXIF 缩略图。 |

---

## 三、无 Docker 测试

在项目根目录执行。Java 需要 JDK 21、Maven 3.9，首次运行需要下载依赖。Python 模拟测试只使用标准库。

```sh
mvn -f backend-java/pom.xml test
python -B -m unittest discover -s worker-python -v
```

Java 覆盖 Spring 上下文、Mapper XML 注册、附件动态 SQL 展开、模拟确认与退回。Python 使用模拟通道验证乱序、失败、空领取、重放、发布异常。测试不启动数据库、消息代理或 GPU，不包含端到端压测。

## 四、本地联调条件

- 自备 PostgreSQL、Redis、RabbitMQ。先在测试库上配置 Java 数据源，运行 `mvn -f backend-java/pom.xml spring-boot:run`。Flyway 仅用于新库，不要直接对旧 Alembic 生产库执行。MinIO 默认关闭。
- 前端在 frontend 目录执行 npm ci 和 npm run dev，打开 http://127.0.0.1:5173 。Vite 将 /api 代理到 Java 默认端口 8000。生产部署需同源反代 /api，关闭 SSE 响应缓冲。npm run build 生成 dist，npm test -- --run 执行回归测试。
- 前端订阅 /api/generation/jobs/{id}/events 的 job 事件，终态触发任务和历史刷新。连接正常时每 15 秒更新排位，连接失败、浏览器不支持或活跃任务超过 3 个时每 2.5 秒轮询。
- Worker 使用 Linux 和 Python 3.12，在独立环境执行 pip install -r worker-python/requirements.txt。默认加载本目录的 app 和 tools，无需原项目。设置 DATABASE_URL（postgresql+psycopg 连接 Java 同一库）、RABBITMQ_URL、GENERATION_ENABLED=true、H3_PYTHON、H3_REPO、H3_MODEL_DIR，并按 app/config.py 配置独立水印环境和绝对路径。启动 python worker-python/mq_worker.py。H3 模型和 GPU 运行环境需另备。附件使用默认数据库存储。
- Worker 自带文生图和编辑 PE，默认关闭。配置 PROMPT_PE_ENABLED=true 后重启 Worker。PE_ROOT 指向包含 models/MiniMax-H3-Image-PE、.venv-pe 和 tools/cuda13-python 的 Linux 环境，权重 revision 需匹配 prompt_pe.py 中的 REVISION。已有需求快照直接用于扩写，缺少快照时通过 DEEPSEEK_API_KEY 调用 DeepSeek 提取约束。文生图增强失败可回退。
- 带参考图的编辑通过 DEEPSEEK_API_KEY 将参考图和指令发送至 DeepSeek，使用随附的[官方编辑模板](https://huggingface.co/MiniMaxAI/MiniMax-H3-Image-PE/blob/35603d4b63949afa12cb098227fffefedf081afa/prompt/edit/task_prompt.txt)，增强失败时任务报错。密钥仅通过环境配置。模型权重、DSPy 和离线评测未包含。BINAGENT_PY_BACKEND 仅用于显式切换外部 Python 后端。
- 单 Worker 独占工作目录。MQ 消息用于唤醒，实际按数据库 FIFO 领取，空闲每 3 秒检查一次。事件只取数据库终态，重复通知按任务 ID 合并。SSE 断线应重新查询状态。发布确认与数据库提交之间仍可能发生重投。Java 发布阶段单行锁会持有到确认或超时。
- 尚需联调真实中间件、MinIO 与原 Worker 的附件互通、真实模型和前端。不要将原 Python 压测数字作为 Java 版本成绩。
