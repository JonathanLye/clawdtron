"""Clawd 400 GIFs -> 40 px tall RGBA sprite strips (assets/sheets/NNN.png).

The GIFs are 480x480: 40x40 pixel art upscaled 12x with nearest neighbour. Downsampling takes the
pixel at the centre of every 12x12 block and refuses a GIF whose blocks are not uniform (so a GIF
that was not made that way fails loudly instead of producing a smeared sheet).

Command line (run it with `python -I`; ZIPDIR is the unzipped clawd-400.zip, see fetch_clawd400.sh):

    gif2sheet.py verify ZIPDIR ASSETS             re-convert every shipped sheet, report differences
    gif2sheet.py add ZIPDIR ASSETS METASRC NNN..  write sheets/NNN.png + meta/NNN.json for new clips

METASRC is a directory of the upstream per-clip JSON (api/gifs/NNN.json). Those files are what
assets/meta/*.json already are, byte for byte; `add` checks them against the zip's manifest.json and
the GIF itself (number, slug, frame count, durations) before copying them.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageSequence

CELL = 40
SCALE = 12
SIZE = CELL * SCALE


def gif_to_sheet(gif: Path, nnn: str, slug: str | None = None):
    """Returns (strip, meta): a CELL-tall horizontal RGBA strip and {"n", "slug", "frames"}."""
    cells, durs = [], []
    with Image.open(gif) as im:
        if im.size != (SIZE, SIZE):
            raise ValueError(f"{gif}: expected {SIZE}x{SIZE}, got {im.size}")
        for fr in ImageSequence.Iterator(im):
            durs.append(int(fr.info.get("duration", 0)))
            a = np.asarray(fr.convert("RGBA"))
            blocks = a.reshape(CELL, SCALE, CELL, SCALE, 4).transpose(0, 2, 1, 3, 4)  # y, x, dy, dx, c
            centre = blocks[:, :, SCALE // 2, SCALE // 2, :]
            clear = blocks[..., 3] == 0
            same = (blocks == centre[:, :, None, None, :]).all(axis=-1) | (clear & (centre[:, :, None, None, 3] == 0))
            if not same.all():
                y, x = np.argwhere(~same.all(axis=(2, 3)))[0]
                raise ValueError(f"{gif}: frame {len(cells)}: 12x12 block at ({x}, {y}) is not uniform")
            cells.append(centre)  # transparent pixels keep the palette colour Pillow gives them (magenta, alpha 0)
    strip = Image.fromarray(np.concatenate(cells, axis=1), "RGBA")
    meta = {"n": nnn, "slug": slug, "frames": {"count": len(cells), "durations_ms": durs}}
    return strip, meta


def _manifest(zipdir: Path) -> dict[int, dict]:
    return {m["n"]: m for m in json.loads((zipdir / "manifest.json").read_text(encoding="utf-8"))}


def _same_pixels(a: Image.Image, b: Image.Image):
    """(alpha_equal, rgb_equal_where_opaque, rgba_equal_exactly)"""
    x, y = np.asarray(a.convert("RGBA")), np.asarray(b.convert("RGBA"))
    if x.shape != y.shape:
        return False, False, False
    alpha = bool((x[..., 3] == y[..., 3]).all())
    op = x[..., 3] > 0
    return alpha, alpha and bool((x[op] == y[op]).all()), bool((x == y).all())


def verify(zipdir: Path, assets: Path) -> int:
    man = _manifest(zipdir)
    bad = 0
    sheets = sorted((assets / "sheets").glob("*.png"))
    for p in sheets:
        n = int(p.stem)
        strip, meta = gif_to_sheet(zipdir / man[n]["file"], p.stem)
        alpha, rgb, exact = _same_pixels(strip, Image.open(p))
        durs = man[n]["durations_ms"]
        mp = assets / "meta" / f"{p.stem}.json"
        mdurs = json.loads(mp.read_text(encoding="utf-8"))["frames"]["durations_ms"] if mp.exists() else None
        ok = exact and meta["frames"]["durations_ms"] == durs and (mdurs is None or mdurs == durs)
        if not ok:
            bad += 1
            print(f"DIFF {p.stem}: alpha={alpha} rgb(opaque)={rgb} exact={exact} "
                  f"gif_durs==manifest={meta['frames']['durations_ms'] == durs} meta_durs==manifest={mdurs == durs}")
    print(f"{len(sheets) - bad}/{len(sheets)} shipped sheets reproduced exactly")
    return 1 if bad else 0


def add(zipdir: Path, assets: Path, metasrc: Path, numbers: list[str]) -> int:
    man = _manifest(zipdir)
    for nnn in numbers:
        n = int(nnn)
        m = man[n]
        strip, meta = gif_to_sheet(zipdir / m["file"], nnn, m["slug"])
        up_text = (metasrc / f"{nnn}.json").read_text(encoding="utf-8")
        up = json.loads(up_text)
        problems = []
        if up["n"] != n or up["slug"] != m["slug"]:
            problems.append("number/slug")
        if up["frames"]["count"] != meta["frames"]["count"] or up["frames"]["durations_ms"] != meta["frames"]["durations_ms"]:
            problems.append("frames/durations vs GIF")
        if m["durations_ms"] != meta["frames"]["durations_ms"]:
            problems.append("durations vs manifest")
        if json.dumps(up, ensure_ascii=False, indent=1) != up_text:
            problems.append("meta formatting differs from the shipped style")
        if problems:
            print(f"{nnn}: refused ({', '.join(problems)})")
            return 1
        strip.save(assets / "sheets" / f"{nnn}.png", optimize=True)
        (assets / "meta" / f"{nnn}.json").write_text(up_text, encoding="utf-8", newline="")
        print(f"{nnn} {m['slug']}: {meta['frames']['count']} frames")
    return 0


def main(argv: list[str]) -> int:
    if len(argv) == 3 and argv[0] == "verify":
        return verify(Path(argv[1]), Path(argv[2]))
    if len(argv) >= 5 and argv[0] == "add":
        return add(Path(argv[1]), Path(argv[2]), Path(argv[3]), argv[4:])
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
