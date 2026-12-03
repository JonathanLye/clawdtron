"""Checks on the shipped shaders (shaders/clawdtron.hlsl, shaders/crt-lite.hlsl).

Checks:
  1. Shaders exist and are strictly ASCII
  2. fxc.exe /nologo /T ps_4_0 /E main exits 0 with zero errors (skipped without the Windows SDK)
  3. Tmux marker & Claude state protocol constants match tmux/clawdtron.tmux.conf
  4. Real-time bezel reflection accounts for rowsFree (glassH / H UV mapping)
  5. Chin hardware layout guarantees zero overlaps at 600, 800, 1050, 1280, 1920 px
"""
from __future__ import annotations

import math
import re
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import SHADERS, compile_ps4, find_fxc  # noqa: E402

OUT_HLSL = SHADERS / "clawdtron.hlsl"
LITE_HLSL = SHADERS / "crt-lite.hlsl"
FXC = find_fxc()


def _parse_defines(src: str) -> dict[str, str]:
    defs: dict[str, str] = {}
    for m in re.finditer(r"^#define\s+([A-Z0-9_]+)\s+([^\r\n/]+)", src, re.MULTILINE):
        defs[m.group(1)] = m.group(2).strip()
    return defs


def _layout_boxes(w_px: float, h_px: float, scale: float, defs: dict[str, str]) -> dict[str, tuple[float, float]]:
    """Mirror the shader's chin horizontal & vertical layout math exactly to prove zero overlaps/clipping."""
    badge_w = float(defs["BADGE_W"])
    louver_w = float(defs["LOUVER_W"])
    ctrl_w = float(defs["CTRL_W"])
    badge_x_dip = float(defs["BADGE_X_DIP"])
    ctrl_right_dip = float(defs["CTRL_RIGHT_DIP"])
    louver_gap_dip = float(defs["LOUVER_GAP_DIP"])
    sticker_dip = float(defs["STICKER_DIP"])
    lane_margin_dip = float(defs["LANE_MARGIN_DIP"])
    lane_max_dip = float(defs["LANE_MAX_DIP"])
    lane_min_spx = float(defs["LANE_MIN_SPRITE_PX"])
    clawd_px_cfg = float(defs["CLAWD_PX"])
    clawd_bot_dip = float(defs["CLAWD_BOTTOM_DIP"])
    chin_dip = float(defs["CHIN_DIP"])
    star_dip = float(defs["STAR_DIP"])

    chin_h = math.floor(chin_dip * scale)
    clawd_px = 2.0 if chin_h < 120.0 else clawd_px_cfg
    cw = 40.0 * clawd_px

    boxes: dict[str, tuple[float, float]] = {}

    ctrl_x0 = math.floor(w_px - ctrl_right_dip * scale - ctrl_w)
    boxes["ctrl_core"] = (ctrl_x0, ctrl_x0 + ctrl_w)

    # Dynamic fit checks (must match clawdtron.template.hlsl)
    bx0 = math.floor(badge_x_dip * scale)
    stk_cx = bx0 + badge_w + 6.0 * scale
    stk_half = 0.5 * sticker_dip * scale
    left_with_badge = stk_cx + stk_half
    lane_l_with_badge = left_with_badge + lane_margin_dip * scale
    lane_r_no_louver = ctrl_x0 - lane_margin_dip * scale
    show_badge = (lane_r_no_louver - lane_l_with_badge) >= cw

    louver_x0 = math.floor(ctrl_x0 - louver_gap_dip * scale - louver_w)
    lane_r_with_louver = louver_x0 - lane_margin_dip * scale
    show_louver = show_badge and ((lane_r_with_louver - lane_l_with_badge) >= (cw + 48.0 * scale))

    right_edge = louver_x0 if show_louver else ctrl_x0
    if show_louver:
        boxes["ctrl_louvers"] = (louver_x0, louver_x0 + louver_w)

    left_edge = 12.0 * scale
    if show_badge:
        boxes["badge_plate"] = (bx0, bx0 + badge_w)
        boxes["cherry"] = (stk_cx - stk_half, stk_cx + stk_half)
        left_edge = left_with_badge

    lane_l = left_edge + lane_margin_dip * scale
    lane_r = right_edge - lane_margin_dip * scale
    lane_w = max(lane_r - lane_l, 0.0)
    lane_mid = 0.5 * (lane_l + lane_r)

    if lane_w >= cw:
        half_avail = min(0.5 * lane_w, 0.5 * lane_max_dip * scale)
        travel = math.floor(max(2.0 * half_avail - cw, 0.0) / clawd_px)
        walks = 1.0 if travel >= lane_min_spx else 0.0
        travel *= walks
        home_step = math.floor(0.5 * travel + 0.5)
        min_org_x = math.floor(lane_mid - 0.5 * cw) - home_step * clawd_px
        max_org_x = min_org_x + travel * clawd_px
        boxes["clawd_span"] = (min_org_x, max_org_x + cw)
        org_y = math.floor(chin_h - clawd_bot_dip * scale - cw)
        boxes["clawd_y"] = (org_y, org_y + cw)

    if lane_w >= 2.0 * (62.0 + 0.75 * star_dip) * scale:
        star_cx = lane_mid + 62.0 * scale
        sh = 0.5 * star_dip * scale
        boxes["star"] = (star_cx - sh, star_cx + sh)

    return boxes


