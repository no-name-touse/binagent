import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image
from app.generation import edit_prompt, prompt_pe


class PromptTest(unittest.TestCase):
    def test_reuse_snapshot(self):
        def run(args, **kwargs):
            self.assertEqual(prompt_pe._parse_cli(args[5:]), ["two cats"])
            return '{"caption":"two cats on grass"}'

        with tempfile.TemporaryDirectory() as tmp, patch.object(prompt_pe, "run_process", run):
            settings = SimpleNamespace(deepseek_api_key="", generation_work_dir=Path(tmp), pe_root=tmp)
            result = prompt_pe.enhance(settings, "cats", None, requirements=("two cats",))
            self.assertEqual(result, "two cats on grass")

    def test_reference_and_constraints(self):
        data = io.BytesIO()
        Image.new("RGB", (6, 4)).save(data, "PNG")
        parts = edit_prompt.build_content("blue", [data.getvalue()], "1:1", requirements=["keep sky"])
        self.assertTrue(parts[0]["text"].strip())
        self.assertIn("3:2", parts[2]["text"])
        self.assertTrue(parts[3]["image_url"]["url"].startswith("data:image/png;base64,"))
        self.assertIn("keep sky", parts[-1]["text"])

    def test_missing_key_without_snapshot(self):
        with self.assertRaises(prompt_pe.GenerationFailure):
            prompt_pe.enhance(SimpleNamespace(deepseek_api_key=""), "cats", None)
