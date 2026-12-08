"""gif2sheet: 480x480 Clawd 400 GIFs (12x upscale of 40x40 art) -> 40 px tall sprite strips."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common  # noqa: E402,F401  (puts build/ on sys.path)

import gif2sheet as G  # noqa: E402

SCALE = 12
DURS = [110, 220, 110]


def _art(seed: int):
    """40x40 RGBA art: a few opaque colours on a transparent background."""
    rng = np.random.default_rng(seed)
    palette = np.array([[227, 126, 82, 255], [0, 0, 0, 255], [44, 88, 150, 255]], dtype=np.uint8)
    art = np.zeros((40, 40, 4), dtype=np.uint8)
    for _ in range(120):
        x, y = rng.integers(0, 40, 2)
        art[y, x] = palette[rng.integers(0, 3)]
    return art


def _write_gif(path: Path, arts, durs, disposal=2):
    frames = []
    for a in arts:
        big = np.repeat(np.repeat(a, SCALE, axis=0), SCALE, axis=1)
        frames.append(Image.fromarray(big, "RGBA"))
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=durs, loop=0,
                   disposal=disposal, transparency=0, optimize=False)


class TestGifToSheet(unittest.TestCase):
    def test_round_trip_pixels_and_durations(self):
        with tempfile.TemporaryDirectory() as tmp:
            arts = [_art(1), _art(2), _art(3)]
            gif = Path(tmp) / "x.gif"
            _write_gif(gif, arts, DURS)
            sheet, meta = G.gif_to_sheet(gif, "099")
        self.assertEqual(sheet.mode, "RGBA")
        self.assertEqual(sheet.size, (40 * 3, 40))
        for i, art in enumerate(arts):
            cell = np.asarray(sheet.crop((i * 40, 0, (i + 1) * 40, 40)))
            self.assertEqual(cell[..., 3].tolist(), art[..., 3].tolist(), f"alpha, frame {i}")
            opaque = art[..., 3] > 0
            self.assertEqual(cell[opaque].tolist(), art[opaque].tolist(), f"rgb, frame {i}")
        self.assertEqual(meta["n"], "099")
        self.assertEqual(meta["frames"], {"count": 3, "durations_ms": DURS})


if __name__ == "__main__":
    unittest.main()
