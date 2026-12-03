// crt-lite.hlsl - the glass part of clawdtron on its own: curved glass, integer-row
// scanlines that spare bright text strokes (CJK stays readable), capped phosphor glow.
// No bezel art, no chin, no image file needed.
// https://github.com/JonathanLye/clawdtron
//
// Attribution
//   Curve, bezel, overscan, blacklevel, grain and edge bloom come from
//   Hammster/windows-terminal-shaders crt.hlsl (commit 2f569293), CC0 1.0.
//   The scanline + additive glow idea (and the 0.5 scanline factor) comes from
//   microsoft/terminal samples/PixelShaders/Retro.hlsl (commit 83aff8d6),
//   Copyright (c) Microsoft Corporation, MIT License. The code here is rewritten:
//   integer-pixel period, brightness-dependent depth, 25-tap normalized glow.
//
// Target: Windows Terminal 1.25+, ps_4_0, entry point main. MIT License (see LICENSE).

struct PSInput {
  float4 pos : SV_POSITION;
  float2 uv : TEXCOORD0;
};

Texture2D shaderTexture : register(t0);
SamplerState samplerState : register(s0);

cbuffer PixelShaderSettings : register(b0) {
  float  Time;        // seconds since the shader was enabled
  float  Scale;       // UI scale (1.25 at 125%)
  float2 Resolution;  // size of shaderTexture in pixels
  float4 Background;  // background colour, rgba
};

// ===================== Tunables =====================

// --- Switches (1 = on, 0 = off) ---
#define ENABLE_CURVE            1      // curved glass + bezel
#define ENABLE_OVERSCAN         1      // small margin between picture and bezel
#define ENABLE_BLACKLEVEL       1      // lifted black, like an unlit tube
#define ENABLE_SCANLINES        1      // horizontal scanlines
#define ENABLE_GLOW             1      // soft phosphor glow around text
#define ENABLE_GRAIN            1      // film grain
#define ENABLE_EDGE_BLOOM       0      // left-edge highlight from Hammster's crt.hlsl

// --- Scanlines ---
#define SCAN_PERIOD             3.0    // rows per scanline cycle, in real screen pixels; whole number, 2 = finest, 3 = default
#define SCAN_DARK_ROWS          1.0    // how many rows of each cycle are dimmed; keep below SCAN_PERIOD
#define SCAN_DEPTH_DARK         0.50   // dimming on dark pixels (background, glow); 0.5 = original retro effect
#define SCAN_DEPTH_BRIGHT       0.15   // dimming on bright pixels (text strokes); lower = sharper text
#define SCAN_PROTECT_LO         0.20   // brightness where stroke protection starts (0..1)
#define SCAN_PROTECT_HI         0.60   // brightness where stroke protection is complete (0..1)
#define SCAN_BACKDROP           1.00   // how much the scanlines also dim the wallpaper seen through the terminal (0..1)

// --- Glow ---
#define GLOW_STRENGTH           0.45   // glow gain; the original effect was about 1.8, which filled the characters in
#define GLOW_CAP                0.22   // most brightness the glow may add to one pixel; keeps the holes inside characters dark
#define GLOW_SPREAD             1.25   // distance between glow samples in pixels at 100% scale; keep below 1.6
#define GLOW_SIGMA_TAPS         1.10   // softness of the glow, in sample steps; lower = tighter
#define GLOW_TAPS               5      // samples per side (5 = 25 samples; the original used 13 = 169)

// --- Glass ---
#define CURVE_INTENSITY         1.0    // curvature of the glass; 0 = flat
#define OVERSCAN_PERCENTAGE     0.02   // margin between picture and bezel
#define BLACKLEVEL_FLOOR        0.05   // darkest value the screen can show
#define GRAIN_INTENSITY         0.015  // grain strength

// --- Edge bloom (only used when ENABLE_EDGE_BLOOM is 1) ---
#define EDGE_BLOOM_OFFSET       0.0015 // horizontal offset of the comparison sample, in uv
#define EDGE_BLOOM_STRENGTH     0.3    // highlight strength

// ===================== End of tunables =====================

#if ENABLE_CURVE
float2 transformCurve(float2 uv) {
  uv -= 0.5;
  float r = (uv.x * uv.x + uv.y * uv.y) * CURVE_INTENSITY;
  uv *= 4.2 + r;
  uv *= 0.25;
  uv += 0.5;
  return uv;
}
#endif

// Brightest channel, so that saturated blue / magenta text counts as bright too.
float peak(float3 c) {
  return max(c.r, max(c.g, c.b));
}

