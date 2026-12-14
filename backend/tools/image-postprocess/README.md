# TrustMark 图片后处理

本地版接收单张 RGB 图片，使用 TrustMark Q / BCH_5 在 CPU 上嵌入水印，再保存为 PNG 或 JPEG。程序从磁盘回读编码后的文件并比对完整的 61 位载荷，成功后发布到输出路径，返回十进制字符串形式的水印 ID 和文件 SHA-256。

## 本地运行

在 Windows PowerShell 中进入本目录，使用 Python 3.12 和 `uv` 运行。这是后端的独立 Python 工具，当前可通过 CLI 运行。

```powershell
uv venv --python 3.12 .venv
$env:PYTHONUTF8 = "1"  # TrustMark 0.9.2 安装时读取 UTF-8 README
uv pip install --python .venv\Scripts\python.exe -r requirements.txt

.\.venv\Scripts\python.exe image_postprocess.py prepare
.\.venv\Scripts\python.exe image_postprocess.py process input.png
.\.venv\Scripts\python.exe image_postprocess.py process input.png output.jpg --jpeg-quality 95
.\.venv\Scripts\python.exe image_postprocess.py inspect input.watermarked.png
.\.venv\Scripts\python.exe -m unittest -v
```

`prepare` 从 Adobe 下载 Q 的编码、解码权重和配置到当前虚拟环境，以 [模块中固定的 SHA-256](image_postprocess.py) 校验文件。处理阶段使用本地权重，关闭移除模型和定位模型。模型初始化日志写入 stderr，命令结果以 JSON 写入 stdout。

默认输出 `input.watermarked.png`，JPEG 由输出扩展名选择。输出目录需已存在并支持硬链接，例如 NTFS。输入文件保持原样，已存在的输出路径会报错。输入限制为 100 MB 和 4000 万像素。处理应用 EXIF 方向并统一到 sRGB，拒绝透明图和多帧文件。

`inspect` 返回 `detected` 或 `no_watermark`。提取成功时返回水印 ID 和原始位串。C2PA 默认关闭，设置 `C2PA_ENABLED=true` 会明确报告缺少签名能力。

## 后端接入点

在每个顺序执行的 Worker 启动时构造一次 `ImagePostprocessor`。H3 单张生成结束后，由 Worker 提供可信原图路径和输出路径。每张图独立调用：

```python
from pathlib import Path

from image_postprocess import ImagePostprocessor

processor = ImagePostprocessor()
result = processor.process(Path("internal/original.png"), Path("staging/verified.png"))
```

本地 CLI 随机生成非零水印 ID，也支持通过 `--watermark-id` 指定 ID。将来接入数据库时，由业务层分配并持久化 ID，失败重试时传入同一个 `watermark_id`。这里的 `ready` 表示本地文件已经写入并验证。数据库、队列、远程存储和签名下载留到后端集成阶段。

## 本地实测

Windows、Python 3.12.15、CPU，使用 Adobe Q 权重。

- 4 项集成测试通过，覆盖 PNG 和 JPEG 回读、61 位载荷与前导零、EXIF 方向、透明图拒绝、输出路径保护、载荷不匹配时的回滚，以及 C2PA 未配置报错。
- 另用一张 4096 × 4096 的合成 RGB 图走完整 CLI，冷启动到 PNG 发布约 11.4 秒。独立运行 `inspect` 提取到相同 ID，输出文件 SHA-256 一致，原始图返回 `no_watermark`。
- H3 原图、20 张样本及变换评测、常驻性能和峰值内存、云存储尚未验证。
