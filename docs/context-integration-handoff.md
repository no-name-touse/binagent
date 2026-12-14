# 生图 Agent 上下文接入与服务器交接

## 当前实现（0012 已精简为方案 B）

迁移 `0011` 引入 `generation_job_inputs` 固定底图与参考图顺序；迁移 `0012` 已移除 `generation_job_contexts` 表及 80% 预算历史摘要机制，统一收敛为：
- `chat_messages.analysis`：记录单轮意图与待追问草稿（自动继承追问轮上传的参考图）；
- `generation_jobs.requirements`：每个成图任务自带一份完整的原子需求快照（`create` 清零隔离，`edit` 从所选底图的产出任务快照继承）；
- `generation_job_inputs`：固定底图（`position=0, role='base'`）与参考图顺序。

下文保留 `0011` 阶段的历史设计记录供归档参考。

## 1. 当前状态和接入范围

- `backend/tools/context` 已实现按底图分支取历史、合并结构化约束、按预算组装提示词。工具需要调用方提供 `prompt_budget`，默认用 `len` 按字符计量，支持注入 tokenizer 计数。组装后的文字达到总预算的 **80%** 时，优先压缩旧历史，并尽量保留最近两轮原文。README 的 `500` 是调用示例。 [压缩工具](../backend/tools/context/__init__.py) · [调用示例](../backend/tools/context/README.md)
- 生成 worker 目前读取本轮原文和本轮上传图，调用现有提示词增强，再执行本地 `h3_engine generate`。存储层已有会话、原始消息、图片附件和生成任务，也记录了每个任务对应的输出消息。服务器合并时需要增加底图关系、输入快照、GPT 摘要和 worker 接入。 [worker](../backend/app/generation/worker.py) · [数据库模型](../backend/app/models.py) · [发布结果](../backend/app/chat/pipeline.py)

## 2. 在服务器上核实模型和预算

