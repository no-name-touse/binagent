import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

from image_postprocess import ImagePostprocessor, WatermarkVerificationError


class LocalPostprocessTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.processor = ImagePostprocessor()

    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.directory = Path(folder)
        self.source = self.directory / "original.png"
        with Image.effect_mandelbrot((640, 512), (-2, -1.2, 0.7, 1.2), 100).convert("RGB") as image:
            ImageDraw.Draw(image).rectangle((460, 390, 600, 460), fill=(60, 125, 190))
            exif = image.getexif()
            exif[274] = 6
            image.save(self.source, exif=exif)

    def test_verify_png_and_jpeg_including_leading_zeroes(self):
        original = self.source.read_bytes()
        for suffix in ("png", "jpg"):
            with self.subTest(format=suffix):
                output = self.directory / f"verified.{suffix}"
                result = self.processor.process(self.source, output, watermark_id=42)
                self.assertEqual(result["status"], "ready")
                self.assertTrue(result["watermark_verified"])
                self.assertEqual(result["watermark_id"], "42")
                self.assertEqual((result["width"], result["height"]), (512, 640))
                self.assertEqual(result["output_sha256"], hashlib.sha256(output.read_bytes()).hexdigest())
                detected = self.processor.inspect(output)
                self.assertEqual(detected["payload_bits"], format(42, "061b"))
                with self.assertRaises(FileExistsError):
                    self.processor.process(self.source, output)
        self.assertEqual(self.source.read_bytes(), original)

    def test_wrong_decoded_payload_is_not_published(self):
        output = self.directory / "failed.png"
        with patch.object(self.processor, "_decode", return_value=format(43, "061b")):
            with self.assertRaises(WatermarkVerificationError):
                self.processor.process(self.source, output, watermark_id=42)
        self.assertEqual(list(self.directory.iterdir()), [self.source])

    def test_reject_transparency(self):
        with Image.new("RGBA", (128, 128)) as image:
            image.save(self.source)
        output = self.directory / "failed.png"
        with self.assertRaisesRegex(ValueError, "transparency"):
            self.processor.process(self.source, output)
        self.assertFalse(output.exists())

    def test_c2pa_requires_a_signing_provider(self):
        with self.assertRaisesRegex(ValueError, "no signing provider"):
            ImagePostprocessor(c2pa_enabled=True)
