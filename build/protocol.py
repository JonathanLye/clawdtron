"""Channel protocol v2: what tmux paints on its last status row and the shader reads back.

The row starts with the marker (MARK_CELLS cells of MARK_RGB), then one group of GROUP_CELLS
cells per entry of GROUPS. Each group is one colour: R is the group's signature, G and B each
carry a value 0..63. All three channels use the same 4*v+2 code, so any channel may come back
off by one (the shader tolerates < CHANNEL_TOL = 1.6) and still decodes, and nothing aliases:
signatures are 4 apart and the marker's R (0x0a) is the code for 2.

  group  sig  G                                   B
  scene  0e   animation pool, high 6 bits         pool, low 6 bits (pool 0..4095)
  rand   12   random seed 0..63                   one-shot member 0..63
  play   16   frame 0..62, 63 = shader plays      degauss wobble 0..63
  hw     1a   pwr | act<<2 | switch<<4            effort 0..5 (0 unknown)
  team   1e   helpers 0..31 | leaving<<5          helper frame 0..62, 63 = none
  meter  22   context use 0..63                   reserved

The shader measures the cell width itself: on the marker row it bisects for the first pixel
right of the marker (the marker starts at x = 0, so that edge is MARK_CELLS cells wide) and
samples each group at its centre. sim_find_cell_width / sim_read_channel mirror that code.

build_atlas.py writes hlsl_lines() into the shader; tmux/clawdtron.tmux.conf must hold
status_format() and DEFAULTS (both checked by build/tests/test_protocol.py).
"""
from __future__ import annotations

from typing import Callable, Sequence, Union

SIG = {"mark": 0x0a, "scene": 0x0e, "rand": 0x12, "play": 0x16, "hw": 0x1a, "team": 0x1e, "meter": 0x22}
GROUPS = ["scene", "rand", "play", "hw", "team", "meter"]
MARK_CELLS = 2
GROUP_CELLS = 4
MARK_RGB = (0x0a, 0x06, 0x03)
CHANNEL_TOL = 1.6     # shader: |channel * 255 - expected| < CHANNEL_TOL, i.e. +-1 in 8 bits

MARK_X_DIP = 4.0      # where the row search probes for the marker
SEARCH_DIP = 64.0     # the cell-width bisection runs over [MARK_X_DIP, SEARCH_DIP] * Scale
SEARCH_STEPS = 7      # enough for 1 px at Scale <= 2.13 (60 * Scale <= 2^7)

# Effort levels in the hw group's B channel; 0 = unknown.
EFFORTS = ["unknown", "low", "medium", "high", "xhigh", "max"]


def encode(sig: int, g: int, b: int) -> str:
    assert 0 <= g < 64 and 0 <= b < 64, (g, b)
    return "#%02x%02x%02x" % (sig, 4 * g + 2, 4 * b + 2)


def _code(c: int) -> int | None:
    """4*v+1 .. 4*v+3 -> v; 4*v (between two codes) or out of range -> None."""
    return c // 4 if 0 <= c <= 255 and c % 4 else None


def decode(rgb) -> tuple[int, int, int] | None:
    """(sig, g, b) for one of our colours, else None. Every channel tolerates +-1."""
    r, g, b = (_code(int(c)) for c in rgb[:3])
    if r is None or g is None or b is None or 4 * r + 2 not in SIG.values():
        return None
    return 4 * r + 2, g, b


def is_marker(rgb) -> bool:
    """The shader's marker test: every channel within CHANNEL_TOL of MARK_RGB."""
    return all(abs(int(c) - m) < CHANNEL_TOL for c, m in zip(rgb[:3], MARK_RGB))


def pack_hw(pwr: int, act: int, switch: int, effort: int) -> tuple[int, int]:
    """pwr 0 standby amber / 1 green / 2 amber fast blink; act 0 off / 1 busy / 2 red;
    switch 0/1; effort 0 unknown, 1..5 = low, medium, high, xhigh, max."""
    assert 0 <= pwr < 4 and 0 <= act < 4 and switch in (0, 1) and 0 <= effort < 8
    return pwr | act << 2 | switch << 4, effort


def unpack_hw(g: int, b: int) -> dict:
    return {"pwr": g & 3, "act": (g >> 2) & 3, "switch": (g >> 4) & 1, "effort": b}


def pack_team(count: int, leaving: bool, frame: int) -> tuple[int, int]:
    """count 0..31 helpers; leaving = a helper is on its way out; frame 0..62 of the helper
    walking in or out, 63 = none."""
    assert 0 <= count < 32 and 0 <= frame < 64
    return count | int(bool(leaving)) << 5, frame


def unpack_team(g: int, b: int) -> dict:
    return {"count": g & 31, "leaving": bool(g >> 5), "frame": b}


# Global defaults in tmux.conf = what the shader assumes when a group is missing ("no tmux").
DEFAULTS = {
    "scene": encode(SIG["scene"], 0, 0),
    "rand": encode(SIG["rand"], 0, 0),
    "play": encode(SIG["play"], 63, 0),
    "hw": encode(SIG["hw"], 0, 0),
    "team": encode(SIG["team"], 0, 63),
    "meter": encode(SIG["meter"], 0, 0),
}


