"""The glow taps in the shipped shader reproduce the old 5x5 bilinear glow kernel.

Kernels are compared as texel weights (every tap spread bilinearly onto the texel grid, the way
the GPU's linear sampler does it), normalized to sum 1, by L1 distance, at every scale and at
sample positions off the texel centres (glow() samples curved UVs). Ruling R1: 21 taps, L1 <= 0.06.
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import SHADERS  # noqa: E402

import glowkernel as gk  # noqa: E402

SCALES = (1.0, 1.25, 1.5, 2.0)
PHASES = ((0.0, 0.0), (0.5, 0.0), (0.5, 0.5), (0.25, 0.75))
MAX_L1 = 0.06


def _l1(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.abs(a / a.sum() - b / b.sum()).sum())


class TestGlowKernel(unittest.TestCase):
    def test_shipped_taps_match_the_reference_kernel(self):
        src = (SHADERS / "clawdtron.hlsl").read_text(encoding="ascii")
        n = int(re.search(r"^#define\s+GLOW_NTAPS\s+(\d+)", src, re.MULTILINE).group(1))
        body = re.search(r"static const float3 GLOW_TAP\[GLOW_NTAPS\]\s*=\s*\{(.*?)\};", src, re.DOTALL).group(1)
        taps = [tuple(float(v) for v in m.split(",")) for m in re.findall(r"float3\(([^)]*)\)", body)]
        self.assertEqual(len(taps), n)
        # glow() does not divide by the weight sum, so the emitted weights must carry it
        self.assertAlmostEqual(sum(w for _, _, w in taps), 1.0, places=5)
        for s in SCALES:
            for ph in PHASES:
                err = _l1(gk.effective_kernel(taps, s, ph), gk.reference_kernel(s, ph))
                self.assertLessEqual(err, MAX_L1, f"scale {s} phase {ph}: L1 {err:.4f}")


if __name__ == "__main__":
    unittest.main()
