# H3 生图接入

## 生图模式

网页在 Fast 可用时默认使用 NVFP4，支持纯文字生图和参考图编辑。正常模式使用原 BF16 推理。
两种模式共享同一队列，均支持原有比例与分辨率选项。上传参考图会保留用户选择的模式。
API 的消息表单可传入 `generation_mode=fast`，默认值为 `normal`，模式随任务持久化。
Fast 不可用时，API 会拒绝新请求或将已排队的 Fast 任务标记失败。

服务器需要启用 `H3_FAST_ENABLED`，配置支持 NVFP4 的 `H3_FAST_REPO`、
`H3_NVFP4_CHECKPOINT` 和 `H3_FAST_CUDA_HOME`。Fast 推理使用已有 H3 模型目录
内的编码器与 VAE，FlashInfer 缓存在生图工作目录下。生产环境使用 RTX 5090。

支持 JSONL `batch` 的模型引擎可启用 `H3_FAST_RESIDENT=true`。相同尺寸的 Fast
任务复用编码器和渲染器。空闲两分钟、完成 32 次调用、切换尺寸或使用正常模式时，
队列进程会释放这个会话。启用提示词增强时，Fast 与正常模式使用完全相同的本地官方
MiniMax-H3-Image-PE 扩写流程；常驻 Fast 会话会在本地 PE 启动前先释放 GPU 显存。

## 图生图提示词增强

启用 `PROMPT_PE_ENABLED=true` 并配置已有 `DEEPSEEK_API_KEY` 后，带参考图的请求走：
原图与原始编辑指令 → 官方编辑模板 + DeepSeek Flash → 原图与增强编辑提示词 → H3。
没有参考图的请求继续使用现有文生图增强流程。