#if ENABLE_GLOW
// Normalized gaussian over GLOW_TAPS x GLOW_TAPS bilinear samples.
// The weights depend only on constants, so the compiler folds them.
float3 glow(float2 uv) {
  float2 stepUv = GLOW_SPREAD * Scale / Resolution;
  float3 acc = float3(0, 0, 0);
  float wsum = 0;
  float mid = (GLOW_TAPS - 1) * 0.5;
  [unroll] for (int i = 0; i < GLOW_TAPS; i++) {
    [unroll] for (int j = 0; j < GLOW_TAPS; j++) {
      float2 o = float2(i - mid, j - mid);
      float w = exp(-0.5 * dot(o, o) / (GLOW_SIGMA_TAPS * GLOW_SIGMA_TAPS));
      acc += shaderTexture.SampleLevel(samplerState, uv + o * stepUv, 0).rgb * w;
      wsum += w;
    }
  }
  float3 g = acc / wsum * GLOW_STRENGTH;
  // Cap the added light without changing its hue.
  float m = peak(g);
  return g * min(1.0, GLOW_CAP / max(m, 0.0001));
}
#endif

#if ENABLE_GRAIN
#define GRAIN_A0  0.151015505647689
#define GRAIN_A1 -0.5303572634357367
#define GRAIN_A2  1.365020122861334
#define GRAIN_B0  0.132089632343748
#define GRAIN_B1 -0.7607324991323768

float permute(float x) {
  x *= (34 * x + 1);
  return 289 * frac(x * 1 / 289.0);
}

float rand(inout float state) {
  state = permute(state);
  return frac(state / 41.0);
}

float3 grain(float3 color, float2 uv) {
  float3 m = float3(uv, Time % 5 / 5) + 1.0;
  float state = permute(permute(m.x) + m.y) + m.z;

  float p = 0.95 * rand(state) + 0.025;
  float q = p - 0.5;
  float r2 = q * q;

  float g = q * (GRAIN_A2 + (GRAIN_A1 * r2 + GRAIN_A0) / (r2 * r2 + GRAIN_B1 * r2 + GRAIN_B0));
  color += GRAIN_INTENSITY * g;
  return saturate(color);
}
#endif

float4 main(PSInput pin) : SV_TARGET {
  float4 pos = pin.pos;
  float2 uv = pin.uv;

  #if ENABLE_CURVE
  uv = transformCurve(uv);

  // Outer box
  if (uv.x < -0.025 || uv.y < -0.025) return float4(0.00, 0.00, 0.00, 1.0);
  if (uv.x >  1.025 || uv.y >  1.025) return float4(0.00, 0.00, 0.00, 1.0);
  // Bezel
  if (uv.x < -0.015 || uv.y < -0.015) return float4(0.03, 0.03, 0.03, 1.0);
  if (uv.x >  1.015 || uv.y >  1.015) return float4(0.03, 0.03, 0.03, 1.0);
  // Screen border
  if (uv.x < -0.001 || uv.y < -0.001) return float4(0.00, 0.00, 0.00, 1.0);
  if (uv.x >  1.001 || uv.y >  1.001) return float4(0.00, 0.00, 0.00, 1.0);
  #endif

  // screenuv is the glass; uv is where we read the terminal picture.
  float2 screenuv = uv;
  #if ENABLE_OVERSCAN
  uv = (uv - 0.5) / (1.0 - OVERSCAN_PERCENTAGE) + 0.5;
  #endif

  // The terminal picture. Alpha is premultiplied; the wallpaper shows through
  // wherever alpha is below 1.
  float4 color;
  if (uv.x < 0.0 || uv.y < 0.0 || uv.x > 1.0 || uv.y > 1.0) {
    color = saturate(float4(Background.rgb * 0.1, 0));
  } else {
    color = shaderTexture.Sample(samplerState, uv);
  }

  #if ENABLE_EDGE_BLOOM
  {
    float3 left = shaderTexture.Sample(samplerState, uv + float2(-EDGE_BLOOM_OFFSET, 0) * Scale).rgb;
    color.rgb = saturate(color.rgb + (color.rgb - left) * EDGE_BLOOM_STRENGTH);
  }
  #endif

  // Brightness of the sharp picture, taken before the glow is added. The
  // scanlines use it to tell text strokes from background and glow.
  float sharp = peak(color.rgb);

  #if ENABLE_GLOW
  // Light only: alpha is left alone, so the glow does not hide the wallpaper.
  color.rgb = saturate(color.rgb + glow(uv));
  #endif

  #if ENABLE_BLACKLEVEL
  color.rgb = max(color.rgb, BLACKLEVEL_FLOOR);
  #endif

  #if ENABLE_SCANLINES
  {
    // Whole screen rows, so every cycle is identical at any UI scale.
    float row = fmod(floor(pos.y), SCAN_PERIOD);
    float isDark = step(row, SCAN_DARK_ROWS - 0.5);
    float protect = smoothstep(SCAN_PROTECT_LO, SCAN_PROTECT_HI, sharp);
    float depth = lerp(SCAN_DEPTH_DARK, SCAN_DEPTH_BRIGHT, protect) * isDark;
    color.rgb *= 1.0 - depth;
    // Dim the wallpaper behind the terminal on the same rows.
    color.a = saturate(color.a);
    color.a = 1.0 - (1.0 - color.a) * (1.0 - depth * SCAN_BACKDROP);
  }
  #endif

  #if ENABLE_GRAIN
  color.rgb = grain(color.rgb, screenuv);
  #endif

  return color;
}
