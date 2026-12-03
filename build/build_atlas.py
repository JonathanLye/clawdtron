"""Build the clawdtron atlas PNG, the generated shader and the schedule JSON.

usage (from the repo root):
  uv run -q --with pillow --with numpy python -I build/build_atlas.py assets shaders [--font <ttf>] [--template <path>]

The atlas holds the Clawd animation cells (a walking "day" timeline plus 10 Claude Code
states) and the baked hardware: a tileable plastic pebble texture, the nameplate, the
speaker louvers, the control cluster and two emoji stickers. The cell coordinates and
timelines are written into the template's //@@GENERATED@@ slot.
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

import materials

COLS = 32
CELL = 40
SCALE_HINT = 1.25
STICKER_CELL, STICKER_PAD = 96, 3
PEBBLE_SZ = 256
PEBBLE_PAD = 2

WALK_FULL_S = 14.5
WALK_STEP = 3
DUST = (176, 170, 162, 255)

WALK, STOP, BUSY, SLEEP = 0, 1, 2, 3
HOME, LEFT, RIGHT = 0.5, 0.0, 1.0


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

# Keep order in exact sync with ~/.claude/hooks/clawd-state.sh
STATES = [
    ("think", STOP, [("190", 2), ("036", 1)]),
    ("run", BUSY, [("018", 3), ("174", 1)]),
    ("edit", BUSY, [("173", 5), ("227", 1)]),
    ("read", STOP, [("177", 1)]),
    ("web", BUSY, [("207", 1)]),
    ("wait", STOP, [("094", 1), ("076", 2)]),
    ("done", STOP, [("193", 1), ("062", 2)]),
    ("error", STOP, [("230", 1), ("101", 1)]),
    ("team", BUSY, [("271", 1)]),
    ("tidy", STOP, [("135", 1)]),
]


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


def build_states(assets: Path, cells: Cells):
    rows, sframes, t = [], [], 0
    for _name, flag, actions in STATES:
        start = t
        for nnn, loops in actions:
            ims, durs = sheet_frames(assets, nnn)
            ids = [cells.add(im) for im in ims]
            for _ in range(loops):
                for c, d in zip(ids, durs):
                    t += d
                    sframes.append((t, c, False))
        rows.append((start, t - start, flag))
    return rows, sframes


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
    args = parser.parse_args()

    assets, out_dir = args.assets_dir, args.out_dir
    font = args.font or (assets / "font.ttf")
    if not font.is_file():
        sys.exit(f"font not found: {font}\n"
                 "Put a TTF there or pass --font. The shipped atlas was built with Maple Mono NF CN Medium.")
    out_dir.mkdir(parents=True, exist_ok=True)

    cells = Cells()
    base, segs, frames, used = build_timeline(assets, cells)
    st_rows, st_frames = build_states(assets, cells)
    ncell = len(cells.images)
    frame_rows = (ncell + COLS - 1) // COLS

    # Bake photorealistic hardware assets
    pebble = materials.make_pebble_tile(PEBBLE_SZ, seed=42)
    pebble_wrapped = _tile_with_wrap_apron(pebble, PEBBLE_PAD)
    badge_img = materials.make_badge_plate(font, SCALE_HINT)
    louver_img = materials.make_ctrl_louvers(SCALE_HINT)
    ctrl_img, sockets = materials.make_ctrl_core(font, SCALE_HINT)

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
    #     row 1: badge_img, louver_img, ctrl_img (with 8px gaps)
    #     row 2: stickers (cherry, star) at y_stk
    peb_box_x, peb_box_y = 0, y_band
    peb_x, peb_y = peb_box_x + PEBBLE_PAD, peb_box_y + PEBBLE_PAD

    hw_x0 = pebble_wrapped.width + 8
    hw_y0 = y_band + 2
    badge_x, badge_y = hw_x0, hw_y0
    louver_x, louver_y = badge_x + badge_img.width + 8, hw_y0
    ctrl_x, ctrl_y = louver_x + louver_img.width + 8, hw_y0
    assert ctrl_x + ctrl_img.width <= W, "hardware row overflow"

    stk_x0 = hw_x0
    stk_y0 = hw_y0 + max(badge_img.height, louver_img.height, ctrl_img.height) + 12

    H = max(peb_box_y + pebble_wrapped.height, stk_y0 + STICKER_CELL) + 2
    assert W <= 4096 and H <= 4096

    atlas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    for i, c in enumerate(cells.images):
        atlas.alpha_composite(c, ((i % COLS) * CELL, (i // COLS) * CELL))
    atlas.paste(pebble_wrapped, (peb_box_x, peb_box_y))
    atlas.alpha_composite(badge_img, (badge_x, badge_y))
    atlas.alpha_composite(louver_img, (louver_x, louver_y))
    atlas.alpha_composite(ctrl_img, (ctrl_x, ctrl_y))
    for i, s in enumerate(stickers):
        atlas.alpha_composite(s, (stk_x0 + i * STICKER_CELL + STICKER_PAD, stk_y0 + STICKER_PAD))

    png = out_dir / "clawdtron-atlas.png"
    atlas.save(png)

    total_ms = segs[-1][0]
    assert all(a[0] < b[0] for a, b in zip(segs, segs[1:])) and all(a[0] < b[0] for a, b in zip(frames, frames[1:]))
    ends = {f[0] for f in frames}
    assert all(s[0] in ends for s in segs if s[3] != WALK)
    seg_bits = max(1, (len(segs) - 1).bit_length())
    fr_bits = max(1, (len(frames) - 1).bit_length())
    assert len(segs) + len(frames) + len(st_rows) + len(st_frames) <= 4096, "immediate constant buffer limit"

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

    sfr_bits = max(1, (len(st_frames) - 1).bit_length())
    assert all(a[0] < b[0] for a, b in zip(st_frames, st_frames[1:]))
    gen += [
        f"// Claude states 1..{len(st_rows)}: " + ", ".join(f"{i + 1} {s[0]}" for i, s in enumerate(STATES)),
        f"#define CLAWD_STATES {len(st_rows)}", f"#define CLAWD_SFRS {len(st_frames)}",
        f"#define CLAWD_SFR_BITS {sfr_bits}",
        "// float3(start_s, len_s, flag) per state",
        "static const float3 CLAWD_ST[CLAWD_STATES] = {",
        "  " + ", ".join(f"float3({sec(a)}, {sec(b)}, {fl}.0)" for a, b, fl in st_rows),
        "};", "// float2(end_s, cell * 2 + mirror), all states back to back",
        "static const float2 CLAWD_SFR[CLAWD_SFRS] = {",
    ]
    row = [f"float2({sec(e)}, {c * 2 + int(m)}.0)" for e, c, m in st_frames]
    gen += ["  " + ", ".join(row[i:i + 6]) + "," for i in range(0, len(row), 6)]
    gen[-1] = gen[-1].rstrip(",")
    gen += ["};"]

    tpl = args.template.read_text(encoding="ascii")
    assert tpl.count("//@@GENERATED@@") == 1
    hlsl = tpl.replace("//@@GENERATED@@", "\n".join(gen))
    hlsl.encode("ascii")
    (out_dir / "clawdtron.hlsl").write_text(hlsl, encoding="ascii", newline="\n")

    sched = {
        "atlas": png.name, "atlas_w": W, "atlas_h": H, "cols": COLS, "cell": CELL,
        "cycle_ms": total_ms, "walk_step": WALK_STEP, "base": base,
        "segments": [list(s) for s in segs], "frames": [[e, c, int(m)] for e, c, m in frames],
        "pebble": [peb_x, peb_y, PEBBLE_SZ],
        "badge": [badge_x, badge_y, badge_img.width, badge_img.height],
        "louvers": [louver_x, louver_y, louver_img.width, louver_img.height],
        "ctrl": [ctrl_x, ctrl_y, ctrl_img.width, ctrl_img.height],
        "led_sockets": sockets,
        "sticker": {"x0": stk_x0, "y0": stk_y0, "cell": STICKER_CELL, "pad": STICKER_PAD},
        "animations": used,
        "states": [
            {"n": i + 1, "name": s[0], "start_ms": r[0], "len_ms": r[1], "flag": r[2]}
            for i, (s, r) in enumerate(zip(STATES, st_rows))
        ],
        "state_frames": [[e, c, int(m)] for e, c, m in st_frames],
    }
    (out_dir / "clawdtron-schedule.json").write_text(json.dumps(sched), encoding="ascii")
    walk_ms = sum(s[0] - (segs[i - 1][0] if i else 0) for i, s in enumerate(segs) if s[3] == WALK)
    print(
        f"wrote {png.name} {W}x{H} cells={ncell} segs={len(segs)} frames={len(frames)} "
        f"total={total_ms}ms (walking {walk_ms}ms) badge={badge_img.size} louvers={louver_img.size} "
        f"ctrl={ctrl_img.size} anims={len(used)}"
    )


if __name__ == "__main__":
    main()
