"""The nameplate the atlas bakes (build_atlas.BADGE_VARIANT, the owner's pick C) reproduces the
reviewed reference build/tests/refs/badge-C.png."""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import TESTS, font_path  # noqa: E402  (also puts build/ on sys.path)
from PIL import Image  # noqa: E402

FONT = font_path()


@unittest.skipIf(FONT is None, "no font: set CLAWDTRON_FONT or put a TTF at assets/font.ttf")
class TestBadge(unittest.TestCase):
    def test_badge_c_matches_the_reviewed_reference(self):
        """Bit-exact today; the tolerance (1 LSB anywhere, < 0.5 % of values off) only absorbs
        Pillow / numpy resampling drift."""
        from materials import make_badge_plate_v2

        got = np.asarray(make_badge_plate_v2(FONT, 1.25, "C"), dtype=np.int16)
        with Image.open(TESTS / "refs" / "badge-C.png") as ref_im:
            ref = np.asarray(ref_im.convert("RGBA"), dtype=np.int16)
        self.assertEqual(got.shape, ref.shape)
        d = np.abs(got - ref)
        self.assertLessEqual(int(d.max()), 1)
        self.assertLess(float((d > 0).mean()), 0.005)


if __name__ == "__main__":
    unittest.main()
