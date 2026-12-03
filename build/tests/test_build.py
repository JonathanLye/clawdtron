import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import ASSETS, BUILD, font_path  # noqa: E402

FONT = font_path()


class TestBuildAtlas(unittest.TestCase):
    @unittest.skipIf(FONT is None, "no font: set CLAWDTRON_FONT or put a TTF at assets/font.ttf")
    def test_build_generates_atlas_schedule_and_ascii_shader(self):
        script = BUILD / "build_atlas.py"
        self.assertTrue(script.exists(), "build_atlas.py missing")
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            stub_tpl = out_dir / "stub.hlsl"
            stub_tpl.write_text("// stub\n//@@GENERATED@@\n// end\n", encoding="ascii")
            proc = subprocess.run(
                [sys.executable, str(script), str(ASSETS), str(out_dir), "--template", str(stub_tpl), "--font", str(FONT)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            png_path = out_dir / "clawdtron-atlas.png"
            hlsl_path = out_dir / "clawdtron.hlsl"
            sched_path = out_dir / "clawdtron-schedule.json"
            self.assertTrue(png_path.exists())
            self.assertTrue(hlsl_path.exists())
            self.assertTrue(sched_path.exists())

            with Image.open(png_path) as im:
                self.assertLessEqual(im.width, 4096)
                self.assertLessEqual(im.height, 4096)

            hlsl = hlsl_path.read_text(encoding="ascii")
            for tok in (
                "ATLAS_W",
                "ATLAS_H",
                "PEBBLE_X",
                "PEBBLE_Y",
                "PEBBLE_SZ",
                "BADGE_X",
                "BADGE_Y",
                "BADGE_W",
                "BADGE_H",
                "LOUVER_X",
                "LOUVER_Y",
                "LOUVER_W",
                "LOUVER_H",
                "CTRL_X",
                "CTRL_Y",
                "CTRL_W",
                "CTRL_H",
                "LED_ACT_DX",
                "LED_ACT_DY",
                "LED_PWR_DX",
                "LED_PWR_DY",
                "STICKER_X0",
                "STICKER_Y0",
                "CLAWD_STATES 10",
            ):
                self.assertIn(tok, hlsl, f"missing token {tok}")

            sched = json.loads(sched_path.read_text(encoding="ascii"))
            self.assertEqual(len(sched["states"]), 10)
            self.assertEqual(len(sched["segments"]), 66)


if __name__ == "__main__":
    unittest.main()
