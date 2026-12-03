# clawdtron

A pixel shader that turns Windows Terminal into a beige CRT monitor from the late 90s, with a little Clawd walking around on the chin. If you run Claude Code inside tmux, Clawd also shows what Claude is doing in that tab: thinking, editing, reading, waiting for you, and so on.

![clawdtron in Windows Terminal, running inside tmux](docs/screenshots/hero.png)

I spent most of my time on two things. The first was keeping text readable, Chinese included. The usual CRT recipe makes CJK characters mushy: scanlines cut through thin strokes and the glow fills in the gaps. Here the scanlines sit on whole pixel rows and go easy on bright pixels, and the glow is capped, so strokes stay sharp while the background still looks like a tube. The second was making the case look like actual plastic instead of a flat frame. There's a pebbled texture, light from the screen falls onto the bezel, and the chin has a nameplate, louvers, thumbwheels and two LEDs.

![the chin up close](docs/screenshots/chin.png)

## What's in the repo

- `shaders/clawdtron.hlsl` + `shaders/clawdtron-atlas.png`: the full monitor (glass, bezel, chin, Clawd).
- `shaders/crt-lite.hlsl`: just the curved glass and scanlines. No image, no chin. Works with any profile.
- `install.ps1`: copies a shader into Windows Terminal and edits `settings.json` for you, with a backup.
- `tmux/clawdtron.tmux.conf` and `hooks/clawd-state.sh`: optional, for "tmux mode" and Clawd's Claude Code states (WSL/Linux side).
- `powershell/`: the oh-my-posh prompt and the PowerShell profile bits I use with it.
- `build/`: the Python that bakes the atlas and generates the shader, if you want to change the art or the layout.

## Install

You need Windows Terminal. I've only tested on 1.25 (the image input, `experimental.pixelShaderImagePath`, is fairly new), and PowerShell 7 for the installer.

```powershell
git clone https://github.com/JonathanLye/clawdtron
cd clawdtron
pwsh -ExecutionPolicy Bypass -File .\install.ps1          # full monitor
pwsh -ExecutionPolicy Bypass -File .\install.ps1 -Lite    # glass only
pwsh -ExecutionPolicy Bypass -File .\install.ps1 -Remove  # take it out again
```

The script finds `settings.json` (Store, Preview, or unpackaged install; pass `-SettingsPath` to choose), backs it up next to the original, copies the files there and sets `experimental.pixelShaderPath` / `experimental.pixelShaderImagePath` under `profiles.defaults`. It also binds Shift+F10 to toggle the effect, unless you already have a toggle or that key is taken. Re-run it after pulling updates. The copied files have a content hash in their names, because Windows Terminal caches shaders by file name and would otherwise keep showing the old one.

If you'd rather do it by hand, put this in a profile (or in `defaults`):

```json
"experimental.pixelShaderPath": "C:\\path\\to\\clawdtron\\shaders\\clawdtron.hlsl",
"experimental.pixelShaderImagePath": "C:\\path\\to\\clawdtron\\shaders\\clawdtron-atlas.png",
"padding": "0",
"scrollbarState": "hidden"
```

`padding` and `scrollbarState` aren't required, but the shader can only draw inside the terminal's own picture. With padding or a scrollbar, you get a strip of plain background between the case and the window edge.

The lite shader without the case:

![crt-lite.hlsl](docs/screenshots/lite.png)

## Without tmux and with tmux

The chin is 96 DIP tall (120 px at 125% scaling) and has to go somewhere. Without tmux, the shader squeezes the glass to fit above it. That works anywhere, including plain PowerShell tabs, but text is resampled a little and the mouse and IME box are a few rows off near the bottom.

![a PowerShell tab: glass squeezed above the chin](docs/screenshots/pwsh.png)

