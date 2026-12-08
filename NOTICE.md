# Third-party material

## Clawd 400 (animation frames)

`assets/sheets/`, `assets/meta/` and the Clawd cells in `shaders/clawdtron-atlas.png` come from
[Clawd 400](https://github.com/khiqwq/clawd-400) by 风花叶 (fenghuaye), licensed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Changes: frames were cropped from the
original GIFs into sprite sheets, re-timed into a schedule, and packed into a texture atlas.

Clips added for the v2 live-chin pools (Clawd 400 numbers): 022 024 056 087 175 181 182 183 192 194
196 197 204 209 214 218 222 224 225 226 228 232 297 302 321 338 339 349 350 351 352 353 354 355 356
357 358 359 360 361 363 364 365 366 367 368 369 370 371 372 373 374, converted from the original
GIFs by `build/gif2sheet.py` (nearest-neighbour 12x downsample, no other change to the art).

> Clawd 400 by 风花叶 — CC BY 4.0 — https://github.com/khiqwq/clawd-400

Upstream notice: unofficial fan art. Claude, Claude Code and the Clawd character are trademarks of
Anthropic; the licences grant no rights to the trademarks or to the character itself. This project
is not affiliated with or endorsed by Anthropic, and it is free and non-commercial.

## Hammster/windows-terminal-shaders

Parts of the glass (curve, overscan, black level, grain) started from `crt.hlsl` in
[Hammster/windows-terminal-shaders](https://github.com/Hammster/windows-terminal-shaders)
(commit 2f569293), released under CC0 1.0. No notice is required; credited anyway.

## microsoft/terminal: Retro.hlsl

The scanline and additive glow idea comes from `samples/PixelShaders/Retro.hlsl` in
[microsoft/terminal](https://github.com/microsoft/terminal) (commit 83aff8d6). The code here is rewritten.

    Copyright (c) Microsoft Corporation. All rights reserved.

    Permission is hereby granted, free of charge, to any person obtaining a copy
    of this software and associated documentation files (the "Software"), to deal
    in the Software without restriction, including without limitation the rights
    to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
    copies of the Software, and to permit persons to whom the Software is
    furnished to do so, subject to the following conditions:
    
    The above copyright notice and this permission notice shall be included in all
    copies or substantial portions of the Software.
    
    THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
    IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
    FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
    AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
    LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
    OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
    SOFTWARE.

## Fluent Emoji

`assets/emoji/cherry.png` and `assets/emoji/star.png` (also baked into the atlas) are from
[microsoft/fluentui-emoji](https://github.com/microsoft/fluentui-emoji).

    Copyright (c) Microsoft Corporation.

    Permission is hereby granted, free of charge, to any person obtaining a copy
    of this software and associated documentation files (the "Software"), to deal
    in the Software without restriction, including without limitation the rights
    to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
    copies of the Software, and to permit persons to whom the Software is
    furnished to do so, subject to the following conditions:
    
    The above copyright notice and this permission notice shall be included in all
    copies or substantial portions of the Software.
    
    THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
    IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
    FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
    AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
    LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
    OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
    SOFTWARE.

## Mega Bezel

Reflecting the screen onto the bezel is an idea taken from
[HyperspaceMadness/Mega_Bezel](https://github.com/HyperspaceMadness/Mega_Bezel). No code was copied.

## Maple Mono

The labels baked into the atlas were rendered with [Maple Mono NF CN](https://github.com/subframe7536/maple-font)
(SIL Open Font License 1.1). The font itself is not included.
