"""The committed build outputs are what build/build_atlas.py makes today (one full build).

shaders/clawdtron.hlsl and hooks/clawd-pools.sh must match byte for byte; the atlas pixel for
pixel (1 LSB of slack for Pillow / numpy resampling drift between versions).
"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import ASSETS, BUILD, REPO, SHADERS, font_path  # noqa: E402

FONT = font_path()


@unittest.skipIf(FONT is None, "no font: set CLAWDTRON_FONT or put a TTF at assets/font.ttf")
class TestBuild(unittest.TestCase):
    def test_committed_outputs_are_current(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            proc = subprocess.run([sys.executable, str(BUILD / "build_atlas.py"), str(ASSETS), str(out),
                                   "--font", str(FONT), "--hooks-dir", str(out)], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            for built, committed in ((out / "clawdtron.hlsl", SHADERS / "clawdtron.hlsl"),
                                     (out / "clawd-pools.sh", REPO / "hooks" / "clawd-pools.sh")):
                self.assertEqual(built.read_text(encoding="ascii"), committed.read_text(encoding="ascii"),
                                 f"{committed.relative_to(REPO)} is stale: rebuild")
            with Image.open(out / "clawdtron-atlas.png") as a, Image.open(SHADERS / "clawdtron-atlas.png") as b:
                got, want = (np.asarray(im.convert("RGBA"), dtype=np.int16) for im in (a, b))
            self.assertEqual(got.shape, want.shape, "shaders/clawdtron-atlas.png is stale: rebuild")
            self.assertLessEqual(int(np.abs(got - want).max()), 1, "shaders/clawdtron-atlas.png is stale: rebuild")


if __name__ == "__main__":
    unittest.main()
