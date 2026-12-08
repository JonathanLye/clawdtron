# clawdtron

A pixel shader that turns Windows Terminal into a beige late-90s CRT monitor, with Clawd living on the chin and acting out what Claude Code is doing.

[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Windows Terminal 1.25+](https://img.shields.io/badge/Windows_Terminal-1.25%2B-0078D4)](https://github.com/microsoft/terminal)
[![Claude Code hooks](https://img.shields.io/badge/Claude_Code-hooks-D97757)](#quick-start)
[![Version 2.0.0](https://img.shields.io/badge/version-2.0.0-brightgreen)](CHANGELOG.md)

![clawdtron in Windows Terminal: the chin shows Clawd editing with two helper Clawds and the louver meter](docs/screenshots/hero.png)

## Contents

- [Features](#features)
- [What the chin tells you](#what-the-chin-tells-you)
- [Quick start](#quick-start)
- [How it works](#how-it-works)
- [Customize](#customize)
- [Without tmux](#without-tmux)
- [Troubleshooting and FAQ](#troubleshooting-and-faq)
- [Development](#development)
- [Credits and license](#credits-and-license)
- [Roadmap](#roadmap)

## Features

- **A CRT that keeps text sharp, Chinese included.** The usual CRT recipe makes CJK characters mushy: scanlines cut through thin strokes and the glow fills in the gaps. Here the scanlines sit on whole pixel rows and go easy on bright pixels, and the glow is capped, so strokes stay crisp while the background still looks like a tube.
- **A case that looks like plastic, not a flat frame.** Pebbled texture, light from the screen falling onto the bezel, and a chin with a nameplate, louvers, thumbwheels, a degauss button, a power switch and two LEDs.
- **A live chin.** Inside tmux, Clawd shows what Claude Code is doing in that tab: thinking, editing, running tests, pushing, waiting for you, hitting an error.
  - One-shot moments (session start, done, an error, compacting, a model switch) play their clip exactly once, frame by frame, then hand over to a follow-up.
  - Looping moments pick a random clip from a pool and re-pick every 12 seconds, so a long edit usually doesn't play the same loop for ten minutes.
  - Seasonal clips join the start, done and after-work pools around Christmas, New Year, Halloween, Spring Festival and Mid-Autumn.
- **Helper Clawds for subagents.** Each running subagent gets its own small Clawd beside the main one, with an arrival and a leaving clip.
- **Hardware with real meanings.** The LEDs, power switch, degauss button, brightness wheel and louvers all report something about the session (see the [legend](#the-hardware)).
- **A lite shader.** `crt-lite.hlsl` is just the curved glass and scanlines: no case, no image, works with any profile.

![the chin up close](docs/screenshots/chin.png)

## What the chin tells you

When nothing is going on, Clawd follows a day schedule of about four minutes: walking back and forth, stopping to type, read, have a coffee, nap. With the hook installed and Claude Code running inside tmux, what Claude Code is doing takes over.

![a strip of chin moments](docs/screenshots/moments.png)

| Moment | When | What Clawd does (some of the clips) |
| --- | --- | --- |
| Session start | `SessionStart` | walks in, waves hello, or spin-teleports in; then thinks |
| Thinking | you sent a prompt, or a tool just finished | "Thinking..." at the desk, an idea bulb, chatting |
| Plan mode | any thinking moment while in plan mode | reads an explorer's map, moves kanban cards |
| Running a command | `Bash` | types in a terminal, watches a compile bar, watches logs |
| ... tests | `pytest`, `npm test`, `cargo test`, `go test`, `uv run ... pytest` | the test suite goes green |
| ... git | `git status` / `diff` / `log` / `show` / `commit` | studies a commit graph |
| ... merge | `git merge`, `git rebase` | merges branches |
| ... push | `git push`, `vercel`, `fly deploy`, `kubectl apply` | launches a rocket, uploads to the cloud |
| ... PR merge | `gh pr merge` | pushes the PR through |
| ... install | `npm install`, `pip install`, `uv add`, `cargo add`, `apt install` | hauls a heavy `node_modules` |
| ... sudo | `sudo ...` | sudo unlock |
| ... and more | `tar` / `zip`, `curl` / `ping`, `reboot` / `systemctl restart` | zips up, ping-pong, reboots |
| Editing | `Edit`, `Write`, `MultiEdit`, `NotebookEdit` | laptop typing, Ctrl+S spam, fixing indentation, the missing semicolon |
| Reading | `Read` | scrolls endless docs, reads with glasses |
| Searching | `Grep`, `Glob` | bug hunt with a magnifier, detective on the trail |
| The web | `WebSearch`, `WebFetch` | hunts for wifi, looks through a pirate spyglass |
| MCP tools | any `mcp__*` tool | works a robot arm |
| Starting subagents | `Agent` / `Task` | a mini Clawd out of a hat, pair programming, juggling (by how many are running) |
| Waiting for you | permission prompt, a question, plan approval | pretty please, crossing guard sign, a shocked jump |
| Tool error | a tool failed | blue screen, facepalm, confused head tilt; a "404 not found" page when the error says "not found", "no such file" or 404 |
| Turn failed | rate limit or quota / anything else | low battery, recharging / "this is fine" next to a burning server |
| Compacting | `PreCompact` | zips everything up while the screen wobbles (degauss), then sweeps and vacuums |
| Done | the turn ended | LGTM stamp, thumbs up, victory dance; after-work idling 8 s later |
| Idle | Claude Code's idle notification | yawns, dozes over a book, tucks into bed |
| Model switch | `PreModelSwitch` | a quick change in a phone booth |
| Session end | `SessionEnd` | walks out the door; back to the day schedule 3 s later |

Some notes on the rules:

- Bash commands are sorted by the **first command of the line** only (after any `VAR=value` prefixes), from a fixed list. Anything not on the list, `git add` for example, gets the general "running a command" pool.
- Looping pools re-pick a clip every 12 seconds (20 for after-work and idle). The pick is random, so it can land on the same clip, and some pools (tests, git, MCP) have only one. Each tab keeps its own random seed, rolled again at session start and at the end of each turn.
- Seasonal clips: Christmas (Dec 1-26), New Year (Dec 30-Jan 2), Halloween (Oct 24-31), Spring Festival (two days before to seven days after) and Mid-Autumn (one day either side). The last two follow the lunar calendar, and the hook only has their dates for 2027-2030.
- The animation pools live in [`build/pools.py`](build/pools.py), and the event rules in [`hooks/clawd-lib.sh`](hooks/clawd-lib.sh).

### Helper Clawds

While subagents run, helper Clawds stand beside Clawd and loop their own work clips, each a different one (up to six). A new helper plays an arrival clip in its spot, facing in from its side of the lane, and a leaving clip when its subagent finishes. When the chin runs out of room, they shrink down to 2 px, then the outermost slot shows a "+N" tag for the rest. Helpers that are still running when the main turn ends stay.

### The hardware

![the controls and the louver meter](docs/screenshots/hardware.png)

| Part | What it means |
| --- | --- |
| PWR LED | green: a Claude Code session is running. Amber, steady: standby (no session, or no tmux). Amber, fast blink: Claude needs you (permission prompt, a question, plan approval) |
| ACT LED | flickers like a hard-disk light while a tool runs; flashes red for a moment when a tool fails |
| Power switch | pressed in while a session is alive |
| Degauss button | held down while the screen wobbles, which it does for about a second when compaction starts |
| Brightness wheel | turned to the effort level (low to max) when the hook sees one; otherwise it stays in the middle |
| Louvers | the context meter: the six slots light up left to right with context use. Green below 60 %, amber from 60 %, red at 85 % and above. While tmux runs and the meter is empty they glow very faintly; without tmux they are plain louvers |

## Quick start

There are two halves. The Windows half installs the shader and is all you need for the monitor. The WSL half (tmux, hooks, statusline) makes the chin react to Claude Code. Run steps 2-4 in WSL, from a clone there or from the Windows clone under `/mnt/c/...` (the repo pins LF line endings for everything but the `.ps1` files, so the scripts work from either).

### Requirements

| Side | You need |
| --- | --- |
| Windows | Windows Terminal 1.25 or newer (it uses `experimental.pixelShaderImagePath`, which is fairly new; I've only tested on 1.25), PowerShell 7 for the installer |
| Profile | `"padding": "0"` for tmux mode (and `"scrollbarState": "hidden"` looks better) |
| WSL | tmux 3.2 or newer, bash 5 or newer, `jq` |

### 1. Install the shader (Windows)

```powershell
git clone https://github.com/JonathanLye/clawdtron
cd clawdtron
pwsh -ExecutionPolicy Bypass -File .\install.ps1          # full monitor
pwsh -ExecutionPolicy Bypass -File .\install.ps1 -Lite    # glass only
pwsh -ExecutionPolicy Bypass -File .\install.ps1 -Remove  # take it out again
```

The script finds `settings.json` (Store, Preview, or unpackaged install; pass `-SettingsPath` to choose one), backs it up next to the original, copies the files there and sets `experimental.pixelShaderPath` / `experimental.pixelShaderImagePath` under `profiles.defaults`. It also binds Shift+F10 to toggle the effect, unless you already have a toggle or that key is taken. Re-run it after pulling updates.

The installer does **not** change padding. Set it yourself in `profiles.defaults` (or in one profile):

```json
"padding": "0",
"scrollbarState": "hidden"
```

The shader can only draw inside the terminal's own picture. With padding or a scrollbar you get a strip of plain background around the case, and tmux mode can't read its status row (see [How it works](#how-it-works)).

<details>
<summary>Installing by hand instead</summary>

Put this in a profile (or in `defaults`):

```json
"experimental.pixelShaderPath": "C:\\path\\to\\clawdtron\\shaders\\clawdtron.hlsl",
"experimental.pixelShaderImagePath": "C:\\path\\to\\clawdtron\\shaders\\clawdtron-atlas.png",
"padding": "0",
"scrollbarState": "hidden"
```

Windows Terminal caches shaders by file name, so after changing the shader, save it under a new name (the installer does this for you with a content hash in the name).

</details>

The lite shader, without the case:

![crt-lite.hlsl](docs/screenshots/lite.png)

### 2. tmux (WSL)

```sh
tmux -f /path/to/clawdtron/tmux/clawdtron.tmux.conf
# or add to ~/.config/tmux/tmux.conf:
source-file /path/to/clawdtron/tmux/clawdtron.tmux.conf
```

Heads-up: the config also turns tmux mouse mode off and disables the alternate screen (`smcup@`), so Windows Terminal keeps native selection and its own scrollback. If you rely on tmux's own mouse handling, this will feel odd. I haven't tested wheel scrolling and IME input inside tmux much yet.

### 3. The Claude Code hook (WSL)

Copy the four hook files. `clawd-state.sh` loads `clawd-lib.sh` and `clawd-pools.sh` from the folder it really lives in, so they have to stay together:

```sh
mkdir -p ~/.claude/hooks
cp hooks/clawd-state.sh hooks/clawd-lib.sh hooks/clawd-pools.sh hooks/clawd-meter.sh ~/.claude/hooks/
chmod +x ~/.claude/hooks/clawd-state.sh ~/.claude/hooks/clawd-meter.sh
```

Or symlink `clawd-state.sh` and `clawd-meter.sh` from your clone, which keeps them current when you pull.

Then merge the `hooks` block from [`hooks/claude-settings.example.json`](hooks/claude-settings.example.json) into `~/.claude/settings.json`. It wires the 16 events the hook acts on, all `async`. If you already have hooks for some of those events, add the `clawd-state.sh` entry next to yours. The hook does nothing outside tmux, so it's safe to leave on everywhere.

### 4. The context meter (optional)

Hooks don't get the context use, but the statusline does (`context_window.used_percentage` in its JSON). Add one call to your statusline script. In a bash statusline that has read its input into `$input`:

```sh
~/.claude/hooks/clawd-meter.sh "$(jq -r '.context_window.used_percentage // empty' <<<"$input")"
```

From Python, `subprocess.run([os.path.expanduser("~/.claude/hooks/clawd-meter.sh"), str(pct)], timeout=0.5)` inside a `try` does the same. The script never prints anything and exits 0 outside tmux or on bad input, so it can't break your statusline. It only writes to tmux when the value changed.

## How it works

The hook can't talk to the shader directly. A Windows Terminal shader only sees the terminal's picture, so the state travels through the picture itself.

```mermaid
flowchart LR
  A["Claude Code hook event"] --> B["hooks/clawd-state.sh"]
  S["Claude Code statusline"] --> M["hooks/clawd-meter.sh"]
  B --> C["pane-scoped tmux options"]
  M --> C
  C --> D["tmux last status row: marker + 6 colour groups"]
  D --> E["Windows Terminal draws the row"]
  E --> F["pixel shader reads the colours back"]
  F --> G["the chin: Clawd, helpers, LEDs, controls, meter"]
```

tmux keeps its bottom five rows empty (that's the status bar, with every line blank). The last row starts with a marker colour, followed by six groups of four cells: scene, random seed, playhead, hardware, team and meter. Each group is one background colour taken from a pane option, so every tab carries its own values. When the shader sees the marker, it stops squeezing the glass and draws the chin over those empty rows, and reads the groups back from the picture. The shader measures the cell width from the marker, starting at the left edge of the picture; that's why tmux mode needs `"padding": "0"`.

**The playhead stepper.** A shader is stateless: it knows the time since it was loaded, but not when an event happened. So it can't start a clip "now" on its own. For one-shot clips, the hook starts a short-lived background process that writes the frame number into the playhead group at the clip's own frame times, then hands over to the follow-up scene. Every write is guarded by a token, so an older stepper stops at its next write once a newer event has replaced it.

It's a silly channel, but it needs no network and no daemon, and each tab gets its own Clawd. [`build/protocol.py`](build/protocol.py) is the one place the layout is written down (group order, signature colours, how values are packed), The shader's channel code is generated from it, and the tests check the hook and the tmux config against it.

## Customize

### Nameplate and meter

Two constants at the top of [`build/build_atlas.py`](build/build_atlas.py) pick the hardware look:

- `BADGE_VARIANT` chooses the nameplate. `"C"` (the default): a brass-rimmed navy enamel badge with a terracotta scanline "C" on a cream disc. `"A"`: a graphite plate with a chrome tube emblem and chrome lettering. `"B"`: the name molded into the plastic and paint-filled. Only the chosen one is baked into the atlas.
- `LOUVER_METER` turns the backlit louver meter on or off. Off, the louvers are plain again and the shader skips the extra code.

Change one, [rebuild](#development), and re-run `install.ps1`.

### Animation pools

[`build/pools.py`](build/pools.py) lists which Clawd 400 clips play for each moment, whether a pool loops or plays once, and how often a loop switches. The build turns it into the shader's tables and into `hooks/clawd-pools.sh` for the hook. After a rebuild, copy `hooks/clawd-pools.sh` into `~/.claude/hooks/` again (unless you symlinked the hook).

### Shader tuning

Everything adjustable is a `#define` at the top of the shader, grouped and commented. The ones you're most likely to touch:

| Define | What it does |
| --- | --- |
| `CURVE_INTENSITY`, `CURVE_ZOOM` | how curved the glass is, and how much of the case shows |
| `SCAN_DEPTH_DARK`, `SCAN_DEPTH_BRIGHT` | scanline strength on background vs. on text |
| `GLOW_STRENGTH`, `GLOW_CAP` | phosphor glow; raise the cap and characters start to bloom |
| `CASING_BASE_RGB` | the beige |
| `CLAWD_SPEED` | how fast all of Clawd's animations play |
| `ENABLE_*` | switch individual effects off |

`shaders/clawdtron.hlsl` is generated, so edit `build/clawdtron.template.hlsl` if you plan to rebuild. After editing, re-run `install.ps1` (or save under a new file name) because of the shader cache.

### The font

The font is only used to bake the labels on the controls (and the small print on nameplate B). It isn't in the repo because it's 20 MB, but any TTF works: put it at `assets/font.ttf` or pass `--font`. The shipped atlas was built with [Maple Mono NF CN](https://github.com/subframe7536/maple-font) Medium, which is also the font in the screenshots.

### PowerShell prompt

[`powershell/clawdtron.omp.json`](powershell/clawdtron.omp.json) is a plain two-line [oh-my-posh](https://ohmyposh.dev) theme: path, git branch and status, run time if over 3 s, then `❯` on its own line, red after a failed command. Old prompts collapse to just `❯`. [`powershell/profile-snippet.ps1`](powershell/profile-snippet.ps1) sets UTF-8, loads that theme, and turns on history-based inline suggestions in PSReadLine. Copy what you want into `$PROFILE`.

## Without tmux

The chin is 96 DIP tall (120 px at 125% scaling) and has to go somewhere. Without tmux, the shader squeezes the glass to fit above it. That works anywhere, including plain PowerShell tabs, but text is resampled a little, and the mouse and IME box are a few rows off near the bottom.

![a PowerShell tab: glass squeezed above the chin](docs/screenshots/pwsh.png)

A plain tab shows the case, the chin and Clawd's day schedule. The PWR LED stays amber (standby) and the louvers are plain, because there's no tmux row to read Claude Code's state from.

## Troubleshooting and FAQ

**I changed something, but the old shader still shows.**
Windows Terminal caches shaders by file name. Re-run `install.ps1`: it copies the files under names that include a content hash, so a changed file gets a new name.

**The chin covers my last line.**
The chin is 96 DIP tall and tmux reserves five status rows for it, which is the most tmux allows (`status` goes up to 5). So each row has to be at least about 19 DIP tall: the default font size at 125% scaling gives about 25 px (20 DIP) per row. With a smaller font, the chin covers part of your last line; a slightly bigger font size fixes it. With a much bigger font you can lower `status`, but keep the marker line on the last row that tmux shows (`status-format[N]` with N = `status` - 1), because the shader looks for the marker in the bottom rows of the picture.

**Clawd doesn't react to Claude Code.**
The hook is silent by design: when something is missing it does nothing, with no error. Check, in order:
- Claude Code is running inside tmux, started with `clawdtron.tmux.conf`.
- All four hook files are in `~/.claude/hooks/`, and `clawd-state.sh` is executable.
- The `hooks` block is merged into `~/.claude/settings.json`.
- bash is 5 or newer (`bash --version`) and `jq` is installed.
- The profile has `"padding": "0"`. With padding, the shader falls back to the squeezed glass or misreads the status row.

To see whether the hook writes anything, run `tmux show -pqv @clawd_scene` in that pane after Claude Code has done something. It prints a colour like `#0e0206` once the hook has written to this pane, and nothing before that.

**The louver meter stays empty.**
The meter comes from your statusline, not from the hooks (see [step 4](#4-the-context-meter-optional)). Early in a session, Claude Code can report the context use as null, and the meter waits until there's a number. A new session also clears the last session's meter.

**Does this cost performance?**
Some. Both shaders animate (they use the shader's `Time` input), and Windows Terminal then redraws the tab continuously instead of only when text changes. That means some steady GPU use while the effect is on. Shift+F10 (if the installer bound it) toggles the effect off.

### Known limitations

- The curve moves things only on screen. Where you click and where the IME candidate box opens follow the unwarped grid: about one row off near the prompt in tmux mode, up to five columns off near the left and right edges, and around five rows off at the bottom without tmux. Windows Terminal has no way for a shader to remap input ([microsoft/terminal#20419](https://github.com/microsoft/terminal/issues/20419)).
- After you approve a permission prompt, Clawd stays on "waiting" until that tool finishes; there's no hook event for "permission granted".
- I've only run this on one machine (1920x1080, 125%, WSL Ubuntu). The layout tests cover other DPI settings, but real use elsewhere hasn't happened yet.

## Development

The build bakes the atlas and generates the shader and `hooks/clawd-pools.sh`. You need [uv](https://docs.astral.sh/uv/) (or Python with Pillow and NumPy) and a TTF for the labels.

```sh
# rebuild the atlas, the shader and hooks/clawd-pools.sh
uv run --with pillow --with numpy python -I build/build_atlas.py assets shaders --font /path/to/MapleMono-NF-CN-Medium.ttf

# run the tests (28 tests, about 25 s)
uv run --with pillow --with numpy python -m unittest discover -s build/tests
```

The tests cover the hook (events, stepping, helper counts, hostile input, silent exits), the meter colours, the pools, the protocol codec and how tmux renders the status row, and that nothing on the chin overlaps at widths from 300 to 1920 px and scales from 100% to 200%. If `fxc.exe` from the Windows SDK is around (or `FXC` points to it), they also compile both shaders the way Windows Terminal does and check the full shader against an instruction-slot budget. With a font at `assets/font.ttf` (or `CLAWDTRON_FONT` pointing to one), they also rebuild everything and fail if the committed shader, atlas or `hooks/clawd-pools.sh` is stale. Tests whose tools are missing are skipped.

### Repo layout

```
shaders/
  clawdtron.hlsl          the full monitor (generated)
  clawdtron-atlas.png     Clawd frames and the baked hardware (generated)
  crt-lite.hlsl           glass and scanlines only
install.ps1               Windows installer
tmux/clawdtron.tmux.conf  tmux mode: reserved rows and the colour channel
hooks/
  clawd-state.sh          the Claude Code hook (writes the pane's state)
  clawd-lib.sh            the decisions: which event means what, the Bash classifier, seasons
  clawd-pools.sh          pool ids and frame times for the hook (generated)
  clawd-meter.sh          context meter, called from your statusline
  claude-settings.example.json
build/
  build_atlas.py          builds the atlas, the shader and clawd-pools.sh
  clawdtron.template.hlsl the shader source
  pools.py                moments -> animation pools
  protocol.py             the tmux channel layout
  materials.py            the plastic texture, nameplates, louvers and controls
  glowkernel.py           glow filter taps
  gif2sheet.py, fetch_clawd400.sh   turn Clawd 400 GIFs into sprite sheets
  tests/                  the test suite
assets/                   Clawd sprite sheets, clip metadata, emoji stickers
powershell/               oh-my-posh theme and profile snippet
docs/screenshots/         README images
```

## Credits and license

- Clawd animations: **Clawd 400 by 风花叶 — CC BY 4.0 — https://github.com/khiqwq/clawd-400** (cropped, re-timed and packed into the atlas). Upstream notice: unofficial fan art.
- Glass optics start from [Hammster/windows-terminal-shaders](https://github.com/Hammster/windows-terminal-shaders) (CC0) and the Retro sample in [microsoft/terminal](https://github.com/microsoft/terminal) (MIT). Both were heavily reworked.
- The idea of reflecting the screen onto the bezel comes from [Mega Bezel](https://github.com/HyperspaceMadness/Mega_Bezel). No code was taken.
- Stickers: [Fluent Emoji](https://github.com/microsoft/fluentui-emoji) (MIT).

See [NOTICE.md](NOTICE.md) for the full details and license texts.

This is an unofficial fan project and isn't affiliated with or endorsed by Anthropic. Claude, Claude Code and the Clawd character are trademarks of Anthropic; the licenses grant no rights to the trademarks or to the character itself.

My own code is under the [MIT License](LICENSE). The Clawd frames in `assets/` and in the atlas stay under CC BY 4.0.

## Roadmap

- **v2.1:** a guided one-command installer that checks your system (Windows Terminal version, padding, tmux, bash, `jq`) and lets you pick what to install.

See [CHANGELOG.md](CHANGELOG.md) for what changed in each release.
