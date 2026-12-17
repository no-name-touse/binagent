"""Local TrustMark postprocessing for a single image."""

import argparse
from contextlib import redirect_stdout
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import secrets
import sys
from tempfile import TemporaryDirectory
from urllib.request import urlopen

from PIL import Image, ImageCms, ImageOps
import trustmark.trustmark as trustmark


PAYLOAD_BITS = 61
MAX_FILE_BYTES = 100_000_000
MAX_PIXELS = 40_000_000
MODEL_SHA256 = {
    "trustmark_Q.yaml": "43f37103f92efa8bd6b1c5902bb537cc12a981dc699fca19d9bb7de8c62d03d9",
    "encoder_Q.ckpt": "dc382c3f6b4fd568b27d6fbb763d6ffc2d2587126d84afe9d5ee95b4c5d99826",
    "decoder_Q.ckpt": "e3d9cea5406a26590735719f8f15cb10802b11852ae69047eaf4cf17214df781",
}
MODEL_DIR = Path(trustmark.__file__).resolve().parent / "models"
SRGB = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))
FORMATS = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG"}


class WatermarkVerificationError(ValueError):
    """The saved image did not yield the expected payload."""


def file_hash(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def valid_model_file(path: Path) -> bool:
    return path.is_file() and file_hash(path) == MODEL_SHA256[path.name]


def prepare_weights() -> dict[str, str]:
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    for name in MODEL_SHA256:
        target = MODEL_DIR / name
        if valid_model_file(target):
            continue
        with TemporaryDirectory(dir=MODEL_DIR) as folder:
            candidate = Path(folder) / name
            with urlopen(trustmark.MODEL_REMOTE_HOST + name, timeout=60) as response:
                with candidate.open("wb") as file:
                    while chunk := response.read(1024 * 1024):
                        file.write(chunk)
            if not valid_model_file(candidate):
                raise ValueError(f"Adobe weight checksum mismatch: {name}")
            candidate.replace(target)
    return MODEL_SHA256.copy()


def open_rgb(path: Path, *, input_limits: bool = True) -> Image.Image:
    with path.open("rb") as file:
        if input_limits and os.fstat(file.fileno()).st_size > MAX_FILE_BYTES:
            raise ValueError(f"Image exceeds {MAX_FILE_BYTES} bytes")
        with Image.open(file) as image:
            if image.width * image.height > MAX_PIXELS:
                raise ValueError(f"Image exceeds {MAX_PIXELS} pixels")
            if getattr(image, "n_frames", 1) != 1:
                raise ValueError("Expected a single image frame")
            if "A" in image.getbands() or "transparency" in image.info:
                raise ValueError("Images with transparency are unsupported")
            if image.mode != "RGB":
                raise ValueError(f"Expected RGB input, got {image.mode}")
            oriented = ImageOps.exif_transpose(image)
            icc = oriented.info.get("icc_profile")
            if icc:
                return ImageCms.profileToProfile(oriented, BytesIO(icc), SRGB, outputMode="RGB")
            return oriented


class ImagePostprocessor:
    """Load once and reuse for sequential images on one worker."""

    def __init__(self, *, c2pa_enabled: bool = False):
        if c2pa_enabled:
            raise ValueError("C2PA is enabled but no signing provider is configured")
        for name in MODEL_SHA256:
            if not valid_model_file(MODEL_DIR / name):
                raise ValueError(f"Missing or invalid model file {name}. Run the prepare command.")
        self.model = trustmark.TrustMark(
            device="cpu",
            model_type="Q",
            encoding_type=trustmark.TrustMark.Encoding.BCH_5,
            loadRemover=False,
            loadBBoxDetector=False,
            verbose=False,
        )
        if self.model.schemaCapacity() != PAYLOAD_BITS:
            raise RuntimeError("Unexpected TrustMark payload capacity")

    def _decode(self, image: Image.Image) -> str | None:
        bits, present, schema = self.model.decode(image, MODE="binary")
        if present and schema == trustmark.TrustMark.Encoding.BCH_5 and len(bits) == PAYLOAD_BITS:
            return bits
        return None

    def inspect(self, path: Path) -> dict:
        with open_rgb(path, input_limits=False) as image:
            bits = self._decode(image)
        if bits is None:
            return {"status": "no_watermark"}
        return {"status": "detected", "watermark_id": str(int(bits, 2)), "payload_bits": bits}

    def process(
        self,
        source: Path,
        output: Path,
        *,
        watermark_id: int | None = None,
        jpeg_quality: int = 95,
    ) -> dict:
        image_format = FORMATS.get(output.suffix.lower())
        if image_format is None:
            raise ValueError("Output extension must be .png, .jpg or .jpeg")
        if not 1 <= jpeg_quality <= 100:
            raise ValueError("JPEG quality must be between 1 and 100")
        if watermark_id is None:
            while not watermark_id:
                watermark_id = secrets.randbits(PAYLOAD_BITS)
        if type(watermark_id) is not int or not 0 < watermark_id < 2**PAYLOAD_BITS:
            raise ValueError("Watermark ID must be a nonzero 61-bit integer")
        if output.exists():
            raise FileExistsError(f"Output already exists: {output}")
        payload = format(watermark_id, "061b")
        with TemporaryDirectory(dir=output.parent) as folder:
            candidate = Path(folder) / output.name
            options = {"quality": jpeg_quality} if image_format == "JPEG" else {}
            with open_rgb(source) as image:
                width, height = image.size
                with self.model.encode(image, payload, MODE="binary", WM_STRENGTH=1.0) as marked:
                    marked.save(candidate, image_format, icc_profile=SRGB.tobytes(), **options)
            with open_rgb(candidate, input_limits=False) as reopened:
                if reopened.size != (width, height) or self._decode(reopened) != payload:
                    raise WatermarkVerificationError("Saved image failed watermark verification")
            digest = file_hash(candidate)
            # Publish the verified bytes atomically and refuse to overwrite any existing path.
            os.link(candidate, output)
        return {
            "status": "ready",
            "watermark_id": str(watermark_id),
            "watermark_verified": True,
            "format": image_format.lower(),
            "width": width,
            "height": height,
            "output": str(output),
            "output_sha256": digest,
            "c2pa_status": "disabled",
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("prepare", help="Download and check the Adobe Q model files")
    process = commands.add_parser("process", help="Embed, save and verify a watermark")
    process.add_argument("input", type=Path)
    process.add_argument("output", type=Path, nargs="?")
    process.add_argument("--watermark-id", type=int)
    process.add_argument("--jpeg-quality", type=int, default=95)
    inspect = commands.add_parser("inspect", help="Read a TrustMark Q + BCH_5 watermark")
    inspect.add_argument("input", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "prepare":
            result = {"model_sha256": prepare_weights()}
        else:
            c2pa = os.environ.get("C2PA_ENABLED", "false").strip().lower()
            if c2pa not in ("true", "false"):
                raise ValueError("C2PA_ENABLED must be true or false")
            with redirect_stdout(sys.stderr):
                processor = ImagePostprocessor(c2pa_enabled=c2pa == "true")
            if args.command == "inspect":
                result = processor.inspect(args.input)
            else:
                output = args.output or args.input.with_name(f"{args.input.stem}.watermarked.png")
                result = processor.process(
                    args.input, output, watermark_id=args.watermark_id, jpeg_quality=args.jpeg_quality
                )
    except (OSError, ValueError, RuntimeError, Image.DecompressionBombError, ImageCms.PyCMSError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