`app/generation/edit_prompt.py` 复用已完成的 GEdit 对照实验方法，直接调用 DeepSeek
视觉接口，不启动本地 PE 权重，也不做原子需求拆解、few-shot 或自动修复。使用的
[官方模板](https://huggingface.co/MiniMaxAI/MiniMax-H3-Image-PE/blob/35603d4b63949afa12cb098227fffefedf081afa/prompt/edit/task_prompt.txt)
固定保存在同目录 `edit_task_prompt.txt`，SHA256 为
`c5695dbfc07a9e65555cef67d92467c613371cc2039b96f057022246a30a57b2`。

沿用当前消息的 1–4 张参考图及上传顺序、用户选定的比例和分辨率；不会自动读取
历史图片。DeepSeek 返回的目标比例必须与所选比例一致，增强提示词不得超过现有
12000 字符上限。生成任务的 `enhanced_prompt` 保存实际使用文本，继续经过已有
内容审核和水印流程。图生图增强失败会明确标记任务失败，不回退到原始指令。

## DeepSeek 意图路由与任务需求快照（可选）

启用 `INTENT_ANALYSIS_ENABLED=true` 后，提交消息会先调用 DeepSeek 判断 `create`、
`edit` 或 `chat`，返回 `ready` 或 `needs_clarification`，并在 `edit` 未显式点选底图时
从本会话已生成的图片中自动匹配 `target_base_id`。同一次调用还可提交原子需求的
`add`、`replace`、`remove` 更新。代码只接受枚举、基准需求中的已有 ID 和当前消息中的原文证据。

状态以只追加快照保存，`conversations` 表不维护可变会话状态：
- `chat_messages.analysis` 记录本轮意图结果；若处于 `needs_clarification`，暂存草稿需求与
  待继承的参考图附件 ID，下一轮补全时自动合并指令并继承参考图，换题时自动丢弃。
- `generation_jobs.requirements` 按任务保存生效的原子需求快照：`create` 从空列表开始，
  `edit` 从所选底图对应任务的 `requirements` 继承，支持任意历史分支回退而不串台。
- Worker 直接使用 `generation_jobs.requirements` 驱动本地官方 PE 和图生图编辑扩写（Fast 与正常模式提示词完全一致），
  不再在 `prompt_pe.py` 中重复调用 DeepSeek 提取原子问题，也不再回溯历史消息做摘要压缩。
- 分析服务失败最多重试 3 次，之后平滑回退到原有生图路径。

DeepSeek 临时连接错误、超时及 HTTP 408/409/429/5xx 自动重试；H3 生图不自动重发。
网页现有的上传、排队、图片历史与下载接口无需变化。
现有 20 题实验仅验证了单张参考图，不能据此宣称多图编辑具有相同提升。

## 历史图片预览

迁移0007增加独立 `chat_attachments.preview_data` 二进制列，原图字节、尺寸、哈希、
水印校验记录不变。新附件保存时同时制作最多768px/256KiB的JPEG预览；对话使用
`preview_url`，点击图片或下载仍取 `url` 原图。预览不用于图生图模型输入。

升级现有数据库后，在后端目录执行 `python -m app.cli backfill-previews` 补齐旧图片，
该命令逐张处理、逐张提交，重复执行只处理缺失项；不修改或删除原图。未补齐的历史
附件仍可以临时生成预览，GET不写库。批量回填期间避免在该CPU资源有限实例上同时
进行模型实验。API对预览和原图逐次鉴权、使用私有ETag重验证，不启用公网CDN缓存。

后端支持服务器本地的 `h3_engine generate`。它是 CLI，不需要额外开放模型 HTTP
端口：浏览器使用已有鉴权 API 提交文字，独立 worker 后台调用模型，结果写入
私有历史，前端每 2.5 秒查询并展示图片。

## 当前能力

- 启用 H3 后支持文生图和带参考图的编辑，可选五种比例及 1K、2K、4K，输出 PNG。
- 每条描述独立生成。提示词增强和 TrustMark 隐形水印由后台配置启用。
- 未启用时仍可保存文字、参考图和五种比例，任务为 `awaiting_service`。
  启用后不会自动执行历史请求，需要用户重新发送。
- `GET /api/generation/capabilities` 返回当前能力，需登录。前后端均限制输入，
  不支持的参数返回 422，不会静默忽略或保存半条消息。
- 每个账号最多三个 queued/processing 任务，跨会话计数；幂等重传不占新额度。

## 配置和启动（Linux）

在 backend 的 `.env` 中配置，工作目录必须位于数据盘：

```dotenv
GENERATION_ENABLED=true
H3_PYTHON=/root/vllm-omni-env/bin/python
H3_REPO=/root/autodl-tmp/minimax-h3-image-engine
H3_MODEL_DIR=/root/autodl-tmp/huggingface/hub/models--MiniMaxAI--MiniMax-H3-Image/snapshots/5f90473023975e6271b0ed1dd84c4e88e4bbc6d3
GENERATION_WORK_DIR=/root/autodl-tmp/binagent/shared/generation
GENERATION_TIMEOUT_SECONDS=1800
GENERATION_MAX_PENDING_PER_USER=3
```

重启 Web 后端，并在相同数据库配置下单独运行：

```sh
cd /opt/binagent/current/backend
/opt/binagent/venv/bin/python -m app.generation.worker
```

生产使用 supervisor 托管，配置 `stopasgroup=true`、`killasgroup=true`、
`stopwaitsecs=20`，日志写入数据盘并限制轮转体积。worker 对
`GENERATION_WORK_DIR/worker.lock` 获取 Linux 独占锁；多个 worker 必须共用此
目录。只有 GPU 没有其他计算进程时才认领任务；无法查询 GPU 时等待。
推理在数据库事务之外执行，一次仅处理一条。

命令以参数数组启动，无 shell；模型使用独立 Python 环境，Web 后端无需安装
Torch。TMPDIR/TMP/TEMP 指向每次任务的数据盘临时目录；进程输出只保留有界
内存缓冲，不写提示词或原始异常到日志。超时/关闭时终止整个推理进程组。
生成失败只展示安全错误，不自动重试消耗 GPU。重启将上次 processing 标为
中断失败，queued 保留；删除会话期间生成的结果会丢弃，不重新创建会话。

## 图片与扩展接口

### 隐形水印

`WATERMARK_ENABLED=true` 时，worker 在 H3 生成后调用
`backend/tools/image-postprocess/image_postprocess.py process`，只有水印嵌入、
回读提取及文件 SHA-256 全部验证成功才发布结果。失败不返回未加水印的原图。
这是不可见的 TrustMark Q/BCH_5 水印，暂不包含可见文字或 C2PA 签名。

使用独立 CPU 环境，目录必须在数据盘，Web venv 不安装 Torch：

```sh
/opt/binagent/venv/bin/python -m venv /opt/binagent/watermark-venv
TMPDIR=/opt/binagent/shared/tmp PIP_CACHE_DIR=/opt/binagent/shared/cache/pip-watermark \
  /opt/binagent/watermark-venv/bin/python -m pip install --index-url https://pypi.org/simple \
  -r /opt/binagent/current/backend/tools/image-postprocess/requirements.txt
/opt/binagent/watermark-venv/bin/python /opt/binagent/current/backend/tools/image-postprocess/image_postprocess.py prepare
```

工具 `prepare` 会校验固定的 Adobe 权重 SHA-256。生产预先准备权重，任务期间
不下载模型。配置 `WATERMARK_PYTHON=/opt/binagent/watermark-venv/bin/python`、
`WATERMARK_TIMEOUT_SECONDS=120`；`WATERMARK_TOOL` 默认定位当前发布版本内的工具。
更新数据库到0005，再重启 backend 和 generation。处理在 CPU 子进程中执行，
有超时/停止控制，临时文件与缓存沿用数据盘工作目录。单张启动额外加载 CPU 模型。

每个任务在认领时持久分配非零61位水印 ID，重试保留相同 ID。JSON 使用十进制
字符串避免 JavaScript 整数精度丢失。`chat_attachments` 返回 `watermark_id`、
`watermark_verified`、`output_sha256`；旧图默认 null/false/null，不回填、不改原图。
生成任务也保存预留的 watermark_id。没有新增表。

经过水印回读验证的 RGB PNG 经完整解码检查后**原样入库**，保留工具写入的
sRGB 配置；不再次编码，所以下载文件的 SHA-256 与验证文件完全一致。其他图片
仍使用原有元数据清理流程。前端只对验证成功的图片展示“隐形水印已验证”。

生成结果经 `publish_result` 解码验证，单图最多 64 MiB、2500 万像素；参考图
保持每张 8 MiB 的上传限制。普通 PNG 清除元数据并完整保留像素，存入数据库。
图片、任务和历史均检查所属账号，结果可以打开或下载；备份必须包含数据库。

后续可在 `backend/app/chat/pipeline.py` 的 `set_job_state` / `publish_result`
边界基础上扩展模型或后处理服务。水印处理已接在发布前。发布成功是幂等操作；
不要开放未鉴权成功回调，也不要在长时间模型调用期间持有数据库事务。
# Image editing and output settings (2026-11-17)

The connected CLI revision is `OrganeDog/minimax-h3-image-engine@d1bffc12610453f815f56c2454c0b457c440e8e4`.
New requests accept up to four reference images, processed in the order uploaded,
and require a text instruction when generation is enabled. Only this message's
references are passed; historical conversation images are not implicitly reused.
The worker writes sanitized private temporary PNGs and repeats `--reference` for
each one. It supplies explicit `--width` and `--height` without shell invocation.

`resolution` is one of `1K`, `2K`, `4K` (default). It specifies the long edge,
not the shortest side. All five existing ratios now work with the CLI:

| Aspect ratio | 1K | 2K | 4K |
| --- | --- | --- | --- |
| 1:1 | 1024×1024 | 2048×2048 | 4096×4096 |
| 16:9 | 1024×576 | 2048×1152 | 4096×2304 |
| 9:16 | 576×1024 | 1152×2048 | 2304×4096 |
| 4:3 | 1024×768 | 2048×1536 | 4096×3072 |
| 3:4 | 768×1024 | 1536×2048 | 3072×4096 |

The CLI keeps its normal internal minimum canvas behavior; `--native-size` is
not enabled. Output remains exactly the requested PNG dimensions. Both H3 and
watermark adapters check these dimensions; verified watermark output bytes are
stored without re-encoding. Prompt enhancement and implicit semantic history
remain future integrations. Earlier sections describe the initial integration.

`GENERATION_PAUSED=true` keeps new requests queued and returns `paused=true` in
capabilities with an explanation. No model subprocess is started. On GPU
restoration, set it to `false` and restart **both backend and generation**. Existing
queued requests then run serially when `nvidia-smi` confirms an idle GPU. Check
pending requests before resuming, since users may have submitted work while paused.
Restarting the instance may require `/opt/binagent/start.sh` to restore services.