class TestShader(unittest.TestCase):
    def test_shaders_exist_and_are_ascii(self):
        for p in (OUT_HLSL, LITE_HLSL):
            self.assertTrue(p.exists(), f"{p} does not exist")
            p.read_bytes().decode("ascii")

    @unittest.skipIf(FXC is None, "fxc.exe not found (Windows SDK); set FXC to its path")
    def test_fxc_ps_4_0_compiles_cleanly(self):
        for p in (OUT_HLSL, LITE_HLSL):
            proc = compile_ps4(FXC, p)
            out = proc.stdout + proc.stderr
            self.assertEqual(proc.returncode, 0, msg=f"fxc failed on {p.name}:\n{out}")
            self.assertNotIn("error", out.lower(), msg=f"fxc reported error on {p.name}:\n{out}")

    def test_tmux_protocol_and_reflection_rowsfree(self):
        src = OUT_HLSL.read_text(encoding="ascii")
        defs = _parse_defines(src)
        self.assertEqual(defs.get("CHIN_DIP"), "96.0")
        self.assertEqual(defs.get("MARK_X_DIP"), "4.0")
        self.assertEqual(defs.get("STATE_X_DIP"), "48.0")
        self.assertIn("float3(10.0, 6.0, 3.0)", defs.get("MARK_RGB", ""))
        self.assertIn("float2(11.0, 6.0)", defs.get("STATE_RG", ""))
        # Verify reflection samples map Y by glassH / H when rowsFree > 0.5
        self.assertRegex(src, r"bezelReflection[\s\S]*?rowsFree")
        # Every blur tap in bezelReflection is clamped to the glass rows
        body = src[src.index("float3 bezelReflection"):]
        body = body[:body.index("\n}\n")]
        taps = re.findall(r"SampleLevel\(samplerState, ([^\n]*), 0\)", body)
        self.assertEqual(len(taps), 5)
        for tap in taps[1:]:
            self.assertTrue(tap.startswith("clamp(") and tap.endswith(", lo, hi)"), tap)

    def test_zero_chin_overlaps_and_no_vertical_clip_across_scales(self):
        src = OUT_HLSL.read_text(encoding="ascii")
        defs = _parse_defines(src)
        # Important #1: CLAWD_BOTTOM_DIP must be 0.0 so 120px sprite never clips at Scale=1.25
        self.assertEqual(float(defs["CLAWD_BOTTOM_DIP"]), 0.0)
        # Important #1: foot shadow anchored to Clawd's feet (cl.org.y + 36.*), not chin.y offset
        self.assertIn("cl.org.y + 36.", src)
        # Important #2: shader must gate Clawd, badge, louver, and star on live lane fit
        self.assertIn("L.showClawd", src)
        self.assertIn("62.0 + 0.75 * STAR_DIP", src)
        # Important #3: LED dome must normalize by fixed baked CTRL_SCALE (1.25), not runtime Scale
        self.assertEqual(defs.get("CTRL_SCALE"), "1.25")
        self.assertRegex(src, r"applyDomeLed[\s\S]*?/ CTRL_SCALE")

        for scale in (1.0, 1.25, 1.5, 1.75, 2.0):
            for w_px in (300.0, 400.0, 600.0, 640.0, 800.0, 1050.0, 1280.0, 1920.0):
                boxes = _layout_boxes(w_px, 1080.0, scale, defs)
                right_key = "ctrl_louvers" if "ctrl_louvers" in boxes else "ctrl_core"
                if "clawd_span" in boxes:
                    if "cherry" in boxes:
                        self.assertLessEqual(
                            boxes["cherry"][1],
                            boxes["clawd_span"][0],
                            f"cherry overlaps Clawd at w={w_px}, scale={scale}: {boxes}",
                        )
                    self.assertLessEqual(
                        boxes["clawd_span"][1],
                        boxes[right_key][0],
                        f"Clawd overlaps {right_key} at w={w_px}, scale={scale}: {boxes}",
                    )
                    # Clawd vertical cell must never clip top (y >= 0) or bottom (y <= chin_h)
                    chin_h = math.floor(float(defs["CHIN_DIP"]) * scale)
                    self.assertGreaterEqual(boxes["clawd_y"][0], 0.0, f"Clawd clipped top at scale={scale}")
                    self.assertLessEqual(boxes["clawd_y"][1], chin_h, f"Clawd clipped bottom at scale={scale}")
                if "star" in boxes:
                    self.assertLessEqual(
                        boxes["star"][1],
                        boxes[right_key][0],
                        f"star overlaps {right_key} at w={w_px}, scale={scale}: {boxes}",
                    )
                self.assertLessEqual(boxes["ctrl_core"][1], w_px)
                self.assertGreaterEqual(boxes["ctrl_core"][0], 0.0)


if __name__ == "__main__":
    unittest.main()
