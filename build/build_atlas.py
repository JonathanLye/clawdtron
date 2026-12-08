"""Build the clawdtron atlas PNG, the generated shader and the schedule JSON.

usage (from the repo root):
  uv run -q --with pillow --with numpy python -I build/build_atlas.py assets shaders [--font <ttf>] [--template <path>] [--hooks-dir <dir>]

The atlas holds the Clawd animation cells (a walking "day" timeline plus the animation
pools of build/pools.py) and the baked hardware: a tileable plastic pebble texture, the
nameplate (BADGE_VARIANT), the speaker louvers and their meter glow mask (LOUVER_METER), the control cluster with its live variants (brightness
wheel positions, degauss and power pressed), two emoji stickers and the "+N" helper
tags. The cell coordinates, timeline and pool tables are written into the template's //@@GENERATED@@ slot, and the
pool ids and oneshot frame times into hooks/clawd-pools.sh for the hook (--hooks-dir).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from PIL import Image, ImageOps

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import glowkernel
import materials
import protocol
from pools import BUSY, POOLS, SLEEP, STOP, WALK  # flags are shared with the day timeline

# Owner's pick (one constant each): the nameplate design baked into the atlas, "A" graphite plate
# with chrome tube emblem, "B" molded into the plastic, "C" enamel pill (build/materials.py), and
# whether the louvers backlight as the context meter (bakes the glow mask, #define LOUVER_METER).
BADGE_VARIANT = "C"
LOUVER_METER = True

GLOW_NTAPS = 21  # see build/glowkernel.py for why not fewer
COLS = 32
CELL = 40
SCALE_HINT = 1.25
STICKER_CELL, STICKER_PAD = 96, 3
PEBBLE_SZ = 256
PEBBLE_PAD = 2

WALK_FULL_S = 14.5
WALK_STEP = 3
DUST = (176, 170, 162, 255)

ICB_LIMIT = 4096  # fxc immediate constant buffer: float4 slots over all dynamically indexed tables
VAR_GAP = 2
HOME, LEFT, RIGHT = 0.5, 0.0, 1.0
# "+N" tags: one replacing the outermost helper slot stands for >= 2 helpers, a lone tag (no slot
# fits) for all of them, so N = 1..31 (31 = T.G max)
TAG_N0, TAG_N1 = 1, 31


def A(nnn, loops=1, flag=STOP, mirror=False):
    return (nnn, loops, flag, mirror)


DAY_WORK = [
    (HOME, [A("147", 1, SLEEP), A("109"), A("031")]),
    (LEFT, [A("140", 1, STOP, True)]),
    (0.30, [A("020", 2)]),
    (HOME, [A("018", 4, BUSY), A("174", 1, BUSY), A("062")]),
    (0.78, [A("176")]),
    (RIGHT, [A("094"), A("007", 3)]),
    (0.68, [A("190"), A("036")]),
    (HOME, [A("173", 4, BUSY), A("179", 1, BUSY), A("219")]),
    (0.14, [A("271", 2)]),
    (0.86, [A("105")]),
    (HOME, [A("023", 1, SLEEP), A("147", 2, SLEEP)]),
]
DAY_OFF = [
    (HOME, [A("147", 1, SLEEP), A("109"), A("wave")]),
    (0.70, [A("031"), A("063")]),
    (RIGHT, [A("007", 4)]),
    (0.37, [A("019"), A("184")]),
    (HOME, [A("018", 3, BUSY), A("230"), A("101")]),
    (LEFT, [A("040"), A("140", 1, STOP, True)]),
    (0.22, [A("020", 2)]),
    (HOME, [A("173", 3, BUSY), A("174", 1, BUSY), A("062")]),
    (0.90, [A("271", 2)]),
    (0.67, [A("190"), A("036")]),
    (HOME, [A("023", 1, SLEEP), A("147", 2, SLEEP)]),
]
DAYS = [DAY_WORK, DAY_OFF]

class Cells:
    def __init__(self):
        self.images, self.index = [], {}

    def add(self, im):
        key = im.tobytes()
        if key not in self.index:
            self.index[key] = len(self.images)
            self.images.append(im)
        return self.index[key]


def sheet_frames(assets: Path, nnn: str):
    meta = json.loads((assets / "meta" / f"{nnn}.json").read_text(encoding="utf-8"))
    durs = meta["frames"]["durations_ms"]
    sheet = Image.open(assets / "sheets" / f"{nnn}.png").convert("RGBA")
    assert sheet.width == CELL * len(durs) and sheet.height == CELL, (nnn, sheet.size, len(durs))
    return [sheet.crop((i * CELL, 0, (i + 1) * CELL, CELL)) for i in range(len(durs))], durs


def shifted(im, dx):
    box = im.getbbox()
    assert box and 0 <= box[0] + dx and box[2] + dx <= CELL, (box, dx)
    out = Image.new("RGBA", (CELL, CELL), (0, 0, 0, 0))
    part = im.crop(box)
    out.alpha_composite(part, (box[0] + dx, box[1]))
    return out


def with_dots(im, dots):
    out = im.copy()
    for xy in dots:
        assert out.getpixel(xy)[3] == 0, xy
        out.putpixel(xy, DUST)
    return out


def build_timeline(assets: Path, cells: Cells):
    w, _ = sheet_frames(assets, "026")
    front = shifted(w[11], -2)
    turn = shifted(w[10], -2)
    base = {
        "walk_a": cells.add(shifted(w[9], 1)),
        "walk_b": cells.add(shifted(w[8], 4)),
        "turn": cells.add(turn),
        "front": cells.add(front),
        "blink": cells.add(shifted(w[16], -2)),
        "wave": cells.add(shifted(w[12], -2)),
        "turn_puff": cells.add(with_dots(turn, [(5, 35), (3, 33)])),
        "front_puff": cells.add(with_dots(front, [(4, 32), (2, 30)])),
    }
    assert front.tobytes() == ImageOps.mirror(front).tobytes(), "front pose must be mirror-symmetric"

    anim = {}

    def action_frames(nnn, mirror):
        if nnn == "wave":
            return [
                (base["front"], 220, False),
                (base["wave"], 330, False),
                (base["front"], 165, False),
                (base["wave"], 330, False),
            ]
        if nnn not in anim:
            ims, durs = sheet_frames(assets, nnn)
            anim[nnn] = [(cells.add(im), d) for im, d in zip(ims, durs)]
        return [(c, d, mirror) for c, d in anim[nnn]]

    stops = [s for day in DAYS for s in day]
    n = len(stops)
    segs, frames = [], []
    t = 0
    for i, (frac, actions) in enumerate(stops):
        prev, nxt = stops[i - 1][0], stops[(i + 1) % n][0]
        arrive = (frac > prev) - (frac < prev)
        leave = (nxt > frac) - (nxt < frac)
        seq = []
        if arrive:
            seq += [
                (base["turn_puff"], 110, arrive < 0, STOP),
                (base["front_puff"], 110, arrive < 0, STOP),
                (base["front"], 220, False, STOP),
            ]
        for k, (nnn, loops, flag, mirror) in enumerate(actions):
            if k:
                seq += [
                    (base["front"], 220, False, STOP),
                    (base["blink"], 110, False, STOP),
                    (base["front"], 110, False, STOP),
                ]
            for _ in range(loops):
                seq += [(c, d, m, flag) for c, d, m in action_frames(nnn, mirror)]
        seq += [
            (base["front"], 220, False, STOP),
            (base["blink"], 110, False, STOP),
            (base["front"], 220, False, STOP),
        ]
        if leave:
            seq += [(base["turn"], 110, leave < 0, STOP)]
        for cell, ms, mirror, flag in seq:
            t += ms
            if frames and frames[-1][1:] == (cell, mirror) and segs[-1][3] == flag:
                frames[-1] = (t, cell, mirror)
            else:
                frames.append((t, cell, mirror))
            if segs and segs[-1][1] == segs[-1][2] == frac and segs[-1][3] == flag:
                segs[-1] = (t, frac, frac, flag)
            else:
                segs.append((t, frac, frac, flag))
        if leave:
            t += round(abs(nxt - frac) * WALK_FULL_S * 1000)
            segs.append((t, frac, nxt, WALK))
    assert stops[0][0] == stops[-1][0], "the cycle must end where it starts"
    return base, segs, frames, sorted(anim)


def build_pools(assets: Path, cells: Cells):
    """Pool, member and member-frame tables for POOLS.

    Members' frames sit back to back on one time axis (end times in ms); members that use the
    same (clip, loops) share one frame range, so MEMBER rows are cheap and MFR stays small.
    Returns (pool_rows, member_rows, mfr, member_ms) where member_ms[(pool, k)] lists the
    per-frame durations of member k.
    """
    ranges = {}
    mfr, t = [], 0
    pool_rows, member_rows, member_ms = [], [], {}
    for p in POOLS:
        first_member = len(member_rows)
        for k, (nnn, loops) in enumerate(p.members):
            key = (nnn, loops)
            if key not in ranges:
                ims, durs = sheet_frames(assets, nnn)
                ids = [cells.add(im) for im in ims]
                first, start = len(mfr), t
                for _ in range(loops):
                    for c, d in zip(ids, durs):
                        t += d
                        mfr.append((t, c, False))
                ranges[key] = (first, len(mfr) - first, start, t - start, list(durs) * loops)
            first, count, start, length, ms = ranges[key]
            member_rows.append((first, count, start, length))
            member_ms[(p.name, k)] = ms
        pool_rows.append((first_member, len(p.members), p.rotate_s, p.flag))
    return pool_rows, member_rows, mfr, member_ms


def check_pool_tables(pool_list, pool_rows, member_rows) -> None:
    """The shader divides by these: floor(t / rotate_s) for a loop pool's rotation slot and
    fmod(t, len_s) for a looping member, so both must be > 0."""
    for p, (_first, _n, rotate_s, _flag) in zip(pool_list, pool_rows, strict=True):
        assert p.kind != "loop" or rotate_s > 0, f"loop pool {p.name}: rotate_s {rotate_s} must be > 0"
    for i, (_first, count, _start, length) in enumerate(member_rows):
        assert count > 0 and length > 0, f"member {i}: {count} frames, len_s {length} ms must be > 0"


def pools_sh(member_ms) -> str:
    """bash table for the hook: pool ids, member counts, oneshot frame times (ms)."""
    def key(name):
        return '"' + name + '"'

    out = [
        "# generated by build/build_atlas.py - do not edit (source: build/pools.py)",
        "# CLAWD_POOL[name] = pool id (scene number); CLAWD_NMEM[name] = member count;",
        "# CLAWD_FRAMES[name.k] = per-frame ms of member k, oneshot pools only.",
        "declare -gA CLAWD_POOL=(",
    ]
    out += [f"  [{key(p.name)}]={i}" for i, p in enumerate(POOLS)]
    out += [")", "declare -gA CLAWD_NMEM=("]
    out += [f"  [{key(p.name)}]={len(p.members)}" for p in POOLS]
    out += [")", "declare -gA CLAWD_FRAMES=("]
    for p in POOLS:
        if p.kind == "oneshot":
            out += [f"  [{key(f'{p.name}.{k}')}]=\"{' '.join(map(str, member_ms[(p.name, k)]))}\""
                    for k in range(len(p.members))]
    out += [")"]
    text = "\n".join(out) + "\n"
    text.encode("ascii")
    return text


def hlsl_name(pool_name: str) -> str:
    return "POOL_" + pool_name.upper().replace("@", "_")


def _tile_with_wrap_apron(tile: Image.Image, pad: int) -> Image.Image:
    """Wrap opposite edges by `pad` px around a tile so bilinear fetches never bleed."""
    w, h = tile.size
    out = Image.new("RGBA", (w + 2 * pad, h + 2 * pad), (0, 0, 0, 0))
    for ox in (-w, 0, w):
        for oy in (-h, 0, h):
            out.paste(tile, (pad + ox, pad + oy))
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("assets_dir", type=Path)
    parser.add_argument("out_dir", type=Path)
    parser.add_argument("--template", type=Path, default=HERE / "clawdtron.template.hlsl")
    parser.add_argument("--font", type=Path, default=None,
                        help="TTF used for the nameplate and control labels (default: <assets_dir>/font.ttf)")
    parser.add_argument("--hooks-dir", type=Path, default=HERE.parent / "hooks",
                        help="where clawd-pools.sh goes (default: the repo's hooks/)")
    args = parser.parse_args()

    assets, out_dir = args.assets_dir, args.out_dir
    font = args.font or (assets / "font.ttf")
    if not font.is_file():
        sys.exit(f"font not found: {font}\n"
                 "Put a TTF there or pass --font. The shipped atlas was built with Maple Mono NF CN Medium.")
    out_dir.mkdir(parents=True, exist_ok=True)

    cells = Cells()
    base, segs, frames, used = build_timeline(assets, cells)
    pool_rows, member_rows, mfr, member_ms = build_pools(assets, cells)
    check_pool_tables(POOLS, pool_rows, member_rows)
    ncell = len(cells.images)
    frame_rows = (ncell + COLS - 1) // COLS

    # Bake photorealistic hardware assets
    pebble = materials.make_pebble_tile(PEBBLE_SZ, seed=42)
    pebble_wrapped = _tile_with_wrap_apron(pebble, PEBBLE_PAD)
    badge_img = materials.make_badge_plate_v2(font, SCALE_HINT, BADGE_VARIANT)
    louver_img, glow_img = materials.make_ctrl_louvers_backlit(SCALE_HINT)
    meter_x0, meter_x1 = materials.louver_slot_span(SCALE_HINT)
    ctrl_img, sockets = materials.make_ctrl_core(font, SCALE_HINT)
    variants = materials.make_ctrl_variants(font, SCALE_HINT)
    tag = materials.make_plus_n_digits(SCALE_HINT)

    stickers = []
    for name in ("cherry", "star"):
        im = Image.open(assets / "emoji" / f"{name}.png").convert("RGBA")
        inner = STICKER_CELL - 2 * STICKER_PAD
        stickers.append(im.resize((inner, inner), Image.Resampling.LANCZOS))

    W = COLS * CELL  # 1280
    y_band = frame_rows * CELL + 2

    # Pack band below Clawd cells:
    #   Left:  pebble_wrapped (260x260) at (0, y_band)
    #   Right of pebble (x = 268):
    #     row 1: badge_img, louver_img, ctrl_img, glow_img if LOUVER_METER (with 8px gaps)
    #     row 2: stickers (cherry, star) at y_stk
    peb_box_x, peb_box_y = 0, y_band
    peb_x, peb_y = peb_box_x + PEBBLE_PAD, peb_box_y + PEBBLE_PAD

    hw_x0 = pebble_wrapped.width + 8
    hw_y0 = y_band + 2
    badge_x, badge_y = hw_x0, hw_y0
    louver_x, louver_y = badge_x + badge_img.width + 8, hw_y0
    ctrl_x, ctrl_y = louver_x + louver_img.width + 8, hw_y0
    glow_x, glow_y = ctrl_x + ctrl_img.width + 8, hw_y0
    assert glow_img.size == louver_img.size
    assert (glow_x + glow_img.width if LOUVER_METER else ctrl_x + ctrl_img.width) <= W, "hardware row overflow"

    stk_x0 = hw_x0
    stk_y0 = hw_y0 + max(badge_img.height, louver_img.height, ctrl_img.height) + 12

    # Control variants on the sticker row, right of the stickers
    var_pos = {}
    vx, vy = stk_x0 + len(stickers) * STICKER_CELL + 8, stk_y0
    var_bottom = vy
    for key, items in variants.items():
        for i, (im, _off) in enumerate(items):
            if vx + im.width > W:
                vx, vy = stk_x0 + len(stickers) * STICKER_CELL + 8, var_bottom + VAR_GAP
            var_pos[(key, i)] = (vx, vy)
            vx += im.width + VAR_GAP
            var_bottom = max(var_bottom, vy + im.height)
    H = max(peb_box_y + pebble_wrapped.height, stk_y0 + STICKER_CELL, var_bottom) + 2
    # "+N" helper tags for N = TAG_N0..TAG_N1, composed from the pixel digits, in one row at the bottom
    tags = [materials.plus_n_tag(tag, n) for n in range(TAG_N0, TAG_N1 + 1)]
    tag_w, tag_h = tags[0].size
    tag_x, tag_y = 0, H
    assert tag_x + len(tags) * tag_w <= W, "tag row overflow"
    H = tag_y + tag_h + 2
    assert W <= 4096 and H <= 4096

    atlas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    for i, c in enumerate(cells.images):
        atlas.alpha_composite(c, ((i % COLS) * CELL, (i // COLS) * CELL))
    atlas.paste(pebble_wrapped, (peb_box_x, peb_box_y))
    atlas.alpha_composite(badge_img, (badge_x, badge_y))
    atlas.alpha_composite(louver_img, (louver_x, louver_y))
    atlas.alpha_composite(ctrl_img, (ctrl_x, ctrl_y))
    if LOUVER_METER:
        atlas.paste(glow_img, (glow_x, glow_y))  # opaque, so premultiplying on load keeps R/G exact
    for i, s in enumerate(stickers):
        atlas.alpha_composite(s, (stk_x0 + i * STICKER_CELL + STICKER_PAD, stk_y0 + STICKER_PAD))
    for key, items in variants.items():
        for i, (im, _off) in enumerate(items):
            atlas.paste(im, var_pos[(key, i)])
    for i, im in enumerate(tags):
        atlas.paste(im, (tag_x + i * tag_w, tag_y))

    png = out_dir / "clawdtron-atlas.png"
    atlas.save(png)

    total_ms = segs[-1][0]
    assert all(a[0] < b[0] for a, b in zip(segs, segs[1:])) and all(a[0] < b[0] for a, b in zip(frames, frames[1:]))
    ends = {f[0] for f in frames}
    assert all(s[0] in ends for s in segs if s[3] != WALK)
    seg_bits = max(1, (len(segs) - 1).bit_length())
    fr_bits = max(1, (len(frames) - 1).bit_length())
    icb = len(segs) + len(frames) + 2 * len(pool_rows) + len(member_rows) + len(mfr) + GLOW_NTAPS  # POOL + POOL_ONESHOT
    # Over the limit the tables would have to move into atlas data rows (TABLES_IN_ATLAS); not
    # needed so far, so not implemented: fail loudly instead of emitting a shader fxc rejects.
    assert icb <= ICB_LIMIT, f"immediate constant buffer: {icb} > {ICB_LIMIT} slots"

    def sec(ms):
        return f"{ms / 1000:.3f}"

    gen = [
        f"// atlas: {png.name} {W}x{H}, {ncell} Clawd cells; timeline {len(segs)} segments, "
        f"{len(frames)} frames, {total_ms} ms",
        f"#define ATLAS_W {W}.0", f"#define ATLAS_H {H}.0", f"#define ATLAS_COLS {COLS}",
        f"#define CLAWD_CYCLE_S {sec(total_ms)}",
        f"#define CLAWD_SEGS {len(segs)}", f"#define CLAWD_SEG_BITS {seg_bits}",
        f"#define CLAWD_FRS {len(frames)}", f"#define CLAWD_FR_BITS {fr_bits}",
        f"#define CLAWD_WALK_A {base['walk_a']}", f"#define CLAWD_WALK_B {base['walk_b']}",
        f"#define CLAWD_FRONT {base['front']}", f"#define CLAWD_BLINK {base['blink']}",
        f"#define CLAWD_WALK_STEP {WALK_STEP}.0",
        f"#define PEBBLE_X {peb_x}.0", f"#define PEBBLE_Y {peb_y}.0", f"#define PEBBLE_SZ {PEBBLE_SZ}.0",
        f"#define BADGE_X {badge_x}", f"#define BADGE_Y {badge_y}",
        f"#define BADGE_W {badge_img.width}", f"#define BADGE_H {badge_img.height}",
        f"#define LOUVER_X {louver_x}", f"#define LOUVER_Y {louver_y}",
        f"#define LOUVER_W {louver_img.width}", f"#define LOUVER_H {louver_img.height}",
        "// louver meter glow mask (R mesh light, G lit lip), LOUVER_W x LOUVER_H; slot span in louver px",
        f"#define LOUVER_METER {int(bool(LOUVER_METER))}",
    ]
    if LOUVER_METER:
        gen += [f"#define LOUVER_GLOW_X {glow_x}", f"#define LOUVER_GLOW_Y {glow_y}",
                f"#define METER_X0 {meter_x0:.2f}", f"#define METER_X1 {meter_x1:.2f}"]
    gen += [
        f"#define CTRL_X {ctrl_x}", f"#define CTRL_Y {ctrl_y}",
        f"#define CTRL_W {ctrl_img.width}", f"#define CTRL_H {ctrl_img.height}",
        f"#define CTRL_SCALE {SCALE_HINT:.2f}",
        f"#define LED_ACT_DX {sockets['act'][0]:.2f}", f"#define LED_ACT_DY {sockets['act'][1]:.2f}",
        f"#define LED_PWR_DX {sockets['pwr'][0]:.2f}", f"#define LED_PWR_DY {sockets['pwr'][1]:.2f}",
        f"#define STICKER_X0 {stk_x0}.0", f"#define STICKER_Y0 {stk_y0}.0",
        f"#define STICKER_CELL {STICKER_CELL}.0", f"#define STICKER_PAD {STICKER_PAD}.0",
        "// float4(end_s, x0, x1, flag): flag 0 walk, 1 stop, 2 stop+busy, 3 stop+asleep",
        "static const float4 CLAWD_SEG[CLAWD_SEGS] = {",
    ]
    row = [f"float4({sec(e)}, {x0:.2f}, {x1:.2f}, {fl}.0)" for e, x0, x1, fl in segs]
    gen += ["  " + ", ".join(row[i:i + 4]) + "," for i in range(0, len(row), 4)]
    gen[-1] = gen[-1].rstrip(",")
    gen += ["};", "// float2(end_s, cell * 2 + mirror)", "static const float2 CLAWD_FR[CLAWD_FRS] = {"]
    row = [f"float2({sec(e)}, {c * 2 + int(m)}.0)" for e, c, m in frames]
    gen += ["  " + ", ".join(row[i:i + 6]) + "," for i in range(0, len(row), 6)]
    gen[-1] = gen[-1].rstrip(",")
    gen += ["};"]

    mfr_bits = max(1, (len(mfr) - 1).bit_length())
    assert all(a[0] < b[0] for a, b in zip(mfr, mfr[1:]))
    gen += [
        f"// pools ({len(pool_rows)}): " + ", ".join(f"{i} {p.name}" for i, p in enumerate(POOLS)),
        f"#define NPOOLS {len(pool_rows)}", f"#define NMEMBERS {len(member_rows)}",
        f"#define NMFR {len(mfr)}", f"#define MFR_BITS {mfr_bits}",
        f"// immediate constant slots: {icb} of {ICB_LIMIT}",
    ]
    gen += [f"#define {hlsl_name(p.name)} {i}" for i, p in enumerate(POOLS)]
    gen += [
        "// float4(firstMember, memberCount, rotate_s, flag) per pool; pool 0 = day timeline, no members",
        "static const float4 POOL[NPOOLS] = {",
    ]
    row = [f"float4({a}.0, {n}.0, {r:.3f}, {fl}.0)" for a, n, r, fl in pool_rows]
    gen += ["  " + ", ".join(row[i:i + 4]) + "," for i in range(0, len(row), 4)]
    gen[-1] = gen[-1].rstrip(",")
    gen += ["};", "// 1 = oneshot pool (member from R.B, frames from the playhead), 0 = loop pool (rotates by seed)",
            "static const float POOL_ONESHOT[NPOOLS] = {"]
    row = [f"{1 if p.kind == 'oneshot' else 0}.0" for p in POOLS]
    gen += ["  " + ", ".join(row[i:i + 16]) + "," for i in range(0, len(row), 16)]
    gen[-1] = gen[-1].rstrip(",")
    gen += ["};", "// float4(firstFrame, frameCount, start_s, len_s) per member, pools' members back to back",
            "static const float4 MEMBER[NMEMBERS] = {"]
    row = [f"float4({a}.0, {n}.0, {sec(st)}, {sec(ln)})" for a, n, st, ln in member_rows]
    gen += ["  " + ", ".join(row[i:i + 4]) + "," for i in range(0, len(row), 4)]
    gen[-1] = gen[-1].rstrip(",")
    gen += ["};", "// float2(end_s, cell * 2 + mirror), member frames back to back on one time axis",
            "static const float2 MFR[NMFR] = {"]
    row = [f"float2({sec(e)}, {c * 2 + int(m)}.0)" for e, c, m in mfr]
    gen += ["  " + ", ".join(row[i:i + 6]) + "," for i in range(0, len(row), 6)]
    gen[-1] = gen[-1].rstrip(",")
    gen += ["};"]

    gen += ["// ctrl_core variants (atlas X/Y, size W/H; DX/DY = offset in ctrl_core). Every image of a key",
            "// covers the same rect and has the same alpha: draw it INSTEAD of the ctrl_core texels in",
            "// that rect, not over them (the rects include partial-alpha well fringes)."]
    for key, items in variants.items():
        k = key.upper()
        (w0, h0), (dx, dy) = items[0][0].size, items[0][1]
        gen += [f"#define VAR_{k}_N {len(items)}", f"#define VAR_{k}_DX {dx}", f"#define VAR_{k}_DY {dy}",
                f"#define VAR_{k}_W {w0}", f"#define VAR_{k}_H {h0}"]
        for i, (im, _off) in enumerate(items):
            x, y = var_pos[(key, i)]
            gen += [f"#define VAR_{k}_{i}_X {x}", f"#define VAR_{k}_{i}_Y {y}",
                    f"#define VAR_{k}_{i}_W {im.width}", f"#define VAR_{k}_{i}_H {im.height}"]
    gen += ["// \"+N\" helper tags, N = TAG_N0..TAG_N1 left to right, TAG_W x TAG_H each",
            f"#define TAG_X {tag_x}", f"#define TAG_Y {tag_y}", f"#define TAG_W {tag_w}", f"#define TAG_H {tag_h}",
            f"#define TAG_N0 {TAG_N0}", f"#define TAG_N1 {TAG_N1}"]
    gen += glowkernel.hlsl_lines(GLOW_NTAPS)
    gen += protocol.hlsl_lines()

    tpl = args.template.read_text(encoding="ascii")
    assert tpl.count("//@@GENERATED@@") == 1
    hlsl = tpl.replace("//@@GENERATED@@", "\n".join(gen))
    hlsl.encode("ascii")
    (out_dir / "clawdtron.hlsl").write_text(hlsl, encoding="ascii", newline="\n")
    args.hooks_dir.mkdir(parents=True, exist_ok=True)
    (args.hooks_dir / "clawd-pools.sh").write_text(pools_sh(member_ms), encoding="ascii", newline="\n")

    sched = {
        "atlas": png.name, "atlas_w": W, "atlas_h": H, "cols": COLS, "cell": CELL,
        "cycle_ms": total_ms, "walk_step": WALK_STEP, "base": base,
        "segments": [list(s) for s in segs], "frames": [[e, c, int(m)] for e, c, m in frames],
        "pebble": [peb_x, peb_y, PEBBLE_SZ],
        "badge": [badge_x, badge_y, badge_img.width, badge_img.height], "badge_variant": BADGE_VARIANT,
        "louvers": [louver_x, louver_y, louver_img.width, louver_img.height],
        "ctrl": [ctrl_x, ctrl_y, ctrl_img.width, ctrl_img.height],
        "led_sockets": sockets,
        "sticker": {"x0": stk_x0, "y0": stk_y0, "cell": STICKER_CELL, "pad": STICKER_PAD},
        "animations": used,
        "pools": [
            {"id": i, "name": p.name, "kind": p.kind, "first_member": r[0], "members": r[1],
             "rotate_s": r[2], "flag": r[3], "clips": [list(m) for m in p.members]}
            for i, (p, r) in enumerate(zip(POOLS, pool_rows))
        ],
        "members": [list(r) for r in member_rows],
        "member_frames": [[e, c, int(m)] for e, c, m in mfr],
        "variants": {key: [{"atlas": list(var_pos[(key, i)]), "offset": list(off), "size": list(im.size)}
                           for i, (im, off) in enumerate(items)] for key, items in variants.items()},
        "tags": {"x": tag_x, "y": tag_y, "w": tag_w, "h": tag_h, "n": [TAG_N0, TAG_N1]},
    }
    if LOUVER_METER:
        sched["louver_glow"] = [glow_x, glow_y, glow_img.width, glow_img.height]
    (out_dir / "clawdtron-schedule.json").write_text(json.dumps(sched), encoding="ascii")
    walk_ms = sum(s[0] - (segs[i - 1][0] if i else 0) for i, s in enumerate(segs) if s[3] == WALK)
    print(
        f"wrote {png.name} {W}x{H} cells={ncell} segs={len(segs)} frames={len(frames)} "
        f"total={total_ms}ms (walking {walk_ms}ms) badge={BADGE_VARIANT}{badge_img.size} meter={int(bool(LOUVER_METER))} louvers={louver_img.size} "
        f"ctrl={ctrl_img.size} anims={len(used)} pools={len(pool_rows)} members={len(member_rows)} "
        f"mfr={len(mfr)} icb={icb}/{ICB_LIMIT}"
    )


if __name__ == "__main__":
    main()
