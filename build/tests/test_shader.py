"""Checks on the shipped shaders (shaders/clawdtron.hlsl, shaders/crt-lite.hlsl).

  1. both are strictly ASCII (Windows Terminal rejects anything else)
  2. fxc ps_4_0 compiles both the way Windows Terminal does, and clawdtron.hlsl stays within the
     instruction-slot budget in perf_budget.json (skipped without the Windows SDK)
  3. a Python mirror of the chin layout, fed the generated defines, proves zero overlaps (badge,
     cherry, Clawd, star, louvers, controls) and no vertical clip at 300..1920 px, scale 1.0..2.0
  4. a mirror of helperLayout / helperAt proves helpers never overlap each other, the main Clawd
     or the hardware, and the "+N" tag stays in the lane, for 1..8 helpers

The mirrors catch changes to the generated constants and sizes; they are not pinned to the HLSL
expressions themselves.
"""
from __future__ import annotations

import json
import math
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import SHADERS, TESTS, compile_ps4, find_fxc, instruction_slots  # noqa: E402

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
    boxes["lane"] = (lane_l, lane_r)

    if lane_w >= cw:
        home_x = math.floor(lane_mid - 0.5 * cw)   # pool scenes: Clawd stands at home
        boxes["clawd_home"] = (home_x, home_x + cw)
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


def _helper_layout(w_px: float, scale: float, team: int, defs: dict[str, str]) -> dict | None:
    """Mirror of helperLayout(): where the helpers and the "+N" tag go (None: no main Clawd)."""
    boxes = _layout_boxes(w_px, 1080.0, scale, defs)
    if "clawd_home" not in boxes:
        return None
    lane_l, lane_r = boxes["lane"]
    main_l, main_r = boxes["clawd_home"]
    px_m = (main_r - main_l) / 40.0
    gap = math.floor(float(defs["HELPER_GAP_DIP"]) * scale)
    room = min(lane_r - main_r, main_l - lane_l)
    per_side = math.floor(room / (40.0 * px_m + gap))
    px = px_m
    if team > 2 * per_side:
        px = 2.0
        per_side = math.floor(room / (80.0 + gap))
    cap = 2 * per_side
    shown = team if team <= cap else max(cap - 1, 0)
    tag_w = float(defs["TAG_W"])
    # too many: the outermost slot shows "+N"; no slot at all: the tag alone, if it fits
    tag_n = team - shown if team > cap and (cap > 0 or room >= tag_w + gap) else 0
    tag_span = 40.0 * px if cap > 0 else room - gap   # the tag is centred in this width
    org_y = boxes["clawd_y"][0] + 36.0 * (px_m - px)
    return {"boxes": boxes, "px_main": px_m, "px": px, "pitch": 40.0 * px + gap, "shown": shown,
            "tag_n": tag_n, "main": (main_l, main_r), "org_y": org_y, "cap": cap,
            "room": room, "gap": gap, "tag_span": tag_span}


def _slot_x0(h: dict, k: int) -> float:
    j = (k + 1) // 2
    cw = 40.0 * h["px"]
    return h["main"][1] + j * h["pitch"] - cw if k % 2 else h["main"][0] - j * h["pitch"]


def _helper_at(x: float, y: float, h: dict) -> tuple[int, float] | None:
    """Mirror of helperAt(): (k, box x0) of the helper slot drawing pixel (x, y), else None."""
    right = x >= h["main"][1]
    d = x - h["main"][1] if right else h["main"][0] - x
    cw = 40.0 * h["px"]
    j = math.floor(d / h["pitch"]) + 1
    k = 2 * j - 1 if right else 2 * j
    x0 = h["main"][1] + j * h["pitch"] - cw if right else h["main"][0] - j * h["pitch"]
    qx, qy = math.floor((x - x0) / h["px"]), math.floor((y - h["org_y"]) / h["px"])
    if d < 0 or not (0 <= qx < 40 and 0 <= qy < 40):
        return None
    if k <= h["shown"] or (h["tag_n"] > 0 and k == h["shown"] + 1):
        return k, x0
    return None