仓库示例指向 MiniMax H3 Image checkpoint `5f90473023975e6271b0ed1dd84c4e88e4bbc6d3`，接入文档记录 CLI revision `d1bffc12610453f815f56c2454c0b457c440e8e4`。这个 checkpoint 的 tokenizer 与文本编码器都配置为 **262,144**。MiniMax 云端 API 的 `prompt` 字段上限是 **32,000 Unicode 字符**，关闭云端增强时只使用约前 **4,096 tokens**。生图的可用文字预算需要从服务器正在运行的 CLI 和推理代码中确认。 [项目接入文档](generation-integration.md) · [Tokenizer 配置](https://huggingface.co/MiniMaxAI/MiniMax-H3-Image/blob/5f90473023975e6271b0ed1dd84c4e88e4bbc6d3/tokenizer/tokenizer_config.json) · [文本编码器配置](https://huggingface.co/MiniMaxAI/MiniMax-H3-Image/blob/5f90473023975e6271b0ed1dd84c4e88e4bbc6d3/text_encoder/config.json) · [MiniMax 云端 API 文档](https://platform.minimax.cn/docs/api-reference/image-generation-h3-generations)

在服务器上获取 worker 实际使用的三个路径 `H3_REPO`、`H3_PYTHON` 和 `H3_MODEL_DIR`。用服务配置中的对应值执行下面的只读检查。

```bash
: "${H3_REPO:?Set the effective H3_REPO}"
: "${H3_PYTHON:?Set the effective H3_PYTHON}"
: "${H3_MODEL_DIR:?Set the effective H3_MODEL_DIR}"

git -C "$H3_REPO" rev-parse HEAD
realpath "$H3_MODEL_DIR"
(cd "$H3_REPO" && "$H3_PYTHON" -m h3_engine generate --help)

"$H3_PYTHON" - "$H3_MODEL_DIR" <<'PY'
import json
import sys
from importlib.metadata import version, PackageNotFoundError
from pathlib import Path

root = Path(sys.argv[1])
for name in ("tokenizer/tokenizer_config.json", "text_encoder/config.json"):
    data = json.loads((root / name).read_text(encoding="utf-8"))
    config = data.get("text_config", data)
    length = config.get("model_max_length", config.get("max_position_embeddings"))
    print(name, length)
for name in ("vllm-omni", "vllm", "transformers"):
    try:
        print(name, version(name))
    except PackageNotFoundError:
        print(name, "package metadata unavailable")
PY

rg -n '4096|262144|max_length|max_seq_len|max_model_len|truncat|tokenizer' "$H3_REPO"
```

沿 `generate --prompt` 路径继续查实际加载的推理包，确认截断施加在单段提示词、完整文本还是文本与视觉 token 的合并序列上。用部署 tokenizer 对照计数，在测试环境用接近和超过限制的输入验证是否截断。优先记录预处理后的 token 长度或截断日志，分别覆盖纯文生图和带参考图的编辑。把 CLI commit、checkpoint、tokenizer、最终文字上限及参考图是否占用同一限制写入部署记录。

| 建议配置项 | 用途 | 取值依据 |
| --- | --- | --- |
| `H3_PROMPT_TOKEN_LIMIT` | 传给压缩工具的最终文字预算 | 本地 `h3_engine` 的有效文字上限，计入边界模板和实际部署保留量 |
| `CONTEXT_SUMMARY_MODEL` | 摘要使用的 GPT API 模型 ID | 服务器最终选用的模型和 API 提供方 |
| `CONTEXT_SUMMARY_INPUT_TOKEN_LIMIT` | 每次传给 GPT 的历史输入预算 | 所选 GPT 的实际窗口，扣除系统指令、输出和推理预算后配置。若支持，可以给摘要输入设 256K，前提是总窗口仍有余量 |

80% 以调用方传给工具的 H3 文字预算为分母。比如本地实测允许 4,096 tokens，且调用方采用该值作总预算，则组装前后按同一 tokenizer 计量，未压缩文本到 **3,277 tokens** 时触发。GPT 读入的历史量由自己的预算控制，摘要输出则受 H3 剩余预算约束。启用内容审核时，最终拼装还要满足审核的字符上限，当前默认且最高为 **2,000 字符**。 [审核配置](../backend/tools/content_moderation/content_moderation.py)

## 3. 数据库存储方案

上下文需要持久化。原文复用 `chat_messages`，图片及预览复用 `chat_attachments`，输出由 `generation_jobs.output_message_id` 关联。新增两张表，保存当时选择的图片、已确认的约束、压缩结果和实际送给模型的文字。通过 `output_attachment → output_message → producing_job → base_attachment` 回溯版本链。

### 表结构草案

以下 DDL 供实现 Alembic 迁移时参考。当前仓库迁移头为 `0009`，服务器合并后以 `alembic heads` 为准。迁移需要覆盖 PostgreSQL 和 SQLite。 [当前队列索引迁移](../backend/migrations/versions/0009_generation_queue_indexes.py) · [数据库事务](../backend/app/db.py)

```sql
CREATE TABLE generation_job_inputs (
    job_id VARCHAR(36) NOT NULL
        REFERENCES generation_jobs(id) ON DELETE CASCADE,
    position INTEGER NOT NULL CHECK (position >= 0 AND position < 4),
    attachment_id VARCHAR(36) NOT NULL
        REFERENCES chat_attachments(id) ON DELETE NO ACTION
        DEFERRABLE INITIALLY DEFERRED,
    role VARCHAR(16) NOT NULL CHECK (role IN ('base', 'reference')),
    PRIMARY KEY (job_id, position),
    UNIQUE (job_id, attachment_id),
    CHECK (role <> 'base' OR position = 0)
);

CREATE INDEX ix_generation_job_inputs_attachment
    ON generation_job_inputs (attachment_id);

CREATE INDEX ix_generation_jobs_output_message
    ON generation_jobs (output_message_id);

CREATE TABLE generation_job_contexts (
    job_id VARCHAR(36) PRIMARY KEY
        REFERENCES generation_jobs(id) ON DELETE CASCADE,
    policy_version INTEGER NOT NULL,
    constraint_updates JSON NOT NULL,
    history_message_ids JSON,
    summary_source_ids JSON,
    omitted_message_ids JSON,
    history_summary TEXT,
    summary_model_id VARCHAR(128),
    final_prompt TEXT,
    prompt_tokens INTEGER,
    prompt_token_budget INTEGER
);
```

- `generation_job_inputs` 固定模型图片顺序。编辑任务的底图占第 0 位，对应提示词里的第 1 张图。其余历史引用或新上传图按提交顺序排列，生成任务最多 4 张。待修改底图须是同一会话内已经发布的 `output` 附件。
- `generation_job_contexts` 每个启用上下文的新任务一行。提交时写规则版本和显式约束变更，例如 `[{"key":"sign","text":"招牌必须写「北站」"}]`。同键覆盖，`text: null` 清除。单轮要求保存在消息原文中，跨轮继承的约束由用户明确确认。当前任务的 `user_message_id` 可解析出发送时的消息序号上界。
- worker 写入摘要实际使用的来源、保留原文的来源及省略的来源 ID。`final_prompt` 保存通过文本审核并用于调用 H3 的最终字符串，`prompt_tokens` 和 `prompt_token_budget` 记录实际计量结果。现有 `enhanced_prompt` 用来记录增强阶段的文本。
- 使用已有的 `(conversation_id, client_message_id)` 幂等机制。新任务、输入附件 ID 和初始上下文在同一事务内写入。重复提交返回原任务，原任务的图片顺序和约束由首次提交确定。
- 提交与 worker 读取时都通过 `chat_attachments → chat_messages → conversations` 验证会话归属。只沿所选底图的父链加载来源消息，且消息序号必须早于本轮用户消息。旧输出可以选作底图，回溯到没有版本记录的旧任务时，将其视为链的起点并复用该任务原文。
- 删除会话时，现有任务级联删除两张新表中的对应记录。附件外键延迟到提交时检查，让同一次会话删除同时处理任务和附件。SQLite 和 PostgreSQL 都要验证这个删除路径。

## 4. 拼装和接入顺序

```mermaid
flowchart LR
    A[提交任务并固定底图与参考图] --> B[读取选中底图的版本链]
    B --> C[用现有增强器增强本轮指令]
    C --> D[拼接有效约束和相关历史]
    D --> E{文字预算使用率达到 80%}
    E -->|达到| F[调用 GPT 摘要较早的历史]
    E -->|低于| G[保留相关历史原文]
    F --> H[组装最终文字并计量审核]
    G --> H
    H --> I[向 H3 发送提示词和选中的原图]
```

1. **提交接口**在现有 multipart 表单增加可选的 `base_attachment_id`、`reference_order` 和 `constraint_updates`，同时更新表单字段白名单和上限。`reference_order` 用 JSON 数组统一表示历史附件和新上传图，元素使用 `{"attachment_id":"..."}` 或 `{"upload_index":0}`，上传序号从 0 开始。校验每个上传项正好出现一次，并拒绝重复引用。省略顺序时沿用 `files` 的提交顺序。服务层在验证图片归属和顺序后，把任务输入写成快照。前端可通过成图旁的「继续编辑」明确选择底图。 [提交接口](../backend/app/chat/routes.py) · [任务保存](../backend/app/chat/service.py) · [前端提交](../frontend/src/chat/ChatWorkspace.tsx)
2. **准备上下文**时用附件 ID 回查生成任务和原始用户消息，先查询元数据，再读取最终选中图片的字节。同一底图产生的两个版本各自继承其父链上的约束。旧任务沿用现有参考图读取逻辑。 [现有上下文接口](../backend/app/chat/pipeline.py) · [图片模型](../backend/app/models.py)
3. **增强与拼装**沿用现有增强器处理本轮指令。调用 `compress_context(instruction=enhanced_or_original, ...)`，把增强结果作为提示词主体，再由工具追加有效约束、最近编辑原文及适用的旧历史摘要。开启 GPT 摘要时，回调只发送需要压缩的旧文本和必要来源信息。将实际采用的摘要文本随结果返回或保留在调用层，和来源 ID 一起写入上下文记录。历史摘要标明仅供补充，以本轮明确修改和已确认的硬约束为准。 [压缩工具](../backend/tools/context/__init__.py) · [编辑增强](../backend/app/generation/edit_prompt.py)
4. **预算及审核**在最终文字拼好后重新计算 H3 token 数，审核开启时再检查字符上限并审核最终文本。摘要超预算或返回空文本时保留本轮指令、硬约束和能容纳的近期历史。GPT 调用失败可由回调返回 `None`，走同一降级流程。若保留项本身超限，按现有增强策略尝试原文或返回可理解的错误。短事务记录最终提示词与来源，模型与审核网络调用放在事务外。 [worker](../backend/app/generation/worker.py)
5. **生成与发布**把最终文字作为 `--prompt`，按快照顺序传 `--reference`。结果沿用现有发布路径，输出附件即成为下一轮可选底图。新建作品没有底图时，按本轮输入生成。 [H3 CLI 调用](../backend/app/generation/h3.py) · [结果发布](../backend/app/chat/pipeline.py)

示例。用户从雪夜版发出「只把天空改成日出」，增强结果写「以第 1 张参考图为底图，仅将天空改为日出」。硬约束保留「招牌文字为『北站』」。历史摘要可以写「沿用原街道构图，路面已改为积雪」。三段合并成一个 `--prompt`，雪夜原图以第 1 张参考图传入。

## 5. 上传后实施和验收

- [ ] 记录部署使用的 H3 CLI、权重、tokenizer、实际文字截断上限及有图与无图的实测结果。确认 GPT 模型 ID 和摘要输入预算。
- [ ] 按服务器实际分支确认迁移头。实现新表、会话归属校验、兼容旧任务的读取和事务内写入。在空库和已有会话数据的测试库验证升级、现有会话删除和回滚，再迁移业务库。
- [ ] 接入「继续编辑」、上下文加载、现有增强、GPT 摘要回调、最终拼装和审核。先用测试会话试跑，记录组装 token 数、80% 是否触发、摘要耗时以及 H3 延迟。
- [ ] 用同一原图派生雪夜版和赛博版，再回到较早的雪夜版只改天空。检查底图 ID、参考图顺序、「北站」文字约束、旧摘要来源和实际成图。补测 80% 边界、跨会话引用、重复提交、排队期间发布另一结果、旧任务、摘要失败及超预算。
- [ ] 准备可按部署配置关闭上下文接入的回退路径。恢复原有 worker 流程后继续从同一数据库读取原消息、附件和任务记录。
