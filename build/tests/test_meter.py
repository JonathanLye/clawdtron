"""Backlit louver meter colour (context use from the statusline, M group G = round(percent * 63 / 100)).

A Python mirror of louverMeter / meterColour / meterBright in shaders/clawdtron.hlsl runs on the
real atlas texels (premultiplied like Windows Terminal loads them) and the generated defines:
the lit band is LED green below 60 %, amber below 85 %, red from 85 %. The mirror catches
changes to the generated thresholds, colours and glow mask, not edits to the HLSL formulas.
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import SHADERS  # noqa: E402

HLSL = SHADERS / "clawdtron.hlsl"
ATLAS = SHADERS / "clawdtron-atlas.png"


def _defines(src: str) -> dict[str, str]:
    return {m.group(1): m.group(2).strip()
            for m in re.finditer(r"^#define\s+([A-Z0-9_]+)\s+([^\r\n/]+)", src, re.MULTILINE)}


def _f3(s: str) -> np.ndarray:
    m = re.fullmatch(r"float3\(([^)]*)\)", s.strip())
    assert m, s
    return np.array([float(v) for v in m.group(1).split(",")])


class Meter:
    """Mirror of the HLSL meter on the atlas: sprite and glow mask texels at the generated rects."""

    def __init__(self, src: str, atlas: np.ndarray):
        d = _defines(src)
        self.d = d
        lx, ly, lw, lh = (int(d[k]) for k in ("LOUVER_X", "LOUVER_Y", "LOUVER_W", "LOUVER_H"))
        gx, gy = int(d["LOUVER_GLOW_X"]), int(d["LOUVER_GLOW_Y"])
        a = atlas.astype(np.float64)
        # Windows Terminal hands the shader premultiplied 8-bit BGRA
        pm = np.concatenate([np.round(a[..., :3] * a[..., 3:] / 255.0), a[..., 3:]], -1) / 255.0
        self.sprite = pm[ly:ly + lh, lx:lx + lw]
        self.glow = pm[gy:gy + lh, gx:gx + lw]
        self.x0, self.x1 = float(d["METER_X0"]), float(d["METER_X1"])
        self.edge_px, self.base = float(d["METER_EDGE_PX"]), float(d["METER_BASE"])
        self.gain, self.spill = float(d["METER_GAIN"]), float(d["METER_SPILL"])
        self.amber_at, self.red_at = float(d["METER_AMBER_AT"]), float(d["METER_RED_AT"])
        self.green, self.amber, self.red = (_f3(d[k]) for k in ("LED_GREEN", "LED_AMBER", "LED_RED"))

    def colour(self, lvl: float) -> np.ndarray:
        return self.green if lvl < self.amber_at else (self.amber if lvl < self.red_at else self.red)

    def bright(self, lvl: float, x: np.ndarray) -> np.ndarray:
        edge = self.x0 + lvl * (self.x1 - self.x0)
        fill = np.clip((edge - x) / self.edge_px + 0.5, 0.0, 1.0)
        return (self.base + (1.0 - self.base) * fill) * self.gain

    def draw_level(self, lvl: float, found: float = 1.0) -> np.ndarray:
        """Premultiplied louver texels as drawChinContent produces them, for a level 0..1."""
        s = self.sprite.copy()
        if not (found > 0.5):
            return s
        xs = np.arange(s.shape[1], dtype=np.float64) + 0.5
        lc = self.colour(lvl)[None, None, :] * self.bright(lvl, xs)[None, :, None]
        g, a = self.glow, s[..., 3:]
        lit = np.minimum(s[..., :3] + lc * (g[..., 0:1] * a + g[..., 1:2] * self.spill * s[..., :3]), a)
        return np.where(a > 0.0, np.concatenate([lit, a], -1), s)

    def draw(self, meter: int, found: float = 1.0) -> np.ndarray:
        return self.draw_level(min(max(meter / 63.0, 0.0), 1.0), found)

    def straight_u8(self, pm: np.ndarray) -> np.ndarray:
        a = pm[..., 3:]
        rgb = np.where(a > 0, pm[..., :3] / np.maximum(a, 1e-9), 0.0)
        return np.round(np.concatenate([rgb, a], -1) * 255.0)


@unittest.skipUnless(HLSL.is_file() and ATLAS.is_file(), "build the shader first")
class TestLouverMeter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = HLSL.read_text(encoding="ascii")
        if "#define LOUVER_METER 1" not in cls.src:
            raise unittest.SkipTest("built with build_atlas.LOUVER_METER = False")
        with Image.open(ATLAS) as im:
            cls.m = Meter(cls.src, np.asarray(im.convert("RGBA")))

    def test_colour_by_level(self):
        rows = np.flatnonzero(self.m.glow[:, 48, 0] > 0.3)
        self.assertGreater(len(rows), 0, "no slot rows in the glow mask")

        def hue(meter):
            add = (self.m.draw(meter)[..., :3] - self.m.sprite[..., :3])[rows][:, 10:30].reshape(-1, 3).sum(0)
            return add / np.linalg.norm(add)

        # 32/63 = 51 % green, 44/63 = 70 % amber, 57/63 = 90 % red, on the real texels
        for meter, name, led in ((32, "green", self.m.green), (44, "amber", self.m.amber), (57, "red", self.m.red)):
            cos = float(hue(meter) @ (led / np.linalg.norm(led)))
            self.assertGreater(cos, 0.99, f"meter {meter} should be {name}")
        # the exact thresholds on x = meter / 63
        self.assertEqual((self.m.amber_at, self.m.red_at), (0.60, 0.85))
        self.assertIs(self.m.colour(0.5999), self.m.green)
        self.assertIs(self.m.colour(0.60), self.m.amber)
        self.assertIs(self.m.colour(0.8499), self.m.amber)
        self.assertIs(self.m.colour(0.85), self.m.red)
        g, a, r = self.m.green, self.m.amber, self.m.red
        self.assertTrue(g[1] > g[0] and a[0] > a[1] > a[2] and r[0] > 3 * r[1])


if __name__ == "__main__":
    unittest.main()
