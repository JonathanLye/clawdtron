"""Glow taps for clawdtron.hlsl: today's 5x5 bilinear glow kernel with fewer fetches.

The reference is the glow the shader shipped with: 5x5 taps at (i-2, j-2) * GLOW_SPREAD * Scale px,
Gaussian weights with sigma GLOW_SIGMA_TAPS (in tap steps), normalized. The sampler is linear, so
each tap is a bilinear fetch that spreads its weight over up to 2x2 texels. Kernels here are those
texel weights on a square grid centred on the sample point (phase = where the sample point sits
inside its texel, in texels; (0, 0) is a texel centre).

A fitted table is a list of (dx, dy, weight): offsets in units of GLOW_SPREAD * Scale px, so one
table serves every Scale, weights summing to 1. build_atlas.py writes it into the shader as
GLOW_TAP[GLOW_NTAPS].

Why the offsets stay on the reference lattice and the table cannot be much smaller than 25:
at Scale 2.0 the reference taps are 2.5 px apart, so a bilinear footprint (2 texels wide) can
overlap at most one of them. A fetch off the lattice puts weight on texels the reference leaves
empty at that scale. So N fetches can match at most the N heaviest reference taps, and the L1
error is at least twice the weight of the taps left out. Dropping the four (+-2, +-2) corners
leaves out 0.020 (L1 about 0.04); dropping anything more leaves out at least 0.037 (L1 >= 0.075).
fit_taps keeps whole symmetric groups of lattice taps, heaviest first, and least-squares their
weights over the four test scales.
"""
from __future__ import annotations

import math

import numpy as np

GLOW_SPREAD = 1.25       # must match GLOW_SPREAD in clawdtron.template.hlsl (a test checks it)
GLOW_SIGMA_TAPS = 1.10   # softness of the reference kernel, in tap steps
GLOW_TAPS = 5            # reference taps per side
FIT_SCALES = (1.0, 1.25, 1.5, 2.0)
WEIGHT_DECIMALS = 6

_HALF = (GLOW_TAPS - 1) // 2


def _radius(scale: float) -> int:
    return int(math.ceil(_HALF * GLOW_SPREAD * scale)) + 2


def effective_kernel(taps, scale: float, phase: tuple[float, float] = (0.0, 0.0)) -> np.ndarray:
    """Texel weights of a tap table at one Scale: each tap is spread bilinearly, as the sampler does.

    Returns a (2R+1, 2R+1) array indexed [y, x], centre texel at [R, R]. Not normalized."""
    r = _radius(scale)
    k = np.zeros((2 * r + 1, 2 * r + 1))
    unit = GLOW_SPREAD * scale
    for dx, dy, w in taps:
        x = dx * unit + phase[0]
        y = dy * unit + phase[1]
        x0, y0 = math.floor(x), math.floor(y)
        fx, fy = x - x0, y - y0
        for ox, wx in ((0, 1.0 - fx), (1, fx)):
            for oy, wy in ((0, 1.0 - fy), (1, fy)):
                if wx * wy == 0.0:
                    continue
                ix, iy = x0 + ox + r, y0 + oy + r
                if not (0 <= ix <= 2 * r and 0 <= iy <= 2 * r):
                    raise ValueError(f"tap ({dx}, {dy}) falls outside the {2 * r + 1}-texel grid")
                k[iy, ix] += w * wx * wy
    return k


def reference_taps() -> list[tuple[float, float, float]]:
    """Today's 5x5 taps with normalized Gaussian weights."""
    taps = []
    for i in range(GLOW_TAPS):
        for j in range(GLOW_TAPS):
            dx, dy = float(i - _HALF), float(j - _HALF)
            taps.append((dx, dy, math.exp(-0.5 * (dx * dx + dy * dy) / (GLOW_SIGMA_TAPS ** 2))))
    total = sum(w for _, _, w in taps)
    return [(dx, dy, w / total) for dx, dy, w in taps]


def reference_kernel(scale: float, phase: tuple[float, float] = (0.0, 0.0)) -> np.ndarray:
    """Texel weights of today's 5x5 glow at one Scale (sums to 1)."""
    return effective_kernel(reference_taps(), scale, phase)


def _groups() -> list[list[tuple[float, float]]]:
    """Reference lattice offsets grouped by symmetry (mirror in x, mirror in y, swap x/y),
    heaviest reference weight per tap first."""
    by_key: dict[tuple[int, int], list[tuple[float, float]]] = {}
    for i in range(-_HALF, _HALF + 1):
        for j in range(-_HALF, _HALF + 1):
            key = tuple(sorted((abs(i), abs(j))))
            by_key.setdefault(key, []).append((float(i), float(j)))
    keys = sorted(by_key, key=lambda k: (k[0] ** 2 + k[1] ** 2, k))
    return [by_key[k] for k in keys]


def fit_taps(n_taps: int) -> list[tuple[float, float, float]]:
    """The n_taps-tap table closest to the reference over FIT_SCALES.

    n_taps must be a whole number of symmetry groups (1, 5, 9, 13, 21 or 25). Weights are rounded
    to WEIGHT_DECIMALS and sum to 1 (the centre tap takes the rounding remainder)."""
    groups, chosen, count = _groups(), [], 0
    for g in groups:
        if count == n_taps:
            break
        chosen.append(g)
        count += len(g)
    if count != n_taps:
        sizes = [sum(len(g) for g in groups[:k]) for k in range(1, len(groups) + 1)]
        raise ValueError(f"n_taps must be one of {sizes}, got {n_taps}")

    cols, target = [], []
    for s in FIT_SCALES:
        target.append(reference_kernel(s).ravel())
        cols.append(np.stack([effective_kernel([(x, y, 1.0) for x, y in g], s).ravel() for g in chosen], 1))
    w, *_ = np.linalg.lstsq(np.concatenate(cols), np.concatenate(target), rcond=None)
    w = w / sum(wi * len(g) for wi, g in zip(w, chosen))

    taps = [(x, y, round(float(wi), WEIGHT_DECIMALS)) for wi, g in zip(w, chosen) for x, y in g]
    rest = sum(t[2] for t in taps[1:])
    taps[0] = (taps[0][0], taps[0][1], round(1.0 - rest, WEIGHT_DECIMALS))
    return taps


def hlsl_lines(n_taps: int) -> list[str]:
    """GLOW_NTAPS and the GLOW_TAP table for the shader's generated block (ASCII)."""
    taps = fit_taps(n_taps)
    rows = [f"float3({dx:.1f}, {dy:.1f}, {w:.{WEIGHT_DECIMALS}f})" for dx, dy, w in taps]
    out = [
        f"// glow: {n_taps} bilinear taps fitted to the 5x5 kernel (build/glowkernel.py)",
        f"#define GLOW_NTAPS {n_taps}",
        "// float3(dx, dy, weight): offset in GLOW_SPREAD * Scale px, weights sum to 1",
        "static const float3 GLOW_TAP[GLOW_NTAPS] = {",
    ]
    out += ["  " + ", ".join(rows[i:i + 4]) + "," for i in range(0, len(rows), 4)]
    out[-1] = out[-1].rstrip(",")
    out += ["};"]
    return out