class TestShader(unittest.TestCase):
    def test_shaders_are_ascii(self):
        for p in (OUT_HLSL, LITE_HLSL):
            p.read_bytes().decode("ascii")

    @unittest.skipIf(FXC is None, "fxc.exe not found (Windows SDK); set FXC to its path")
    def test_fxc_compiles_within_the_slot_budget(self):
        proc = compile_ps4(FXC, LITE_HLSL)
        out = proc.stdout + proc.stderr
        self.assertEqual(proc.returncode, 0, msg=f"fxc failed on {LITE_HLSL.name}:\n{out}")
        self.assertNotIn("error", out.lower(), msg=out)
        # one compile of the big shader: instruction_slots raises with fxc's output if it fails
        budget = json.loads((TESTS / "perf_budget.json").read_text(encoding="utf-8"))["clawdtron.hlsl"]
        slots = instruction_slots(FXC, OUT_HLSL)
        self.assertGreater(slots, 0)
        self.assertLessEqual(slots, budget, f"clawdtron.hlsl uses {slots} slots, budget is {budget}")

    def test_zero_chin_overlaps_and_no_vertical_clip_across_scales(self):
        src = OUT_HLSL.read_text(encoding="ascii")
        defs = _parse_defines(src)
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

    # ---- Task 12: helper Clawds ----
    def test_helpers_never_overlap_and_the_tag_stays_in_the_lane(self):
        defs = _parse_defines(OUT_HLSL.read_text(encoding="ascii"))
        tag_w, tag_h = float(defs["TAG_W"]), float(defs["TAG_H"])
        seen = {"full": 0, "shrunk": 0, "tag": 0, "tag_shrunk": 0, "tag_only": 0, "none": 0}
        widths = sorted(set(range(600, 1921, 40)) | {1050, 1280, 1366})
        for scale in (1.0, 1.25, 1.5, 1.75, 2.0):
            chin_h = math.floor(float(defs["CHIN_DIP"]) * scale)
            for w_px in widths:
                for team in range(1, 9):
                    h = _helper_layout(float(w_px), scale, team, defs)
                    if h is None:
                        continue
                    ctx = f"w={w_px} scale={scale} team={team}"
                    b = h["boxes"]
                    lane_l, lane_r = b["lane"]
                    cw = 40.0 * h["px"]
                    # the size rule: main px when all fit, else 2 px; the count adds up
                    if h["px"] == h["px_main"] and team <= h["cap"]:
                        seen["full"] += team >= 2
                    elif h["px"] == 2.0 and h["px_main"] == 3.0:
                        seen["shrunk"] += 1
                        full_cap = 2 * math.floor(min(lane_r - h["main"][1], h["main"][0] - lane_l)
                                                  / (120.0 + math.floor(6.0 * scale)))
                        self.assertGreater(team, full_cap, ctx)
                    if h["tag_n"]:
                        seen["tag"] += 1
                        seen["tag_shrunk"] += h["px"] == 2.0
                        self.assertEqual(h["shown"] + h["tag_n"], team, ctx)
                        if h["cap"]:
                            self.assertGreaterEqual(h["tag_n"], 2, ctx)
                        else:
                            seen["tag_only"] += 1
                            self.assertEqual((h["shown"], h["tag_n"]), (0, team), ctx)
                    else:
                        # everyone is drawn, or not even the tag fits beside the main Clawd
                        if h["shown"] != team:
                            seen["none"] += 1
                            self.assertEqual((h["cap"], h["shown"]), (0, 0), ctx)
                            self.assertLess(h["room"], tag_w + h["gap"], ctx)
                    spans = [("main", *h["main"])]
                    for k in range(1, h["shown"] + 1):
                        x0 = _slot_x0(h, k)
                        spans.append((f"helper{k}", x0, x0 + cw))
                    if h["tag_n"]:
                        x0 = _slot_x0(h, h["shown"] + 1) + math.floor(0.5 * (h["tag_span"] - tag_w))
                        spans.append(("tag", x0, x0 + tag_w))
                        ty0 = h["org_y"] + 37.0 * h["px"] - tag_h
                        self.assertGreaterEqual(ty0, h["org_y"], ctx)
                        self.assertLessEqual(ty0 + tag_h, chin_h, ctx)
                    for name, x0, x1 in spans[1:]:
                        self.assertGreaterEqual(x0, lane_l, f"{name} leaves the lane: {ctx}")
                        self.assertLessEqual(x1, lane_r, f"{name} leaves the lane: {ctx}")
                        for hw in ("badge_plate", "cherry", "ctrl_louvers", "ctrl_core"):
                            if hw in b:
                                self.assertTrue(x1 <= b[hw][0] or b[hw][1] <= x0, f"{name} hits {hw}: {ctx}")
                    ordered = sorted(spans, key=lambda s: s[1])
                    for (na, _, a1), (nb, b0, _) in zip(ordered, ordered[1:]):
                        self.assertLessEqual(a1, b0, f"{na} overlaps {nb}: {ctx}")
                    # helper boxes sit on the main Clawd's foot line, inside the chin
                    self.assertAlmostEqual(h["org_y"] + 36.0 * h["px"], b["clawd_y"][0] + 36.0 * h["px_main"])
                    self.assertGreaterEqual(h["org_y"], 0.0, ctx)
                    self.assertLessEqual(h["org_y"] + cw, chin_h, ctx)
                    # the per-pixel slot mapping draws exactly those boxes (pixel centres)
                    if w_px % 160 == 0 or w_px in (1050, 1366):
                        y = h["org_y"] + cw - 0.5
                        cols: dict[int, list[int]] = {}
                        for x in range(int(w_px)):
                            hit = _helper_at(x + 0.5, y, h)
                            if hit:
                                cols.setdefault(hit[0], []).append(x)
                        want = {k: list(range(int(_slot_x0(h, k)), int(_slot_x0(h, k) + cw)))
                                for k in range(1, h["shown"] + 1 + (1 if h["tag_n"] else 0))}
                        self.assertEqual(cols, want, ctx)
                        self.assertIsNone(_helper_at(lane_l + 0.5, h["org_y"] - 0.5, h), "nothing above the boxes")
        self.assertTrue(all(seen.values()), seen)


if __name__ == "__main__":
    unittest.main()