With tmux and `tmux/clawdtron.tmux.conf`, tmux keeps its bottom five rows empty (that's the status bar, with every line blank) and paints a marker colour in the corner of the last row. When the shader sees the marker, it stops squeezing and just draws the chin over those empty rows. Rows map 1:1 again, and the prompt sits right above the chin.

```sh
tmux -f /path/to/clawdtron/tmux/clawdtron.tmux.conf
# or add to ~/.config/tmux/tmux.conf:
source-file /path/to/clawdtron/tmux/clawdtron.tmux.conf
```

The config also turns tmux mouse mode off and disables the alternate screen (`smcup@`). The idea is that Windows Terminal keeps native selection and its own scrollback: without the alternate screen, lines that scroll off end up in the terminal's history. I haven't tested wheel scrolling and IME input inside tmux much yet. If you depend on tmux's own mouse handling, this config will feel odd.

## Clawd and Claude Code

When nothing is going on, Clawd follows a schedule of about four minutes: walking back and forth, stopping to type, read, have a coffee, nap. With the hook installed, the current Claude Code state takes over:

![the ten states](docs/screenshots/states.png)

This only works inside tmux, because that's how the state gets to the shader. The hook sets a tmux option, tmux paints it as a colour into the last status row, and the shader reads that pixel back. It's a silly channel, but it needs no network, no files and no extra process, and each tab gets its own Clawd.

Setup (needs `jq`):

```sh
mkdir -p ~/.claude/hooks
cp hooks/clawd-state.sh ~/.claude/hooks/ && chmod +x ~/.claude/hooks/clawd-state.sh
```

Then merge the `hooks` block from `hooks/claude-settings.example.json` into `~/.claude/settings.json`. The hook runs async and does nothing outside tmux, so it's safe to leave on everywhere.

## PowerShell prompt

`powershell/clawdtron.omp.json` is a plain two-line [oh-my-posh](https://ohmyposh.dev) theme: path, git branch and status, run time if over 3 s, then `❯` on its own line, red after a failed command. Old prompts collapse to just `❯`. `powershell/profile-snippet.ps1` sets UTF-8, loads that theme, and turns on history-based inline suggestions in PSReadLine. Copy what you want into `$PROFILE`.

The screenshots use [Maple Mono NF CN](https://github.com/subframe7536/maple-font) at the default size.

## Tuning

Everything adjustable is a `#define` at the top of `shaders/clawdtron.hlsl`, grouped and commented. The ones you're most likely to touch:

| define | what it does |
| --- | --- |
| `CURVE_INTENSITY`, `CURVE_ZOOM` | how curved the glass is, and how much of the case shows |
| `SCAN_DEPTH_DARK`, `SCAN_DEPTH_BRIGHT` | scanline strength on background vs. on text |
| `GLOW_STRENGTH`, `GLOW_CAP` | phosphor glow; raise the cap and characters start to bloom |
| `CASING_BASE_RGB` | the beige |
| `CLAWD_SPEED` | how fast all of Clawd's animations play |
| `ENABLE_*` | switch individual effects off |

Edit the template in `build/` if you plan to rebuild; `shaders/clawdtron.hlsl` gets overwritten. After editing, save under a new file name or re-run `install.ps1`, because of the shader cache.

## Rebuilding the atlas

```sh
uv run --with pillow --with numpy python -I build/build_atlas.py assets shaders --font /path/to/MapleMono-NF-CN-Medium.ttf
uv run --with pillow --with numpy python -m unittest discover -s build/tests
```

The font is only used to bake the labels on the nameplate and the controls. It isn't in the repo because it's 20 MB, but any TTF works. The tests check the build output, the tmux protocol constants, and that nothing on the chin overlaps at widths from 300 to 1920 px and scales from 100% to 200%. If `fxc.exe` from the Windows SDK is around (or `FXC` points to it), they also compile both shaders the way Windows Terminal does.

## Known issues

- The curve moves things, but only on screen. Where you click and where the IME candidate box opens follow the unwarped grid: about one row off near the prompt in tmux mode, up to five columns off near the left and right edges, and around five rows off at the bottom without tmux. Windows Terminal has no way for a shader to remap input ([microsoft/terminal#20419](https://github.com/microsoft/terminal/issues/20419)).
- The five tmux rows assume about 25 px per row (default font size at 125% scaling). With a much smaller font, raise `status` in the tmux config, or the chin will cover your last line.
- A plain PowerShell tab has the chin and the idle Clawd, but no Claude states (no tmux).
- After you approve a permission prompt, Clawd stays on "wait" until that tool finishes; the hook has no event for "permission granted".
- I've only run this on one machine (1920×1080, 125%, WSL Ubuntu). The layout tests cover other DPI settings, but real use elsewhere hasn't happened yet.

## Credits

- Glass optics start from [Hammster/windows-terminal-shaders](https://github.com/Hammster/windows-terminal-shaders) (CC0) and the Retro sample in [microsoft/terminal](https://github.com/microsoft/terminal) (MIT). Both were heavily reworked.
- The idea of reflecting the screen onto the bezel comes from [Mega Bezel](https://github.com/HyperspaceMadness/Mega_Bezel). No code was taken.
- Clawd animations: Clawd 400 by 风花叶 — CC BY 4.0 — https://github.com/khiqwq/clawd-400 (cropped, re-timed and packed into the atlas).
- Stickers: [Fluent Emoji](https://github.com/microsoft/fluentui-emoji) (MIT).

See [NOTICE.md](NOTICE.md) for the full license texts.

This is an unofficial fan project and isn't affiliated with or endorsed by Anthropic. Claude, Claude Code and the Clawd character are trademarks of Anthropic.

My own code is under the [MIT License](LICENSE). The Clawd frames in `assets/` and in the atlas stay under CC BY 4.0.