def _default_gb(name: str) -> tuple[int, int]:
    _, g, b = decode(tuple(int(DEFAULTS[name][i:i + 2], 16) for i in (1, 3, 5)))
    return g, b


def _fields(name: str, g: int, b: int) -> dict:
    """The shader's Channel fields for one group (same names as the HLSL struct)."""
    if name == "scene":
        return {"scene": g * 64 + b}
    if name == "rand":
        return {"seed": g, "member": b}
    if name == "play":
        return {"frame": g, "wobble": b}
    if name == "hw":
        return {"pwr": g & 3, "act": (g >> 2) & 3, "sw": (g >> 4) & 1, "effort": b}
    if name == "team":
        return {"team": g & 31, "leaving": g >> 5, "teamFrame": b}
    if name == "meter":
        return {"meter": g}
    raise KeyError(name)


CHANNEL_DEFAULTS = {"found": 0, "cellW": 0}
for _n in GROUPS:
    CHANNEL_DEFAULTS.update(_fields(_n, *_default_gb(_n)))


def status_format() -> str:
    """tmux status-format[4]: marker, then one pane-option colour per group."""
    return ("#[bg=#%02x%02x%02x]" % MARK_RGB + " " * MARK_CELLS
            + "".join(f"#[bg=#{{@clawd_{n}}}]" + " " * GROUP_CELLS for n in GROUPS) + "#[default]")


# ---------- mirror of the shader's readChannel (after the marker row is found) ----------
def mark_probe_x(scale: float) -> int:
    return int(MARK_X_DIP * scale)


def group_x(k: int, cell_w: float) -> int:
    """Pixel x where the shader samples group k: the centre of its GROUP_CELLS cells."""
    return int((MARK_CELLS + GROUP_CELLS * k + GROUP_CELLS // 2) * cell_w)


Row = Union[Sequence[tuple], Callable[[int], tuple]]


def _loader(row: Row, width: int | None) -> tuple[Callable[[int], tuple], int]:
    """A row of pixels (list of rgb) or a load(x) callable -> (load, width)."""
    if callable(row):
        assert width is not None, "width is required with a load callable"
        return row, width
    pixels = list(row)
    n = len(pixels) if width is None else width
    return (lambda x: pixels[max(0, min(len(pixels) - 1, x))]), n


def sim_find_cell_width(row: Row, scale: float, width: int | None = None) -> float:
    """Bisect for the first non-marker pixel right of the probe; the marker is MARK_CELLS wide.
    `row` is the marker row's pixels (rgb tuples) or a load(x) callable like shaderTexture.Load."""
    load, width = _loader(row, width)
    lo = max(0, min(width - 1, mark_probe_x(scale)))
    hi = max(lo, min(width - 1, int(SEARCH_DIP * scale)))
    for _ in range(SEARCH_STEPS):
        if hi - lo <= 1:
            break
        mid = (lo + hi) // 2
        if is_marker(load(mid)):
            lo = mid
        else:
            hi = mid
    return hi / MARK_CELLS


def _shader_group(rgb, sig: int, dflt: tuple[int, int]) -> tuple[int, int]:
    """readGroup: R within CHANNEL_TOL of the signature, then floor(c / 4) on G and B, else the default."""
    if abs(int(rgb[0]) - sig) >= CHANNEL_TOL:
        return dflt
    return int(rgb[1]) // 4, int(rgb[2]) // 4


def sim_read_channel(row: Row | None, scale: float, width: int | None = None) -> dict:
    """readChannel for a marker row (pixels or load callable) or no marker row (None)."""
    ch = dict(CHANNEL_DEFAULTS)
    if row is None:
        return ch
    load, width = _loader(row, width)
    ch["found"] = 1
    ch["cellW"] = sim_find_cell_width(load, scale, width)
    for k, n in enumerate(GROUPS):
        x = max(0, min(width - 1, group_x(k, ch["cellW"])))
        ch.update(_fields(n, *_shader_group(load(x), SIG[n], _default_gb(n))))
    return ch


def hlsl_lines() -> list[str]:
    """#defines for the shader's generated block."""
    out = [
        "// channel v2 (build/protocol.py; tmux/clawdtron.tmux.conf paints it)",
        "#define MARK_RGB float3(%.1f, %.1f, %.1f)" % MARK_RGB,
        f"#define MARK_X_DIP {MARK_X_DIP:.1f}",
        f"#define CHANNEL_TOL {CHANNEL_TOL:.1f}",
        f"#define MARK_CELLS {MARK_CELLS}",
        f"#define GROUP_CELLS {GROUP_CELLS}",
        f"#define CELLW_SEARCH_DIP {SEARCH_DIP:.1f}",
        f"#define CELLW_SEARCH_STEPS {SEARCH_STEPS}",
    ]
    for k, n in enumerate(GROUPS):
        g, b = _default_gb(n)
        out += [f"#define GRP_{n.upper()} {k}", f"#define SIG_{n.upper()} {SIG[n]}.0",
                f"#define DFLT_{n.upper()} float2({g}.0, {b}.0)"]
    return out
