import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import font_path  # noqa: E402  (also puts build/ on sys.path)

FONT = font_path()
NEEDS_FONT = unittest.skipIf(FONT is None, "no font: set CLAWDTRON_FONT or put a TTF at assets/font.ttf")


class TestMaterials(unittest.TestCase):
    def test_pebble_tile_size_and_seamless_wrap(self):
        from materials import make_pebble_tile

        im = make_pebble_tile(256, seed=42)
        self.assertEqual(im.mode, "RGBA")
        self.assertEqual(im.size, (256, 256))
        arr = np.asarray(im, dtype=np.float32)
        # Alpha is opaque
        self.assertEqual(int(arr[:, :, 3].min()), 255)
        # Normal channels centered around 128 with non-trivial micro-relief
        self.assertAlmostEqual(float(arr[:, :, 0].mean()), 127.5, delta=8.0)
        self.assertAlmostEqual(float(arr[:, :, 1].mean()), 127.5, delta=8.0)
        self.assertGreater(float(arr[:, :, 0].std()), 10.0)
        self.assertGreater(float(arr[:, :, 1].std()), 10.0)
        # Periodic continuity across opposing edges (no seam)
        lr_diff = np.abs(arr[:, 0, :3] - arr[:, -1, :3]).mean()
        tb_diff = np.abs(arr[0, :, :3] - arr[-1, :, :3]).mean()
        self.assertLess(float(lr_diff), 18.0)
        self.assertLess(float(tb_diff), 18.0)

    @NEEDS_FONT
    def test_badge_plate_dimensions_and_transparent_margin(self):
        from materials import make_badge_plate

        im = make_badge_plate(FONT, scale=1.25)
        self.assertEqual(im.mode, "RGBA")
        self.assertEqual(im.size, (186, 48))
        arr = np.asarray(im, dtype=np.uint8)
        # Corners must be transparent so it blends cleanly onto live beige plastic
        self.assertEqual(int(arr[0, 0, 3]), 0)
        self.assertEqual(int(arr[0, -1, 3]), 0)
        self.assertEqual(int(arr[-1, 0, 3]), 0)
        self.assertEqual(int(arr[-1, -1, 3]), 0)
        # No faint 1/255 Lanczos fringe left around the plate
        self.assertEqual(int((arr[:, :, 3] == 1).sum()), 0)
        # Center of aluminum plate is opaque with brushed dynamic range
        center = arr[14:34, 40:150, :3]
        self.assertGreater(int(arr[24, 93, 3]), 250)
        self.assertGreater(float(center.std()), 12.0)

    def test_ctrl_louvers_dimensions_and_relief(self):
        from materials import make_ctrl_louvers

        im = make_ctrl_louvers(scale=1.25)
        self.assertEqual(im.mode, "RGBA")
        self.assertEqual(im.size, (96, 48))
        arr = np.asarray(im, dtype=np.uint8)
        self.assertEqual(int(arr[0, 0, 3]), 0)
        self.assertEqual(int(arr[-1, -1, 3]), 0)
        self.assertEqual(int((arr[:, :, 3] == 1).sum()), 0)
        # Louver slats create clear vertical luminance alternation
        mid_col = arr[8:40, 48, 0].astype(np.float32)
        self.assertGreater(float(mid_col.max() - mid_col.min()), 45.0)

    @NEEDS_FONT
    def test_ctrl_core_dimensions_and_led_sockets(self):
        from materials import make_ctrl_core

        im, sockets = make_ctrl_core(FONT, scale=1.25)
        self.assertEqual(im.mode, "RGBA")
        self.assertEqual(im.size, (212, 60))
        arr = np.asarray(im, dtype=np.uint8)
        self.assertEqual(int(arr[0, 0, 3]), 0)
        self.assertEqual(int(arr[-1, -1, 3]), 0)
        self.assertIn("act", sockets)
        self.assertIn("pwr", sockets)
        for key in ("act", "pwr"):
            cx, cy = sockets[key]
            self.assertGreater(cx, 10.0)
            self.assertLess(cx, 202.0)
            self.assertGreater(cy, 10.0)
            self.assertLess(cy, 50.0)
        # ACT is to the left of PWR
        self.assertLess(sockets["act"][0], sockets["pwr"][0])


if __name__ == "__main__":
    unittest.main()
