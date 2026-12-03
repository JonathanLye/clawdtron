"""Procedural 4x-supersampled heightfield bakery for the clawdtron CRT hardware sprites.

Generates:
  - Seamless 256x256 injection-molded ABS pebble normal + albedo tile (FFT periodic)
  - 4x-supersampled heightfield-lit brushed-aluminum badge plate (CLAWDTRON CM-96)
  - 4x-supersampled 3D slanted speaker/cooling louver grille over acoustic mesh
  - 4x-supersampled tactile 90s control cluster: Brightness/Contrast knurled thumbwheels,
    Degauss micro-button, metallic-rimmed ACT/PWR LED sockets, mechanical Power Switch.

All baked sprites use a shared top-left studio lighting vector matching clawdtron.template.hlsl
and transparent outer margins so they composite natively onto the live textured beige chin.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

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


def make_badge_plate(font_path: Path, scale: float = 1.25) -> Image.Image:
    """4x-supersampled brushed-aluminum CLAWDTRON nameplate inside a recessed beige pocket."""
    out_w, out_h = round(148.8 * scale), round(38.4 * scale)  # 186x48 at 1.25
    ss = 4
    W, H = out_w * ss, out_h * ss
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    rng = np.random.default_rng(101)

    cx, cy = W * 0.5, H * 0.5
    # Outer recessed molded pocket in beige plastic
    d_pocket = _sdf_rbox(xx, yy, cx, cy, W * 0.455, H * 0.40, 6.0 * ss)
    # Inner metallic brushed aluminum plate
    d_plate = _sdf_rbox(xx, yy, cx, cy, W * 0.432, H * 0.345, 3.8 * ss)

    # Heightfield: flat chin = 0, pocket walls slope down to -6, aluminum plate sits at -1.2 with bevel
    h = np.zeros((H, W), dtype=np.float32)
    pocket_wall = 1.0 - _smoothstep(-3.0 * ss, 2.2 * ss, d_pocket)
    h -= pocket_wall * 6.5

    plate_mask = 1.0 - _smoothstep(-1.0 * ss, 0.8 * ss, d_plate)
    plate_bevel = _smoothstep(-3.2 * ss, 0.2 * ss, d_plate)
    plate_h = -1.2 - plate_bevel * 3.8
    h = np.where(d_plate < 0.8 * ss, np.maximum(h, plate_h), h)

    # Brushed horizontal metal micro-grooves on plate
    row_noise = rng.standard_normal((H, 1)).astype(np.float32)
    fine_x = rng.standard_normal((H, W)).astype(np.float32)
    # Soft horizontal streaks via sliding average
    brush = row_noise * 0.55 + (
        np.roll(fine_x, -2, axis=1) + np.roll(fine_x, -1, axis=1) + fine_x + np.roll(fine_x, 1, axis=1) + np.roll(fine_x, 2, axis=1)
    ) * 0.08
    h += brush * 0.35 * plate_mask

    # Fine ABS pebble on outer pocket rim
    peb = rng.standard_normal((H, W)).astype(np.float32) * 0.14
    h += peb * (1.0 - plate_mask)

    # Albedo, roughness, metalness
    albedo = np.broadcast_to(BEIGE_ALBEDO, (H, W, 3)).copy()
    # Warm champagne-silver anodized aluminum with realistic brushed environment reflection
    vy = np.clip((yy - (cy - H * 0.345)) / max(H * 0.69, 1.0), 0.0, 1.0)
    vx = np.clip((xx - (cx - W * 0.432)) / max(W * 0.864, 1.0), 0.0, 1.0)
    # Brushed metal catches broad overhead light band + soft diagonal sheen
    env_band = 0.86 + 0.24 * np.exp(-((vy - 0.28) / 0.26) ** 2) - 0.14 * np.exp(-((vy - 0.78) / 0.24) ** 2)
    diag_sheen = 0.07 * np.sin((vx * 0.7 + vy * 0.3) * 5.2 + 0.5)
    alu_base = np.array([0.84, 0.815, 0.765], dtype=np.float32) * (env_band + diag_sheen)[..., None]
    alu_base += brush[..., None] * 0.055
    albedo = albedo * (1.0 - plate_mask[..., None]) + np.clip(alu_base, 0.0, 1.0) * plate_mask[..., None]

    # Dark crevice gap between pocket wall and metal plate
    crevice = np.clip(pocket_wall * (1.0 - plate_mask), 0.0, 1.0)
    albedo *= 1.0 - 0.62 * crevice[..., None]

    roughness = np.full((H, W), 0.62, dtype=np.float32) * (1.0 - plate_mask) + np.full((H, W), 0.26, dtype=np.float32) * plate_mask
    metal = plate_mask * 0.42

    # Classic 5-color vintage stripe emblem on left of aluminum plate
    em_x0, em_x1 = int(W * 0.105), int(W * 0.155)
    em_y0, em_y1 = int(H * 0.28), int(H * 0.72)
    d_em = _sdf_rbox(
        xx, yy, 0.5 * (em_x0 + em_x1), 0.5 * (em_y0 + em_y1),
        0.5 * (em_x1 - em_x0), 0.5 * (em_y1 - em_y0), 1.6 * ss,
    )
    em_mask = (1.0 - _smoothstep(-0.6 * ss, 0.6 * ss, d_em)) * plate_mask
    stripe_colors = np.array([
        [0.24, 0.54, 0.36],  # retro green
        [0.74, 0.62, 0.20],  # warm gold
        [0.78, 0.42, 0.20],  # amber orange
        [0.68, 0.24, 0.24],  # muted crimson
        [0.22, 0.44, 0.64],  # classic blue
    ], dtype=np.float32)
    stripe_t = np.clip((yy - em_y0) / max(em_y1 - em_y0, 1), 0.0, 0.999)
    stripe_idx = np.floor(stripe_t * 5.0).astype(np.int32)
    stripe_rgb = stripe_colors[stripe_idx]
    # Glossy enamel pillow bump
    h += em_mask * (0.9 * (1.0 - _smoothstep(-2.0 * ss, 0.0, d_em)))
    albedo = albedo * (1.0 - em_mask[..., None]) + stripe_rgb * em_mask[..., None]
    roughness = roughness * (1.0 - em_mask) + 0.18 * em_mask
    metal = metal * (1.0 - em_mask)

    # Render silkscreened typography into high-res mask (dark etched ink on brushed aluminum)
    txt_img = Image.new("L", (W, H), 0)
    draw = ImageDraw.Draw(txt_img)
    f_main = ImageFont.truetype(str(font_path), round(12.2 * scale * ss))
    f_sub = ImageFont.truetype(str(font_path), round(5.6 * scale * ss))
    # Center spaced CLAWDTRON and subtitle in the aluminum area right of the emblem
    area_l = em_x1 + int(5.0 * ss)
    area_r = int(cx + W * 0.415)
    area_cx = 0.5 * (area_l + area_r)
    main_txt = "CLAWDTRON"
    main_sp = 3.2 * ss
    main_w = sum(f_main.getlength(c) for c in main_txt) + main_sp * (len(main_txt) - 1)
    tx = area_cx - main_w * 0.5
    ty = int(H * 0.24)
    for ch in main_txt:
        draw.text((tx, ty), ch, font=f_main, fill=245)
        tx += f_main.getlength(ch) + main_sp
    sub_txt = "COLOR MONITOR · CM-96"
    sub_sp = 0.9 * ss
    sub_w = sum(f_sub.getlength(c) for c in sub_txt) + sub_sp * (len(sub_txt) - 1)
    sx = area_cx - sub_w * 0.5
    sy = int(H * 0.60)
    for ch in sub_txt:
        draw.text((sx, sy), ch, font=f_sub, fill=220)
        sx += f_sub.getlength(ch) + sub_sp
    ink = (np.asarray(txt_img, dtype=np.float32) / 255.0) * plate_mask
    # Slightly etched recess into aluminum
    h -= ink * 0.65
    ink_col = np.array([0.09, 0.085, 0.08], dtype=np.float32)
    albedo = albedo * (1.0 - ink[..., None] * 0.96) + ink_col * (ink[..., None] * 0.96)
    roughness = roughness * (1.0 - ink) + 0.60 * ink
    metal = metal * (1.0 - ink)

    rgb = _shade_heightfield(h, albedo, roughness, metal, slope_scale=0.55, ao_radius=10, ao_strength=0.62, shadow_steps=8, shadow_strength=0.38)
    # Feather alpha outside pocket bevel so outer corners are strictly transparent (alpha = 0)
    alpha = 1.0 - _smoothstep(1.4 * ss, 4.2 * ss, d_pocket)
    return _downsample_rgba(rgb, alpha, out_w, out_h)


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


def make_ctrl_core(font_path: Path, scale: float = 1.25) -> tuple[Image.Image, dict[str, tuple[float, float]]]:
    """4x-supersampled tactile 90s CRT control cluster.

    Left to right:
      - Brightness & Contrast recessed knurled thumbwheels + icons
      - Degauss recessed pill micro-button + icon
      - ACT & PWR recessed metallic-rimmed circular LED sockets + silkscreened labels
      - Mechanical square Power Switch in a deep beveled well + power glyph
    Returns (RGBA Image 212x60 at 1.25, {"act": (cx, cy), "pwr": (cx, cy)}).
    """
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
    for dcx in dial_xs:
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
        knurl = 0.85 * np.sin((yy - dial_cy) * (2.0 * np.pi / (2.35 * ss)))
        whl_h = -3.8 + cyl_h + knurl * (0.45 + 0.55 * (1.0 - ny_cyl * ny_cyl))
        h = np.where(in_whl > 0.05, np.maximum(h, whl_h), h)
        whl_col = np.array([0.48, 0.45, 0.395], dtype=np.float32)
        albedo = albedo * (1.0 - in_whl[..., None]) + whl_col * in_whl[..., None]
        roughness = roughness * (1.0 - in_whl) + 0.44 * in_whl

    # --- 2. Degauss Recessed Pill Micro-Button ---
    dg_cx, dg_cy = W * 0.435, H * 0.56
    d_dg_well = _sdf_rbox(xx, yy, dg_cx, dg_cy, 7.6 * ss, 5.2 * ss, 3.6 * ss)
    in_dg_well = 1.0 - _smoothstep(-0.8 * ss, 1.0 * ss, d_dg_well)
    alpha = np.maximum(alpha, 1.0 - _smoothstep(1.0 * ss, 3.0 * ss, d_dg_well))
    h -= in_dg_well * 5.2
    albedo *= 1.0 - in_dg_well[..., None] * 0.45

    d_dg_cap = _sdf_rbox(xx, yy, dg_cx, dg_cy, 5.6 * ss, 3.2 * ss, 2.4 * ss)
    in_dg_cap = 1.0 - _smoothstep(-0.6 * ss, 0.6 * ss, d_dg_cap)
    dg_dome = (1.0 - _smoothstep(-2.4 * ss, 0.4 * ss, d_dg_cap)) * 3.8
    h = np.where(in_dg_cap > 0.05, -2.6 + dg_dome, h)
    cap_col = np.array([0.44, 0.415, 0.365], dtype=np.float32)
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

    d_pw_cap = _sdf_rbox(xx, yy, pw_cx, pw_cy, 12.2 * ss, 10.2 * ss, 2.0 * ss)
    in_pw_cap = 1.0 - _smoothstep(-0.7 * ss, 0.7 * ss, d_pw_cap)
    # Chamfered raised keycap + gentle concave spherical thumb dish in the center
    cap_bevel = 1.0 - _smoothstep(-2.4 * ss, 0.5 * ss, d_pw_cap)
    r_dish = np.hypot((xx - pw_cx) / (11.5 * ss), (yy - pw_cy) / (9.5 * ss))
    dish = -1.35 * np.maximum(0.0, 1.0 - r_dish * r_dish)
    pw_h = -1.6 + cap_bevel * 4.4 + dish
    h = np.where(in_pw_cap > 0.05, pw_h, h)
    pw_col = np.array([0.56, 0.525, 0.465], dtype=np.float32)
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
    dr.arc([pw_cx - pr, pw_cy - pr, pw_cx + pr, pw_cy + pr], start=305, end=235, fill=(58, 53, 46, 210), width=max(1, round(1.25 * ss)))
    dr.line([pw_cx, pw_cy - pr - 1.2 * ss, pw_cx, pw_cy - 0.6 * ss], fill=(58, 53, 46, 210), width=max(1, round(1.25 * ss)))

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

    return _downsample_rgba(np.clip(out_rgb, 0.0, 1.0), out_a, out_w, out_h), sockets
