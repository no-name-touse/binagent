import io
import warnings
from dataclasses import dataclass

from fastapi import HTTPException
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_OUTPUT_BYTES = 64 * 1024 * 1024
MAX_PIXELS = 25_000_000
MAX_IMAGES = 4
MAX_BODY_BYTES = 34 * 1024 * 1024


@dataclass(frozen=True)
class ValidatedImage:
    data: bytes
    mime_type: str
    width: int
    height: int


def validate_image(
    data: bytes, *, max_bytes: int = MAX_IMAGE_BYTES, preserve_verified_png: bool = False
) -> ValidatedImage:
    if len(data) > max_bytes:
        raise HTTPException(413, f"每张图片不能超过 {max_bytes // (1024 * 1024)} MB")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as source:
                if source.format not in {"PNG", "JPEG", "WEBP"} or getattr(
                    source, "is_animated", False
                ):
                    raise HTTPException(422, "仅支持静态 PNG、JPEG、WebP 图片")
                if source.width * source.height > MAX_PIXELS:
                    raise HTTPException(422, "图片不能超过 2500 万像素")
                source.load()
                if preserve_verified_png:
                    # Trusted watermark output must remain byte-identical after decode
                    # verification. Upload callers always use the normal stripping path.
                    if source.format != "PNG" or source.mode != "RGB" or source.getexif():
                        raise HTTPException(422, "水印结果必须为不含 EXIF 的 RGB PNG")
                    return ValidatedImage(data, "image/png", source.width, source.height)
                rotated = ImageOps.exif_transpose(source)
                # New pixels discard EXIF, comments and other source metadata.
                has_alpha = "A" in rotated.getbands() or "transparency" in rotated.info
                image = Image.new("RGBA" if has_alpha else "RGB", rotated.size)
                image.paste(rotated.convert(image.mode))
                output = io.BytesIO()
                image.save(output, format="PNG")
                if output.tell() > max_bytes:
                    raise HTTPException(413, "处理后的图片超过大小限制")
                return ValidatedImage(output.getvalue(), "image/png", image.width, image.height)
    except (
        UnidentifiedImageError,
        OSError,
        ValueError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ):
        raise HTTPException(422, "图片损坏或格式不受支持") from None
