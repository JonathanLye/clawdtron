"""Procedural 4x-supersampled heightfield bakery for the clawdtron CRT hardware sprites.

Generates:
  - "+N" tag for helper Clawds that do not fit: pixel digits 0-9 and '+' on a light vinyl plate
  - Seamless 256x256 injection-molded ABS pebble normal + albedo tile (FFT periodic)
  - 4x-supersampled CLAWDTRON nameplate, three candidate designs (A/B/C, make_badge_plate_v2)
  - 4x-supersampled 3D slanted speaker/cooling louver grille over acoustic mesh, plus the glow
    mask that backlights it as the context meter
  - 4x-supersampled tactile 90s control cluster: Brightness/Contrast knurled thumbwheels,
    Degauss micro-button, metallic-rimmed ACT/PWR LED sockets, mechanical Power Switch.

All baked sprites use a shared top-left studio lighting vector matching clawdtron.template.hlsl
and transparent outer margins so they composite natively onto the live textured beige chin.
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

# Shared lighting vector (matches HLSL BEZEL_LIGHT_DIR)
_L = np.array([-0.26, -0.76, 0.59], dtype=np.float32)
LIGHT_DIR = _L / np.linalg.norm(_L)
_F = np.array([0.42, 0.30, 0.85], dtype=np.float32)
FILL_DIR = _F / np.linalg.norm(_F)
VIEW_DIR = np.array([0.0, 0.0, 1.0], dtype=np.float32)
HALF_VEC = (LIGHT_DIR + VIEW_DIR) / np.linalg.norm(LIGHT_DIR + VIEW_DIR)

# Dimmed studio-lit 90s putty beige (matches HLSL CASING_MID)
BEIGE_ALBEDO = np.array([0.54, 0.505, 0.445], dtype=np.float32)
BEIGE_DARK = np.array([0.36, 0.335, 0.295], dtype=np.float32)
INK_DARK = (46, 42, 36, 220)


def _fft_periodic_noise(size: int, f_lo: float, f_hi: float, rng: np.random.Generator) -> np.ndarray:
    """Generate zero-mean unit-std periodic 2D bandpass noise via FFT."""
    white = rng.standard_normal((size, size)).astype(np.float32)
    spec = np.fft.rfft2(white)
    fy = np.fft.fftfreq(size)[:, None] * size
    fx = np.fft.rfftfreq(size)[None, :] * size
    r = np.hypot(fx, fy)
    # Smooth Gaussian bandpass
    mask = np.zeros_like(r, dtype=np.float32)
    valid = r > 0.5
    log_r = np.log2(np.maximum(r, 1e-6))
    c = 0.5 * (np.log2(f_lo) + np.log2(f_hi))
    w = max(0.35, 0.5 * (np.log2(f_hi) - np.log2(f_lo)))
    mask[valid] = np.exp(-0.5 * ((log_r[valid] - c) / w) ** 2)
    out = np.fft.irfft2(spec * mask, s=(size, size)).astype(np.float32)
    out -= out.mean()
    std = float(out.std())
    return out / (std if std > 1e-6 else 1.0)


def make_pebble_tile(size: int = 256, seed: int = 42) -> Image.Image:
    """Seamless periodic ABS injection-molded pebble texture.

    R, G: tangent-space normal dx, dy centered at 128
    B:    fine warm patina & pebble albedo micro-variation centered at 128
    A:    255
    """
    rng = np.random.default_rng(seed)
    fine = _fft_periodic_noise(size, 22.0, 56.0, rng)
    med = _fft_periodic_noise(size, 8.0, 20.0, rng)
    macro = _fft_periodic_noise(size, 2.0, 5.5, rng)

    # Molded pebble heightfield: crisp fine EDM texture + subtle orange-peel undulation
    h = fine * 0.72 + med * 0.28
    # Periodic central differences (zero edge seam)
    dx = 0.5 * (np.roll(h, -1, axis=1) - np.roll(h, 1, axis=1))
    dy = 0.5 * (np.roll(h, -1, axis=0) - np.roll(h, 1, axis=0))

    # Normalize gradients so std ~ 24-28 in [0..255]
    g_scale = 26.0 / max(float(dx.std()), 1e-5)
    r_ch = np.clip(128.0 + dx * g_scale, 0, 255).astype(np.uint8)
    g_ch = np.clip(128.0 + dy * g_scale, 0, 255).astype(np.uint8)

    albedo_var = fine * 0.45 + med * 0.25 + macro * 0.30
    b_ch = np.clip(128.0 + albedo_var * 24.0, 0, 255).astype(np.uint8)
    a_ch = np.full((size, size), 255, dtype=np.uint8)

    rgba = np.stack([r_ch, g_ch, b_ch, a_ch], axis=-1)
    return Image.fromarray(rgba, mode="RGBA")


def _sdf_rbox(xx: np.ndarray, yy: np.ndarray, cx: float, cy: float, hx: float, hy: float, r: float) -> np.ndarray:
    qx = np.abs(xx - cx) - (hx - r)
    qy = np.abs(yy - cy) - (hy - r)
    return np.hypot(np.maximum(qx, 0.0), np.maximum(qy, 0.0)) + np.minimum(np.maximum(qx, qy), 0.0) - r


def _smoothstep(edge0: float, edge1: float, x: np.ndarray) -> np.ndarray:
    t = np.clip((x - edge0) / (edge1 - edge0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _shade_heightfield(
    h: np.ndarray,
    albedo: np.ndarray,
    roughness: np.ndarray,
    metal: np.ndarray,
    slope_scale: float = 1.0,
    ao_radius: int = 12,
    ao_strength: float = 0.65,
    shadow_steps: int = 10,
    shadow_strength: float = 0.45,
) -> np.ndarray:
    """Physically-inspired 2.5D heightfield renderer with directional shadows & 8-dir AO."""
    # Surface normals via central differences
    dh_dx = np.gradient(h, axis=1) * slope_scale
    dh_dy = np.gradient(h, axis=0) * slope_scale
    inv_len = 1.0 / np.sqrt(dh_dx * dh_dx + dh_dy * dh_dy + 1.0)
    nx = -dh_dx * inv_len
    ny = -dh_dy * inv_len
    nz = inv_len

    # 8-direction horizon AO (captures deep crevice darkening inside wells/louvers)
    H_img, W_img = h.shape
    ao_acc = np.zeros_like(h, dtype=np.float32)
    dirs = [
        (1, 0), (-1, 0), (0, 1), (0, -1),
        (0.707, 0.707), (-0.707, 0.707), (0.707, -0.707), (-0.707, -0.707),
    ]
    radii = [max(2, ao_radius // 4), max(4, ao_radius // 2), ao_radius]
    yy, xx = np.mgrid[0:H_img, 0:W_img]
    for dx_d, dy_d in dirs:
        max_slope = np.zeros_like(h, dtype=np.float32)
        for rad in radii:
            sx = np.clip(np.round(xx + dx_d * rad).astype(np.int32), 0, W_img - 1)
            sy = np.clip(np.round(yy + dy_d * rad).astype(np.int32), 0, H_img - 1)
            dh = h[sy, sx] - h
            slope = np.maximum(0.0, dh / (rad * 0.85))
            max_slope = np.maximum(max_slope, slope)
        ao_acc += max_slope / (1.0 + max_slope)
    ao = 1.0 - ao_strength * np.clip(ao_acc / len(dirs) * 1.45, 0.0, 1.0)

    # Soft directional ray-marched cast shadow toward key light
    occ = np.zeros_like(h, dtype=np.float32)
    if shadow_steps > 0 and shadow_strength > 0.0:
        lx, ly, lz = float(LIGHT_DIR[0]), float(LIGHT_DIR[1]), float(LIGHT_DIR[2])
        for step in range(1, shadow_steps + 1):
            dist = step * 1.65
            sx = np.clip(np.round(xx + lx * dist).astype(np.int32), 0, W_img - 1)
            sy = np.clip(np.round(yy + ly * dist).astype(np.int32), 0, H_img - 1)
            ray_h = h + dist * (lz * 0.42)
            pen = np.clip((h[sy, sx] - ray_h) * 0.45, 0.0, 1.0)
            occ = np.maximum(occ, pen * (1.0 - step / (shadow_steps + 2.0)))
    vis = 1.0 - shadow_strength * occ

    # Key + Fill diffuse lighting
    ndotl = np.clip(nx * LIGHT_DIR[0] + ny * LIGHT_DIR[1] + nz * LIGHT_DIR[2], 0.0, 1.0)
    ndotf = np.clip(nx * FILL_DIR[0] + ny * FILL_DIR[1] + nz * FILL_DIR[2], 0.0, 1.0)

    # Blinn-Phong specular with roughness & metallic Fresnel tint
    ndoth = np.clip(nx * HALF_VEC[0] + ny * HALF_VEC[1] + nz * HALF_VEC[2], 0.0, 1.0)
    shininess = np.clip(2.0 / np.maximum(roughness ** 4, 1e-4) - 2.0, 4.0, 180.0)
    spec_lobe = (ndoth ** shininess) * (0.14 + 0.42 * (1.0 - roughness))
    spec_col = (1.0 - metal[..., None]) * np.array([1.0, 0.97, 0.91], dtype=np.float32) + metal[..., None] * (
        albedo * 1.15
    )

    # Combine warm desk-lamp key + neutral cool room fill + ambient
    key_col = np.array([1.14, 1.07, 0.96], dtype=np.float32)
    fill_col = np.array([0.42, 0.44, 0.48], dtype=np.float32)
    amb_col = np.array([0.34, 0.33, 0.31], dtype=np.float32)

    diff_albedo = albedo * (1.0 - 0.65 * metal[..., None])
    lit = (
        diff_albedo * (amb_col * ao[..., None] + key_col * (ndotl * vis)[..., None] * 0.78 + fill_col * (ndotf * ao)[..., None] * 0.32)
        + spec_col * (spec_lobe * vis * (0.35 + 0.65 * ao))[..., None]
    )
    return np.clip(lit, 0.0, 1.0)


def _downsample_rgba(rgb: np.ndarray, alpha: np.ndarray, out_w: int, out_h: int) -> Image.Image:
    """Premultiply, LANCZOS downsample, and un-premultiply cleanly to avoid edge halos."""
    a = np.clip(alpha, 0.0, 1.0).astype(np.float32)
    pm = np.clip(rgb * a[..., None], 0.0, 1.0)
    pm_u8 = np.concatenate(
        [np.round(pm * 255.0).astype(np.uint8), np.round(a * 255.0).astype(np.uint8)[..., None]],
        axis=-1,
    )
    im = Image.fromarray(pm_u8, mode="RGBA").resize((out_w, out_h), Image.Resampling.LANCZOS)
    arr = np.asarray(im, dtype=np.float32) / 255.0
    out_a = arr[:, :, 3:4]
    # Lanczos rings a little past the shape's edge; drop the leftover 1/255 alpha so the
    # outer border of the nameplate and louvers is really transparent.
    out_a = np.where(out_a <= 1.5 / 255.0, 0.0, out_a)
    safe_a = np.maximum(out_a, 1e-4)
    out_rgb = np.where(out_a > 1e-4, np.clip(arr[:, :, :3] / safe_a, 0.0, 1.0), 0.0)
    out_u8 = np.concatenate(
        [np.round(out_rgb * 255.0).astype(np.uint8), np.round(out_a * 255.0).astype(np.uint8)],
        axis=-1,
    )
    return Image.fromarray(out_u8, mode="RGBA")


# ----------------------------------------------------------------------------------------------
# Nameplate v2 (Task 14 candidates, owner picks one in build_atlas.BADGE_VARIANT)
#   A  graphite anodised plate in the beige pocket, chrome CRT-tube emblem with three orange
#      claw-scratch scanlines, chrome stroke wordmark
#   B  wordmark and a scanline "C" molded into the beige plastic and paint-filled, silkscreen
#      "COLOR MONITOR  CM-96"; transparent outside the features so the live chin shows through
#   C  raised brass-rimmed navy enamel pill, cream disc carrying B's scanline "C" in terracotta
#      paint, heavy cream lettering (the owner's pick, 2026-12-08)
# The wordmark is drawn from centre-line strokes as an exact distance field (not a font), so the
# same glyphs can be raised, debossed or filled. Geometry is in output px at scale 1.25 (the
# shipped size); only B's silkscreen line uses the font.
# ----------------------------------------------------------------------------------------------
_SS = 4  # supersampling of the nameplate bakes


def _fillet(pts, r, closed=False):
    """Round interior corners of a polyline with radius r (units)."""
    if r <= 0 or len(pts) < 3:
        return list(pts) + ([pts[0]] if closed else [])
    P = [np.array(p, dtype=np.float64) for p in pts]
    n = len(P)
    out = []
    idx = range(n) if closed else range(1, n - 1)
    corners = {}
    for i in idx:
        a, b, c = P[i - 1], P[i], P[(i + 1) % n]
        u = a - b
        v = c - b
        lu, lv = np.linalg.norm(u), np.linalg.norm(v)
        u /= lu
        v /= lv
        th = math.acos(max(-1.0, min(1.0, float(u @ v))))
        if th < 1e-3 or abs(th - math.pi) < 1e-3:
            continue
        t = min(r / math.tan(th / 2), 0.5 * lu, 0.5 * lv)
        rr = t * math.tan(th / 2)
        p0 = b + u * t
        p1 = b + v * t
        bis = (u + v) / np.linalg.norm(u + v)
        ctr = b + bis * (rr / math.sin(th / 2))
        a0 = math.atan2(*(p0 - ctr)[::-1])
        a1 = math.atan2(*(p1 - ctr)[::-1])
        da = (a1 - a0 + math.pi) % (2 * math.pi) - math.pi
        corners[i] = [ctr + rr * np.array([math.cos(a0 + da * k / 8), math.sin(a0 + da * k / 8)]) for k in range(9)]
    for i in range(n):
        if i in corners:
            out.extend(corners[i])
        else:
            out.append(P[i])
    if closed:
        out.append(out[0])
    return out


def _glyph_paths(ch, s, R, wide=1.0):
    """Centre-line paths of one wordmark letter (cap height 1). s = half stroke, R = corner radius."""
    W = {"C": 1.18, "L": 0.92, "A": 1.18, "W": 1.62, "D": 1.18, "T": 1.08, "R": 1.14, "O": 1.18, "N": 1.14}[ch] * wide
    t, b, l, r = s, 1 - s, s, W - s
    m = 0.53
    P = []
    if ch == "C":
        P.append(_fillet([(r, t), (l, t), (l, b), (r, b)], R))
    elif ch == "L":
        P.append(_fillet([(l, t), (l, b), (r, b)], R * 0.35))
    elif ch == "A":
        P.append(_fillet([(l, b), (l, t), (r, t), (r, b)], R))
        P.append([(l, m + 0.04), (r, m + 0.04)])
    elif ch == "W":
        P.append(_fillet([(l, t), (l, b), (r, b), (r, t)], R))
        P.append([(W / 2, 0.30), (W / 2, b)])
    elif ch == "D":
        P.append(_fillet([(l, b), (l, t), (r, t), (r, b), (l, b)], R, closed=False))
        P.append([(l, t), (l, b)])
    elif ch == "T":
        P.append([(l, t), (r, t)])
        P.append([(W / 2, t), (W / 2, b)])
    elif ch == "R":
        P.append(_fillet([(l, b), (l, t), (r, t), (r, m), (l, m)], R * 0.8))
        P.append([(W * 0.5, m), (r, b)])
    elif ch == "O":
        P.append(_fillet([(l, t), (r, t), (r, b), (l, b)], R, closed=True))
    elif ch == "N":
        P.append([(l, b), (l, t), (r, b), (r, t)])
    return P, W


def _wordmark_sdf(text, xx, yy, x0, y0, cap, weight, R, track, slant=0.0, wide=1.0):
    """Signed distance (in the units of xx/yy) to the stroke wordmark; returns (sdf, total width)."""
    s = weight / 2
    segs = []
    pen = 0.0
    for ch in text:
        paths, adv = _glyph_paths(ch, s, R, wide)
        for p in paths:
            p = [np.asarray(q, dtype=np.float64) for q in p]
            for a, b in zip(p[:-1], p[1:]):
                segs.append((a[0] + pen, a[1], b[0] + pen, b[1]))
        pen += adv + track
    total = pen - track
    d = np.full(xx.shape, 1e9, dtype=np.float32)
    sh = math.tan(slant)
    for ax, ay, bx, by in segs:
        ax = x0 + (ax + (1 - ay) * sh) * cap
        bx = x0 + (bx + (1 - by) * sh) * cap
        ay = y0 + ay * cap
        by = y0 + by * cap
        pad = cap * 0.6
        xa, xb = int(max(0, min(ax, bx) - pad)), int(min(xx.shape[1], max(ax, bx) + pad + 1))
        ya, yb = int(max(0, min(ay, by) - pad)), int(min(xx.shape[0], max(ay, by) + pad + 1))
        if xa >= xb or ya >= yb:
            continue
        px = xx[ya:yb, xa:xb] - ax
        py = yy[ya:yb, xa:xb] - ay
        bax, bay = bx - ax, by - ay
        hh = np.clip((px * bax + py * bay) / (bax * bax + bay * bay + 1e-9), 0.0, 1.0)
        dd = np.hypot(px - bax * hh, py - bay * hh)
        d[ya:yb, xa:xb] = np.minimum(d[ya:yb, xa:xb], dd)
    return d - s * cap, total * cap


def _wordmark_width(text, cap, weight, R, track, wide=1.0):
    return (sum(_glyph_paths(c, weight / 2, R, wide)[1] for c in text) + track * (len(text) - 1)) * cap


def _cov(d, aa=0.6 * _SS):
    """Coverage from a signed distance (supersampled px)."""
    return 1.0 - _smoothstep(-aa, aa, d)


def _seg_sdf(xx, yy, ax, ay, bx, by):
    px, py = xx - ax, yy - ay
    bax, bay = bx - ax, by - ay
    hh = np.clip((px * bax + py * bay) / (bax * bax + bay * bay + 1e-9), 0.0, 1.0)
    return np.hypot(px - bax * hh, py - bay * hh), hh


def _chrome_env(ny, hor=0.0):
    """Cheap 90s chrome: bright sky above the horizon, dark ground below."""
    t = -ny  # facing up -> positive
    sky = 0.80 + 0.18 * np.clip(t, 0, 1)
    ground = 0.22 + 0.18 * np.clip(-t - 0.4, 0, 1)
    k = _smoothstep(-0.08 + hor, 0.08 + hor, t)
    v = ground * (1 - k) + sky * k
    return np.stack([v * 1.0, v * 0.985, v * 0.955], -1)


def _normals(h, slope):
    gx = np.gradient(h, axis=1) * slope
    gy = np.gradient(h, axis=0) * slope
    inv = 1 / np.sqrt(gx * gx + gy * gy + 1)
    return -gx * inv, -gy * inv, inv


def _badge_a(bw: int, bh: int) -> Image.Image:
    SS = _SS
    W, H = bw * SS, bh * SS
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    rng = np.random.default_rng(14)
    cx, cy = W / 2, H / 2
    d_pocket = _sdf_rbox(xx, yy, cx, cy, W * 0.462, H * 0.40, 6.5 * SS)
    d_plate = _sdf_rbox(xx, yy, cx, cy, W * 0.440, H * 0.345, 4.5 * SS)
    h = np.zeros((H, W), np.float32)
    pocket_wall = 1 - _smoothstep(-3.0 * SS, 2.2 * SS, d_pocket)
    h -= pocket_wall * 6.5
    plate = 1 - _smoothstep(-0.8 * SS, 0.8 * SS, d_plate)
    # Polished chrome bezel ring (raised, rounded) around the graphite face
    rim_w = 1.6 * SS
    rim = (1 - _smoothstep(-0.6 * SS, 0.6 * SS, d_plate)) * _smoothstep(-rim_w - 0.6 * SS, -rim_w + 0.6 * SS, d_plate)
    rim_prof = np.sqrt(np.clip(1 - ((d_plate + rim_w / 2) / (rim_w / 2 + 0.3 * SS)) ** 2, 0, 1))
    face = 1 - _smoothstep(-rim_w - 0.6 * SS, -rim_w + 0.6 * SS, d_plate)
    h = np.where(d_plate < 0.8 * SS, np.maximum(h, -1.0 + rim * rim_prof * 2.2 - face * 0.6), h)

    # Graphite anodised face: fine brushing
    brush = rng.standard_normal((H, 1)).astype(np.float32) * 0.5 + rng.standard_normal((H, W)).astype(np.float32) * 0.15
    h += brush * 0.12 * face

    # Emblem: CRT tube face with three raked (claw-scratch) scanlines
    ex, ey = 28.5 * SS, H / 2
    ehx, ehy = 11.5 * SS, 9.6 * SS
    d_tube_out = _sdf_rbox(xx, yy, ex, ey, ehx, ehy, 6.0 * SS)
    tube_ring = _cov(np.abs(d_tube_out + 0.95 * SS) - 0.95 * SS)   # 1.9 px chrome outline
    glass = _cov(d_tube_out + 1.9 * SS)                             # dark glass inside
    scan = np.zeros((H, W), np.float32)
    for dy, half, sx in ((-3.9, 4.6, -0.7), (0.0, 6.0, 0.0), (3.9, 4.6, 0.7)):
        d, t = _seg_sdf(xx, yy, ex + (sx - half) * SS, ey + (dy - 1.5) * SS, ex + (sx + half) * SS, ey + (dy + 1.5) * SS)
        width = (1.05 * SS) * np.maximum(np.sin(np.clip(t, 0, 1) * np.pi), 0) ** 0.8 + 0.05 * SS
        scan = np.maximum(scan, _cov(d - width, 0.5 * SS))
    scan *= glass

    # Wordmark
    cap = 10.0 * SS
    weight, R, track = 0.19, 0.30, 0.235
    wmw = _wordmark_width("CLAWDTRON", cap, weight, R, track)
    area_l = ex + ehx + 5.0 * SS
    area_r = cx + W * 0.440 - rim_w - 5.0 * SS
    x0 = area_l + (area_r - area_l - wmw) / 2
    d_wm, _ = _wordmark_sdf("CLAWDTRON", xx, yy, x0, cy - cap / 2, cap, weight, R, track)
    wm = _cov(d_wm, 0.55 * SS)
    # raised, rounded chrome letters
    h += face * (wm * 1.4 + np.sqrt(np.clip(-d_wm / (0.9 * SS), 0, 1)) * 0.6 * wm)
    h += face * tube_ring * 1.5
    h -= face * glass * 0.5

    albedo = np.broadcast_to(BEIGE_ALBEDO, (H, W, 3)).copy()
    graphite = np.array([0.105, 0.108, 0.118], np.float32)
    vy = np.clip((yy - (cy - H * 0.345)) / (H * 0.69), 0, 1)
    face_col = graphite * (1.0 + 0.55 * np.exp(-((vy - 0.22) / 0.20) ** 2))[..., None] + brush[..., None] * 0.012
    albedo = albedo * (1 - plate[..., None]) + face_col * plate[..., None]
    crevice = np.clip(pocket_wall * (1 - plate), 0, 1)
    albedo *= 1 - 0.62 * crevice[..., None]
    rough = 0.62 * (1 - plate) + 0.30 * plate
    metal = plate * 0.55

    # Glass inside the tube: deep blue-black with a soft reflection
    gl = np.array([0.035, 0.05, 0.06], np.float32)
    refl = 0.10 * np.exp(-(((xx - ex + 4 * SS) / (8 * SS)) ** 2 + ((yy - ey + 5 * SS) / (3.5 * SS)) ** 2))
    gcol = gl + refl[..., None] * np.array([0.6, 0.7, 0.8], np.float32)
    albedo = albedo * (1 - glass[..., None]) + gcol * glass[..., None]
    rough = rough * (1 - glass) + 0.1 * glass

    rgb = _shade_heightfield(h, albedo, rough, metal, slope_scale=0.55, ao_radius=10, ao_strength=0.6, shadow_steps=8, shadow_strength=0.36)

    # Chrome (ring, letters, tube outline): environment-mapped look on top of the shading
    nx, ny, nz = _normals(h, 0.55)
    chrome = np.clip(rim + wm * face + tube_ring * face, 0, 1)
    env = _chrome_env(ny, hor=0.0)
    # letters: horizon line across mid-cap, the classic 90s chrome
    yrel = (yy - (cy - cap / 2)) / cap
    letter_env = np.where((yrel < 0.52)[..., None],
                          (0.95 - 0.25 * np.clip(yrel, 0, 1))[..., None] * np.array([1, 0.99, 0.97], np.float32),
                          (0.42 + 0.45 * np.clip((yrel - 0.52) / 0.48, 0, 1))[..., None] * np.array([0.92, 0.9, 0.86], np.float32))
    spec = np.clip(nx * HALF_VEC[0] + ny * HALF_VEC[1] + nz * HALF_VEC[2], 0, 1) ** 60
    env_l = np.clip(letter_env * (0.75 + 0.35 * nz[..., None]) + spec[..., None] * 0.5, 0, 1)
    env_r = np.clip(env * (0.8 + 0.2 * nz[..., None]) + spec[..., None] * 0.6, 0, 1)
    rgb = rgb * (1 - chrome[..., None]) + np.where((wm * face > 0.01)[..., None], env_l, env_r) * chrome[..., None]

    # Emissive-looking scanlines: warm phosphor orange (painted, glossy)
    ph = np.array([0.98, 0.52, 0.24], np.float32)
    core = ph * (0.85 + 0.25 * np.clip(-ny, 0, 1))[..., None]
    halo = Image.fromarray(np.round(scan * 255).astype(np.uint8), "L").filter(ImageFilter.GaussianBlur(2.2 * SS))
    halo = (np.asarray(halo, np.float32) / 255.0) * glass * (1 - scan)
    rgb = np.clip(rgb + halo[..., None] * ph * 0.35, 0, 1)
    rgb = rgb * (1 - scan[..., None]) + np.clip(core, 0, 1) * scan[..., None]

    alpha = 1 - _smoothstep(1.4 * SS, 4.2 * SS, d_pocket)
    return _downsample_rgba(np.clip(rgb, 0, 1), alpha, bw, bh)


def _badge_b(bw: int, bh: int, font_path: Path, scale: float) -> Image.Image:
    SS = _SS
    W, H = bw * SS, bh * SS
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    rng = np.random.default_rng(15)
    h = np.zeros((H, W), np.float32)

    # Emblem: a "C" sliced into 6 scanlines (left-justified bars, rounded ends)
    ex0, ey = 12.0 * SS, H * 0.40
    bar_h, pitch = 2.2 * SS, 3.4 * SS
    n = 6
    lens = [16.0, 9.0, 6.5, 6.5, 9.0, 16.0]
    offs = [3.2, 0.9, 0.0, 0.0, 0.9, 3.2]
    em_d = np.full((H, W), 1e9, np.float32)
    top = ey - (n - 1) * pitch / 2
    for k in range(n):
        y = top + k * pitch
        x_a = ex0 + offs[k] * SS
        x_b = x_a + lens[k] * SS
        d = _sdf_rbox(xx, yy, (x_a + x_b) / 2, y, (x_b - x_a) / 2, bar_h / 2, bar_h / 2)
        em_d = np.minimum(em_d, d)
    em_right = ex0 + 19.2 * SS

    # Wordmark: slanted, light weight, sharp-ish corners
    cap = 10.5 * SS
    weight, R, track, slant = 0.21, 0.16, 0.24, math.radians(11)
    x0 = em_right + 5.0 * SS
    wmw = _wordmark_width("CLAWDTRON", cap, weight, R, track)
    d_wm, _ = _wordmark_sdf("CLAWDTRON", xx, yy, x0, ey - cap / 2, cap, weight, R, track, slant=slant)

    # Debossed letters and emblem bars (molded in) with soft walls
    dep_wm = 1 - _smoothstep(-0.5 * SS, 0.5 * SS, d_wm)
    dep_em = 1 - _smoothstep(-0.5 * SS, 0.5 * SS, em_d)
    h -= 2.6 * dep_wm + 2.6 * dep_em
    h += rng.standard_normal((H, W)).astype(np.float32) * 0.10

    albedo = np.broadcast_to(BEIGE_ALBEDO, (H, W, 3)).copy()
    paint_wm = np.array([0.15, 0.145, 0.14], np.float32)          # charcoal paint fill
    accent = np.array([0.80, 0.36, 0.19], np.float32)             # terracotta paint
    fill_wm = _cov(d_wm, 0.5 * SS)
    fill_em = _cov(em_d, 0.5 * SS)
    albedo = albedo * (1 - fill_wm[..., None]) + paint_wm * fill_wm[..., None]
    albedo = albedo * (1 - fill_em[..., None]) + accent * fill_em[..., None]
    rough = np.full((H, W), 0.60, np.float32) * (1 - fill_wm - fill_em) + 0.35 * (fill_wm + fill_em)
    metal = np.zeros((H, W), np.float32)
    rgb = _shade_heightfield(h, albedo, rough, metal, slope_scale=0.55, ao_radius=8, ao_strength=0.55, shadow_steps=6, shadow_strength=0.35)

    # Alpha: only the molded features and their shading ring, so the live pebbled chin shows
    # everywhere else (no baked beige patch).
    feat = np.minimum(d_wm, em_d)
    alpha = 1 - _smoothstep(0.8 * SS, 2.6 * SS, feat)
    # Model line: silkscreen ink straight onto the plastic, like the ctrl_core labels
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dr = ImageDraw.Draw(ov)
    f = ImageFont.truetype(str(font_path), round(5.6 * scale * SS))
    txt = "COLOR MONITOR  CM-96"
    tr = 1.0 * SS
    tw = sum(f.getlength(c) for c in txt) + tr * (len(txt) - 1)
    tx = x0 + wmw - tw + 1.5 * SS
    ty = ey + cap / 2 + 2.4 * SS
    for c in txt:
        dr.text((tx, ty), c, font=f, fill=INK_DARK)
        tx += f.getlength(c) + tr
    o = np.asarray(ov, np.float32) / 255.0
    oa = o[..., 3]
    out_a = oa + alpha * (1 - oa)
    rgb = (o[..., :3] * oa[..., None] + rgb * (alpha * (1 - oa))[..., None]) / np.maximum(out_a, 1e-4)[..., None]
    return _downsample_rgba(np.clip(rgb, 0, 1), out_a, bw, bh)


def _badge_c(bw: int, bh: int) -> Image.Image:
    SS = _SS
    W, H = bw * SS, bh * SS
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    cx, cy = W / 2, H / 2
    hx, hy = W * 0.455, H * 0.36
    d_badge = _sdf_rbox(xx, yy, cx, cy, hx, hy, hy)          # full pill / stadium
    rim_w = 1.7 * SS
    # Device disc on the left end of the pill, concentric with the end cap
    dcx = cx - hx + hy
    d_disc = np.hypot(xx - dcx, yy - cy) - (hy - rim_w - 1.6 * SS)
    disc_ring = _cov(np.abs(d_disc + 0.0) - 0.75 * SS)  # brass cell wall around the disc

    h = np.zeros((H, W), np.float32)
    body = _cov(d_badge, 0.6 * SS)
    rim = body * _smoothstep(-rim_w - 0.5 * SS, -rim_w + 0.5 * SS, d_badge)
    rim_prof = np.sqrt(np.clip(1 - ((d_badge + rim_w / 2) / (rim_w / 2 + 0.4 * SS)) ** 2, 0, 1))
    # Raised badge (sticks out of the chin) with domed enamel
    h += body * 3.0 + rim * rim_prof * 1.4
    enamel = _cov(d_badge + rim_w, 0.5 * SS)

    # Emblem: B's "C" sliced into 6 scanlines (left-justified bars, round ends), terracotta paint
    # on the cream disc (the cream ground keeps the badge's cloisonne colour field and reads as
    # an emblem at 1x; straight on the navy the C recedes and looks like a tenth letter).
    # Pitch 3 px / bar 2 px with every bar edge on an output row boundary (row k edge at
    # yy = k*SS - 0.5), so the scanlines stay crisp at 1x; widths are B's scaled by 3/3.4 so the
    # C clears the disc wall.
    k_c = 3.0 / 3.4
    lens = [16.0, 9.0, 6.5, 6.5, 9.0, 16.0]
    offs = [3.2, 0.9, 0.0, 0.0, 0.9, 3.2]
    row0 = 15                                   # top bar on output rows 15-16, last on 30-31
    ex0 = dcx - 19.2 * k_c * SS / 2 + 0.75 * SS  # bbox centred, nudged right to centre the C's mass
    em_d = np.full((H, W), 1e9, np.float32)
    for k in range(6):
        y = (row0 + 3 * k + 1) * SS - 0.5
        x_a = ex0 + offs[k] * k_c * SS
        x_b = x_a + lens[k] * k_c * SS
        em_d = np.minimum(em_d, _sdf_rbox(xx, yy, (x_a + x_b) / 2, y, (x_b - x_a) / 2, 1.0 * SS, 1.0 * SS))
    disc_in = _cov(d_disc + 0.75 * SS)

    # Wordmark: heavy, blocky
    cap = 11.0 * SS
    weight, R, track = 0.27, 0.22, 0.20
    wide = 0.92
    wmw = _wordmark_width("CLAWDTRON", cap, weight, R, track, wide)
    area_l = dcx + (hy - rim_w - 1.6 * SS) + 4.5 * SS
    area_r = cx + hx - rim_w - 6.0 * SS
    x0 = area_l + (area_r - area_l - wmw) / 2
    d_wm, _ = _wordmark_sdf("CLAWDTRON", xx, yy, x0, cy - cap / 2, cap, weight, R, track, wide=wide)
    wm = _cov(d_wm, 0.55 * SS) * enamel

    # Brass cell walls stand slightly proud of the enamel
    h += disc_ring * enamel * 0.6

    navy = np.array([0.075, 0.13, 0.27], np.float32)
    cream = np.array([0.93, 0.89, 0.80], np.float32)
    brass = np.array([0.80, 0.64, 0.34], np.float32)
    albedo = np.broadcast_to(BEIGE_ALBEDO, (H, W, 3)).copy()
    albedo = albedo * (1 - body[..., None]) + brass * body[..., None]
    albedo = albedo * (1 - enamel[..., None]) + navy * enamel[..., None]
    terracotta = np.array([0.80, 0.36, 0.19], np.float32)
    albedo = albedo * (1 - (disc_in * enamel)[..., None]) + cream * (disc_in * enamel)[..., None]
    m = _cov(em_d, 0.5 * SS) * disc_in
    albedo = albedo * (1 - m[..., None]) + terracotta * m[..., None]
    h += m * 0.30 * np.sqrt(np.clip(-em_d / (1.0 * SS), 0, 1))
    albedo = albedo * (1 - (disc_ring * enamel)[..., None]) + brass * (disc_ring * enamel)[..., None]
    albedo = albedo * (1 - wm[..., None]) + cream * wm[..., None]
    h += wm * 0.25

    metal = np.clip(body - enamel + disc_ring * enamel, 0, 1) * 0.8
    rough = 0.62 * (1 - body) + body * (0.30 * (1 - enamel) + 0.12 * enamel)
    rgb = _shade_heightfield(h, albedo, rough, metal, slope_scale=0.55, ao_radius=8, ao_strength=0.5, shadow_steps=8, shadow_strength=0.45)

    # Glossy enamel: a soft window reflection band across the upper third
    vy = (yy - (cy - hy)) / (2 * hy)
    gloss = 0.16 * np.exp(-((vy - 0.20) / 0.09) ** 2) * enamel
    rgb = np.clip(rgb + gloss[..., None], 0, 1)

    # Soft contact shadow of the raised badge on the chin (down-right of the key light)
    shadow_d = _sdf_rbox(xx, yy, cx + 1.2 * SS, cy + 1.8 * SS, hx, hy, hy)
    sh_a = 0.42 * (1 - _smoothstep(-1.0 * SS, 3.2 * SS, shadow_d))
    alpha = body + sh_a * (1 - body)
    rgb = (rgb * body[..., None] + np.array([0.08, 0.07, 0.06], np.float32) * (sh_a * (1 - body))[..., None]) / np.maximum(alpha, 1e-4)[..., None]
    return _downsample_rgba(np.clip(rgb, 0, 1), alpha, bw, bh)


BADGE_VARIANTS = ("A", "B", "C")


def make_badge_plate_v2(font_path: Path, scale: float = 1.25, variant: str = "A") -> Image.Image:
    """The CLAWDTRON nameplate, 186x48 at scale 1.25, transparent outside its shape.

    variant "A" graphite plate + chrome, "B" molded into the plastic, "C" enamel pill (see the
    section comment above). Only "B" reads font_path (its silkscreen model line)."""
    bw, bh = round(148.8 * scale), round(38.4 * scale)  # 186x48 at 1.25
    if variant == "A":
        return _badge_a(bw, bh)
    if variant == "B":
        return _badge_b(bw, bh, font_path, scale)
    if variant == "C":
        return _badge_c(bw, bh)
    raise ValueError(f"unknown nameplate variant {variant!r} (want one of {', '.join(BADGE_VARIANTS)})")


def make_ctrl_louvers(scale: float = 1.25) -> Image.Image:
    """4x-supersampled 3D recessed slanted speaker/cooling louver grille."""
    out_w, out_h = round(76.8 * scale), round(38.4 * scale)  # 96x48 at 1.25
    ss = 4
    W, H = out_w * ss, out_h * ss
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)

    cx, cy = W * 0.5, H * 0.5
    bay_hx, bay_hy = W * 0.44, H * 0.38
    d_bay = _sdf_rbox(xx, yy, cx, cy, bay_hx, bay_hy, 3.5 * ss)

    # 6 deep slanted horizontal slots with 3D wedge bevels
    n_slots = 6
    pitch = (2.0 * bay_hy - 6.0 * ss) / n_slots
    y0 = cy - 0.5 * (n_slots - 1) * pitch
    h = np.zeros((H, W), dtype=np.float32)
    slot_mask = np.zeros((H, W), dtype=np.float32)

    for k in range(n_slots):
        sy = y0 + k * pitch
        d_slot = _sdf_rbox(xx, yy, cx, sy, bay_hx - 2.2 * ss, 1.35 * ss, 1.15 * ss)
        # Slanted louver profile: deeper inside slot, lower lip angled upward catching light
        in_slot = 1.0 - _smoothstep(-0.7 * ss, 0.7 * ss, d_slot)
        slot_mask = np.maximum(slot_mask, in_slot)
        # Asymmetric bevel around each slot: sharp overhang at top, bright catchlight bevel at bottom
        lip_zone = (1.0 - _smoothstep(0.0, 2.3 * ss, d_slot)) * (1.0 - in_slot)
        dy_local = (yy - sy) / (2.4 * ss)
        h -= in_slot * 7.5
        h += lip_zone * np.clip(dy_local, -0.4, 1.0) * 1.45

    # Subtle outer bay recess border
    bay_rim = 1.0 - _smoothstep(-1.8 * ss, 1.6 * ss, d_bay)
    h -= bay_rim * 1.4

    # Dark acoustic mesh backing inside slots
    mesh = 0.08 + 0.03 * (np.sin(xx * 0.9) * np.sin(yy * 0.9))
    mesh_col = np.stack([mesh, mesh * 0.96, mesh * 0.90], axis=-1)
    albedo = np.broadcast_to(BEIGE_ALBEDO, (H, W, 3)).copy()
    albedo = albedo * (1.0 - slot_mask[..., None]) + mesh_col * slot_mask[..., None]

    roughness = np.full((H, W), 0.56, dtype=np.float32) + slot_mask * 0.35
    metal = np.zeros((H, W), dtype=np.float32)

    rgb = _shade_heightfield(h, albedo, roughness, metal, slope_scale=0.62, ao_radius=12, ao_strength=0.72, shadow_steps=10, shadow_strength=0.50)
    alpha = 1.0 - _smoothstep(1.2 * ss, 3.6 * ss, d_bay)
    return _downsample_rgba(rgb, alpha, out_w, out_h)


def louver_slot_span(scale: float = 1.25) -> tuple[float, float]:
    """x range (output px) of the six louver slots in make_ctrl_louvers' sprite: the meter's track."""
    out_w = round(76.8 * scale)
    half = out_w * 0.44 - 2.2  # bay half width minus the slot inset, as in make_ctrl_louvers
    return out_w * 0.5 - half, out_w * 0.5 + half


def make_ctrl_louvers_backlit(scale: float = 1.25) -> tuple[Image.Image, Image.Image]:
    """The louvers plus a glow mask for the backlit context meter: (sprite, glow_mask).

    sprite is make_ctrl_louvers() unchanged (the look without tmux). glow_mask is opaque RGBA of
    the same size: R = light through the acoustic mesh in the six slots (stronger toward each
    slot's lower lip, which the top overhang does not shade), G = that light landing on the
    plastic just below each slot (the shader tints it by the plastic), B unused. The slot
    geometry is re-derived from make_ctrl_louvers at the same 4x supersampling."""
    sprite = make_ctrl_louvers(scale)
    out_w, out_h = sprite.size
    ss = 4
    W, H = out_w * ss, out_h * ss
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    cx, cy = W * 0.5, H * 0.5
    bay_hx, bay_hy = W * 0.44, H * 0.38
    n_slots = 6
    pitch = (2.0 * bay_hy - 6.0 * ss) / n_slots
    y0 = cy - 0.5 * (n_slots - 1) * pitch
    glow = np.zeros((H, W), np.float32)
    spill = np.zeros((H, W), np.float32)
    mesh = 0.75 + 0.25 * (np.sin(xx * 0.9) * np.sin(yy * 0.9))  # light through the mesh weave
    for k in range(n_slots):
        sy = y0 + k * pitch
        d_slot = _sdf_rbox(xx, yy, cx, sy, bay_hx - 2.2 * ss, 1.35 * ss, 1.15 * ss)
        inside = 1 - _smoothstep(-0.7 * ss, 0.7 * ss, d_slot)
        vert = np.clip(0.55 + 0.45 * (yy - sy) / (1.35 * ss), 0.25, 1.0)
        lip = (1 - _smoothstep(0.0, 2.2 * ss, d_slot)) * (1 - inside) * (yy > sy) * 0.33
        glow = np.maximum(glow, inside * mesh * vert)
        spill = np.maximum(spill, lip)

    def down(a: np.ndarray) -> np.ndarray:
        im = Image.fromarray(np.round(np.clip(a, 0, 1) * 255).astype(np.uint8), "L")
        return np.asarray(im.resize((out_w, out_h), Image.Resampling.BOX), dtype=np.uint8)

    mask = np.zeros((out_h, out_w, 4), np.uint8)
    mask[..., 0] = down(glow)
    mask[..., 1] = down(spill)
    mask[..., 3] = 255
    return sprite, Image.fromarray(mask, "RGBA")


def make_ctrl_core(font_path: Path, scale: float = 1.25) -> tuple[Image.Image, dict[str, tuple[float, float]]]:
    """4x-supersampled tactile 90s CRT control cluster.

    Left to right:
      - Brightness & Contrast recessed knurled thumbwheels + icons
      - Degauss recessed pill micro-button + icon
      - ACT & PWR recessed metallic-rimmed circular LED sockets + silkscreened labels
      - Mechanical square Power Switch in a deep beveled well + power glyph
    Returns (RGBA Image 212x60 at 1.25, {"act": (cx, cy), "pwr": (cx, cy)}).
    The baked state: brightness wheel in the middle position, degauss up, power switch out.
    """
    sockets: dict[str, tuple[float, float]] = {}
    return _render_ctrl_core(font_path, scale, sockets_out=sockets), sockets


# Brightness wheel ridge phase per position 1..5, in ridge periods; position 3 (index 2) is the
# baked rest position. Steps stay under half a period so the eye reads a consistent turn.
WHEEL_PHASES = (-0.36, -0.18, 0.0, 0.18, 0.36)
# Painted index tick on the brightness wheel, output px from the wheel centre (+ = down):
# position 1 at the bottom of the visible arc, 5 at the top, 3 (baked rest) in the middle.
WHEEL_MARK_DY = (6.0, 3.0, 0.0, -3.0, -6.0)
WHEEL_MARK_COL = np.array([0.93, 0.91, 0.85], dtype=np.float32)
PRESS_SHIFT_PX = 1.0  # pressed caps sit this many output px lower (into the well)
PRESS_DEPTH = 2.4  # and this much deeper in the heightfield
PRESS_DARKEN = 0.80  # with this albedo factor (less light reaches a recessed cap)


# 3x5 pixel font for the "+N" tag, rows top to bottom; '+' last (glyph cell 10).
_PIX_FONT = {
    "0": ("111", "101", "101", "101", "111"), "1": ("010", "110", "010", "010", "111"),
    "2": ("111", "001", "111", "100", "111"), "3": ("111", "001", "111", "001", "111"),
    "4": ("101", "101", "111", "001", "001"), "5": ("111", "100", "111", "001", "111"),
    "6": ("111", "100", "111", "101", "111"), "7": ("111", "001", "010", "010", "010"),
    "8": ("111", "101", "111", "101", "111"), "9": ("111", "101", "111", "001", "111"),
    "+": ("000", "010", "111", "010", "000"),
}
TAG_INK = (46, 42, 36, 255)
TAG_FACE = np.array([0.95, 0.93, 0.88], dtype=np.float32)


def make_plus_n_digits(scale: float = 1.25) -> dict:
    """The "+N" tag shown in the outermost helper slot when not every helper fits.

    Returns {"plate", "glyphs", "glyph_w", "glyph_h", "text_x", "text_y"}:
      plate   a small light vinyl sticker (rounded face, soft drop shadow down-right, a faint
              sheen) with room for three glyphs starting at (text_x, text_y)
      glyphs  11 cells of glyph_w x glyph_h, "0".."9" then "+": crisp dark pixel letters on
              transparent, the last column of each cell blank (the letter gap)
    plus_n_tag() composes "+N" from these; build_atlas.py bakes N = 2..31 into the atlas.
    """
    u = max(1, round(scale * 1.6))          # font pixel: 2 px at 1.25
    gw, gh = 4 * u, 5 * u                    # 3 columns + 1 gap
    glyphs = Image.new("RGBA", (11 * gw, gh), (0, 0, 0, 0))
    for i, ch in enumerate("0123456789+"):
        for r, row in enumerate(_PIX_FONT[ch]):
            for c, bit in enumerate(row):
                if bit == "1":
                    for yy in range(u):
                        for xx in range(u):
                            glyphs.putpixel((i * gw + c * u + xx, r * u + yy), TAG_INK)

    pad_x, pad_y, shadow = 2 * u, round(1.5 * u), max(1, u)
    face_w, face_h = 3 * gw - u + 2 * pad_x, gh + 2 * pad_y
    m = 1                                    # clear margin: the antialiased edge stays inside
    out_w, out_h = face_w + shadow + 2 * m, face_h + shadow + 2 * m
    ss = 4
    yy, xx = np.mgrid[0:out_h * ss, 0:out_w * ss].astype(np.float32)
    xx, yy = (xx + 0.5) / ss, (yy + 0.5) / ss
    r = 1.5 * u
    face = _sdf_rbox(xx, yy, m + face_w / 2, m + face_h / 2, face_w / 2, face_h / 2, r)
    shad = _sdf_rbox(xx, yy, m + face_w / 2 + 0.6 * shadow, m + face_h / 2 + shadow, face_w / 2, face_h / 2, r)
    a_face = np.clip(0.5 - face * ss / 2.0, 0.0, 1.0)            # ~1 px antialiased edge
    a_shad = 0.5 * np.clip(0.5 - shad * 1.2, 0.0, 1.0)           # softer contact shadow
    # face: light vinyl, a hair darker toward the bottom edge, faint diagonal sheen top-left
    t = np.clip((yy - m) / face_h, 0.0, 1.0)[..., None]
    sheen = np.exp(-(((xx - m) / face_w + (yy - m) / face_h - 0.55) ** 2) / 0.02)[..., None] * 0.04
    rim = np.clip(1.0 + face * 1.6, 0.0, 1.0)[..., None]           # 1 px darker rim inside the edge
    rgb_face = np.clip(TAG_FACE * (1.0 - 0.05 * t) * (1.0 - 0.12 * rim) + sheen, 0.0, 1.0)
    rgb_shad = np.broadcast_to(np.array([0.10, 0.09, 0.08], dtype=np.float32), rgb_face.shape)
    alpha = a_face + a_shad * (1.0 - a_face)
    rgb = (rgb_face * a_face[..., None] + rgb_shad * (a_shad * (1.0 - a_face))[..., None]) \
        / np.maximum(alpha, 1e-4)[..., None]
    # box filter (no Lanczos ringing: a light halo would show on the beige at this size)
    pm = np.concatenate([rgb * alpha[..., None], alpha[..., None]], axis=-1)
    pm = pm.reshape(out_h, ss, out_w, ss, 4).mean(axis=(1, 3))
    a = np.where(pm[..., 3] < 1.5 / 255.0, 0.0, pm[..., 3])
    rgb = np.where(a[..., None] > 0, pm[..., :3] / np.maximum(a, 1e-4)[..., None], 0.0)
    plate = Image.fromarray(np.round(np.clip(np.concatenate([rgb, a[..., None]], axis=-1), 0, 1) * 255)
                            .astype(np.uint8), "RGBA")
    return {"plate": plate, "glyphs": glyphs, "glyph_w": gw, "glyph_h": gh, "text_x": m + pad_x, "text_y": m + pad_y}


def plus_n_tag(digits: dict, n: int) -> Image.Image:
    """The "+n" tag (n = 0..99) from make_plus_n_digits: the plate with "+n" on it, a one-digit
    n centred by half a glyph cell."""
    assert 0 <= n < 100, n
    gw, gh = digits["glyph_w"], digits["glyph_h"]
    text = "+" + str(n)
    x = digits["text_x"] + (0 if len(text) == 3 else gw // 2)
    out = digits["plate"].copy()
    for i, ch in enumerate(text):
        k = "0123456789+".index(ch)
        out.alpha_composite(digits["glyphs"].crop((k * gw, 0, (k + 1) * gw, gh)), (x + i * gw, digits["text_y"]))
    return out


def make_ctrl_variants(font_path: Path, scale: float = 1.25) -> dict[str, list[tuple[Image.Image, tuple[int, int]]]]:
    """Live states of the control cluster as pixel-aligned replacements for parts of ctrl_core.

    Keys: "wheel_bright" (positions 1..5: brightness wheel ridges turned progressively),
    "degauss" (up, down), "power" (out, in). Each entry is (image, (dx, dy)) with (dx, dy) the
    offset from the ctrl_core origin. All images of a key share one rect: the bounding box of
    every pixel any of them changes, so drawing one in place of that rect of ctrl_core is
    seamless. The rest state (wheel 3, degauss up, power out) equals ctrl_core in that rect.
    """
    base = np.asarray(_render_ctrl_core(font_path, scale), dtype=np.uint8)
    renders = {
        "wheel_bright": [_render_ctrl_core(font_path, scale, wheel_pos=i) for i in range(len(WHEEL_PHASES))],
        "degauss": [None, _render_ctrl_core(font_path, scale, degauss_down=True)],
        "power": [None, _render_ctrl_core(font_path, scale, power_in=True)],
    }
    out = {}
    for key, ims in renders.items():
        arrs = [base if im is None else np.asarray(im, dtype=np.uint8) for im in ims]
        changed = np.zeros(base.shape[:2], dtype=bool)
        for a in arrs:
            changed |= np.any(a != base, axis=2)
        ys, xs = np.nonzero(changed)
        assert len(xs), f"variant {key} changes nothing"
        x0, x1, y0, y1 = int(xs.min()), int(xs.max()) + 1, int(ys.min()), int(ys.max()) + 1
        out[key] = [(Image.fromarray(a[y0:y1, x0:x1].copy(), "RGBA"), (x0, y0)) for a in arrs]
    return out


def _render_ctrl_core(
    font_path: Path,
    scale: float = 1.25,
    wheel_pos: int = 2,
    degauss_down: bool = False,
    power_in: bool = False,
    sockets_out: dict | None = None,
) -> Image.Image:
    """The ctrl_core renderer; the keyword arguments only touch their own element."""
    out_w, out_h = round(169.6 * scale), round(48.0 * scale)  # 212x60 at 1.25
    ss = 4
    W, H = out_w * ss, out_h * ss
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    rng = np.random.default_rng(202)

    h = np.zeros((H, W), dtype=np.float32)
    albedo = np.broadcast_to(BEIGE_ALBEDO, (H, W, 3)).copy()
    roughness = np.full((H, W), 0.58, dtype=np.float32)
    metal = np.zeros((H, W), dtype=np.float32)
    alpha = np.zeros((H, W), dtype=np.float32)

    # Subtle ABS micro-grain across molded hardware elements
    grain = rng.standard_normal((H, W)).astype(np.float32) * 0.12

    # --- 1. Two Knurled Thumbwheel Dials (Brightness & Contrast) ---
    dial_cy = H * 0.55
    dial_xs = [W * 0.125, W * 0.285]
    for di, dcx in enumerate(dial_xs):
        phase = 2.0 * np.pi * WHEEL_PHASES[wheel_pos] if di == 0 else 0.0
        # Recessed oval pocket
        d_well = _sdf_rbox(xx, yy, dcx, dial_cy, 9.0 * ss, 13.5 * ss, 4.2 * ss)
        in_well = 1.0 - _smoothstep(-1.0 * ss, 1.2 * ss, d_well)
        well_alpha = 1.0 - _smoothstep(1.2 * ss, 3.4 * ss, d_well)
        alpha = np.maximum(alpha, well_alpha)
        h -= in_well * 6.2
        albedo = albedo * (1.0 - in_well[..., None] * 0.55) + BEIGE_DARK * (in_well[..., None] * 0.55)

        # Protruding cylindrical thumbwheel inside pocket
        d_whl = _sdf_rbox(xx, yy, dcx, dial_cy, 6.2 * ss, 10.6 * ss, 2.2 * ss)
        in_whl = 1.0 - _smoothstep(-0.6 * ss, 0.7 * ss, d_whl)
        # Cylindrical vertical curvature + crisp horizontal knurled ridges
        ny_cyl = np.clip((yy - dial_cy) / (10.6 * ss), -1.0, 1.0)
        cyl_h = np.sqrt(np.maximum(0.0, 1.0 - ny_cyl * ny_cyl)) * 5.6
        knurl = 0.85 * np.sin((yy - dial_cy) * (2.0 * np.pi / (2.35 * ss)) + phase)
        whl_h = -3.8 + cyl_h + knurl * (0.45 + 0.55 * (1.0 - ny_cyl * ny_cyl))
        h = np.where(in_whl > 0.05, np.maximum(h, whl_h), h)
        whl_col = np.array([0.48, 0.45, 0.395], dtype=np.float32)
        albedo = albedo * (1.0 - in_whl[..., None]) + whl_col * in_whl[..., None]
        if di == 0:
            # Pale painted index tick on the brightness wheel; albedo only, so the cylinder and
            # ridge shading below light it like the rest of the wheel face.
            my = dial_cy + WHEEL_MARK_DY[wheel_pos] * ss
            d_mark = _sdf_rbox(xx, yy, dcx, my, 3.0 * ss, 0.75 * ss, 0.5 * ss)
            in_mark = (1.0 - _smoothstep(-0.4 * ss, 0.4 * ss, d_mark)) * in_whl
            albedo = albedo * (1.0 - in_mark[..., None]) + WHEEL_MARK_COL * in_mark[..., None]
        roughness = roughness * (1.0 - in_whl) + 0.44 * in_whl

    # --- 2. Degauss Recessed Pill Micro-Button ---
    dg_cx, dg_cy = W * 0.435, H * 0.56
    d_dg_well = _sdf_rbox(xx, yy, dg_cx, dg_cy, 7.6 * ss, 5.2 * ss, 3.6 * ss)
    in_dg_well = 1.0 - _smoothstep(-0.8 * ss, 1.0 * ss, d_dg_well)
    alpha = np.maximum(alpha, 1.0 - _smoothstep(1.0 * ss, 3.0 * ss, d_dg_well))
    h -= in_dg_well * 5.2
    albedo *= 1.0 - in_dg_well[..., None] * 0.45

    dg_cap_cy = dg_cy + (PRESS_SHIFT_PX * ss if degauss_down else 0.0)
    d_dg_cap = _sdf_rbox(xx, yy, dg_cx, dg_cap_cy, 5.6 * ss, 3.2 * ss, 2.4 * ss)
    in_dg_cap = 1.0 - _smoothstep(-0.6 * ss, 0.6 * ss, d_dg_cap)
    dg_dome = (1.0 - _smoothstep(-2.4 * ss, 0.4 * ss, d_dg_cap)) * 3.8
    h = np.where(in_dg_cap > 0.05, -2.6 - (PRESS_DEPTH if degauss_down else 0.0) + dg_dome, h)
    cap_col = np.array([0.44, 0.415, 0.365], dtype=np.float32) * (PRESS_DARKEN if degauss_down else 1.0)
    albedo = albedo * (1.0 - in_dg_cap[..., None]) + cap_col * in_dg_cap[..., None]
    roughness = roughness * (1.0 - in_dg_cap) + 0.36 * in_dg_cap

    # --- 3. Metallic-Rimmed Recessed Circular LED Sockets (ACT & PWR) ---
    led_cy_px = out_h * 0.47
    act_cx_px = out_w * 0.565
    pwr_cx_px = out_w * 0.675
    sockets = {"act": (act_cx_px, led_cy_px), "pwr": (pwr_cx_px, led_cy_px)}

    for lcx_px in (act_cx_px, pwr_cx_px):
        lcx, lcy = lcx_px * ss, led_cy_px * ss
        dist = np.hypot(xx - lcx, yy - lcy)
        # Outer recessed bezel collar in plastic
        outer_r = 6.2 * ss
        ring_r = 4.9 * ss
        lens_r = 3.2 * ss
        alpha = np.maximum(alpha, 1.0 - _smoothstep(outer_r + 0.4 * ss, outer_r + 2.6 * ss, dist))
        collar = 1.0 - _smoothstep(outer_r - 0.8 * ss, outer_r + 0.8 * ss, dist)
        ring = (1.0 - _smoothstep(ring_r - 0.5 * ss, ring_r + 0.5 * ss, dist)) * _smoothstep(lens_r - 0.4 * ss, lens_r + 0.6 * ss, dist)
        lens = 1.0 - _smoothstep(lens_r - 0.5 * ss, lens_r + 0.5 * ss, dist)

        # Plastic crater -> raised dark metallic bezel ring -> recessed glass dome
        h -= collar * 3.2
        h += ring * 2.1
        # Unlit dark dome curve inside socket
        dome_t = np.clip(1.0 - (dist / max(lens_r, 1e-5)) ** 2, 0.0, 1.0)
        h = np.where(lens > 0.1, -3.2 + np.sqrt(dome_t) * 2.2, h)

        ring_col = np.array([0.23, 0.22, 0.21], dtype=np.float32)
        lens_col = np.array([0.11, 0.11, 0.10], dtype=np.float32)
        albedo = albedo * (1.0 - ring[..., None]) + ring_col * ring[..., None]
        albedo = albedo * (1.0 - lens[..., None]) + lens_col * lens[..., None]
        metal = np.maximum(metal, ring * 0.72)
        roughness = roughness * (1.0 - ring) + 0.26 * ring
        roughness = roughness * (1.0 - lens) + 0.14 * lens

    # --- 4. Mechanical Square Power Switch ---
    pw_cx, pw_cy = W * 0.855, H * 0.49
    d_pw_well = _sdf_rbox(xx, yy, pw_cx, pw_cy, 15.0 * ss, 13.0 * ss, 3.0 * ss)
    in_pw_well = 1.0 - _smoothstep(-1.0 * ss, 1.2 * ss, d_pw_well)
    alpha = np.maximum(alpha, 1.0 - _smoothstep(1.2 * ss, 3.6 * ss, d_pw_well))
    h -= in_pw_well * 7.8
    albedo *= 1.0 - in_pw_well[..., None] * 0.65

    pw_cap_cy = pw_cy + (PRESS_SHIFT_PX * ss if power_in else 0.0)
    d_pw_cap = _sdf_rbox(xx, yy, pw_cx, pw_cap_cy, 12.2 * ss, 10.2 * ss, 2.0 * ss)
    in_pw_cap = 1.0 - _smoothstep(-0.7 * ss, 0.7 * ss, d_pw_cap)
    # Chamfered raised keycap + gentle concave spherical thumb dish in the center
    cap_bevel = 1.0 - _smoothstep(-2.4 * ss, 0.5 * ss, d_pw_cap)
    r_dish = np.hypot((xx - pw_cx) / (11.5 * ss), (yy - pw_cap_cy) / (9.5 * ss))
    dish = -1.35 * np.maximum(0.0, 1.0 - r_dish * r_dish)
    pw_h = -1.6 - (PRESS_DEPTH if power_in else 0.0) + cap_bevel * 4.4 + dish
    h = np.where(in_pw_cap > 0.05, pw_h, h)
    pw_col = np.array([0.56, 0.525, 0.465], dtype=np.float32) * (PRESS_DARKEN if power_in else 1.0)
    albedo = albedo * (1.0 - in_pw_cap[..., None]) + pw_col * in_pw_cap[..., None]
    roughness = roughness * (1.0 - in_pw_cap) + 0.46 * in_pw_cap

    h += grain * (alpha > 0.05)

    # Shade 3D heightfield first
    rgb = _shade_heightfield(h, albedo, roughness, metal, slope_scale=0.58, ao_radius=12, ao_strength=0.72, shadow_steps=10, shadow_strength=0.46)

    # --- 5. Crisp Silk-Screened 90s Hardware Icons & Labels ---
    # Rendered at 4x onto an overlay so icons sit cleanly on the live beige chin too
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dr = ImageDraw.Draw(ov)

    # Brightness sun icon above left dial
    sun_x, sun_y = dial_xs[0], H * 0.165
    sr = 2.6 * ss
    dr.ellipse([sun_x - sr, sun_y - sr, sun_x + sr, sun_y + sr], outline=INK_DARK, width=max(1, round(1.1 * ss)))
    for ang in np.linspace(0, 2 * np.pi, 8, endpoint=False):
        r0, r1 = 3.9 * ss, 5.3 * ss
        dr.line(
            [sun_x + r0 * np.cos(ang), sun_y + r0 * np.sin(ang), sun_x + r1 * np.cos(ang), sun_y + r1 * np.sin(ang)],
            fill=INK_DARK,
            width=max(1, round(1.0 * ss)),
        )

    # Contrast half-circle icon above right dial
    cn_x, cn_y = dial_xs[1], H * 0.165
    cr = 4.2 * ss
    dr.ellipse([cn_x - cr, cn_y - cr, cn_x + cr, cn_y + cr], outline=INK_DARK, width=max(1, round(1.1 * ss)))
    dr.pieslice([cn_x - cr, cn_y - cr, cn_x + cr, cn_y + cr], start=90, end=270, fill=INK_DARK)

    # Classic CRT degauss icon (U-magnet with diagonal slash) above degauss pill
    dx_i, dy_i = dg_cx, H * 0.265
    mw, mh = 3.2 * ss, 3.0 * ss
    lw = max(1, round(1.1 * ss))
    dr.arc([dx_i - mw, dy_i - mh, dx_i + mw, dy_i + mh], start=180, end=360, fill=INK_DARK, width=lw)
    dr.line([dx_i - mw, dy_i, dx_i - mw, dy_i + 3.0 * ss], fill=INK_DARK, width=lw)
    dr.line([dx_i + mw, dy_i, dx_i + mw, dy_i + 3.0 * ss], fill=INK_DARK, width=lw)
    dr.line([dx_i - 4.4 * ss, dy_i - 2.8 * ss, dx_i + 4.4 * ss, dy_i + 3.8 * ss], fill=INK_DARK, width=max(1, round(1.0 * ss)))

    # Power icon printed right on the mechanical square keycap
    pr = 4.3 * ss
    pic = pw_cap_cy  # the glyph is printed on the cap, so it moves with it
    dr.arc([pw_cx - pr, pic - pr, pw_cx + pr, pic + pr], start=305, end=235, fill=(58, 53, 46, 210), width=max(1, round(1.25 * ss)))
    dr.line([pw_cx, pic - pr - 1.2 * ss, pw_cx, pic - 0.6 * ss], fill=(58, 53, 46, 210), width=max(1, round(1.25 * ss)))

    # ACT / PWR and POWER silkscreened micro-labels
    f_lbl = ImageFont.truetype(str(font_path), round(5.6 * scale * ss))
    for text, lx_c, ly_c in [
        ("ACT", act_cx_px * ss, H * 0.72),
        ("PWR", pwr_cx_px * ss, H * 0.72),
        ("POWER", pw_cx, H * 0.81),
    ]:
        tw = f_lbl.getlength(text)
        dr.text((lx_c - tw * 0.5, ly_c), text, font=f_lbl, fill=INK_DARK)

    # Composite silkscreen overlay over shaded hardware
    ov_arr = np.asarray(ov, dtype=np.float32) / 255.0
    ov_a = ov_arr[:, :, 3]
    ov_rgb = ov_arr[:, :, :3]
    out_a = ov_a + alpha * (1.0 - ov_a)
    safe_out = np.maximum(out_a, 1e-4)
    out_rgb = (ov_rgb * ov_a[..., None] + rgb * (alpha * (1.0 - ov_a))[..., None]) / safe_out[..., None]

    img = _downsample_rgba(np.clip(out_rgb, 0.0, 1.0), out_a, out_w, out_h)
    if sockets_out is not None:
        sockets_out.update(sockets)
    return img
