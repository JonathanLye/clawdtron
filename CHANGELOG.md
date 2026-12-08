# Changelog

All notable changes to this project are written down here.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [2.0.0] - 2026-12-08

### Added

- **Live chin.** Each Claude Code moment maps to a pool of Clawd 400 clips instead of one fixed state: thinking, plan mode, editing, reading, searching, the web, MCP tools, subagents, waiting for you, tool errors (with a separate "404" pool), rate limits and server errors, compacting, done, after-work, idle, model switch, session start and end.
- Bash commands are sorted by the command they start with: tests, git, merge, push and deploy, `gh pr merge`, installs, `sudo`, archives, network and reboots each have their own pool.
- One-shot clips play exactly once, frame by frame: the hook steps the playhead at the clip's own frame times, then hands over to a follow-up scene.
- Looping pools re-pick a random member every 12 s (20 s for after-work and idle), with one random seed per tmux pane.
- Seasonal clips in the start, done and after-work pools: Christmas, New Year, Halloween, and Spring Festival and Mid-Autumn for 2027-2030.
- **Helper Clawds** for running subagents, each looping its own work clip, with arrival and leaving clips. When the chin runs out of room they shrink, then a "+N" tag stands in for the rest. Helpers still running in the background stay after the turn ends.
- **Live hardware.** PWR LED (standby, session, needs you), ACT LED (tool running, red on failure), power switch, degauss button with a screen wobble when compaction starts, and a brightness wheel that follows the effort level.
- **Louver context meter**, fed by `hooks/clawd-meter.sh` from the Claude Code statusline: green, amber from 60 %, red at 85 % and above.
- New default nameplate, variant **C**: a brass-rimmed navy enamel badge. `BADGE_VARIANT` and `LOUVER_METER` in `build/build_atlas.py` pick the hardware look.
- `hooks/claude-settings.example.json` wires all 16 hook events the hook acts on.
- `build/gif2sheet.py` and `build/fetch_clawd400.sh` to turn Clawd 400 GIFs into sprite sheets.

### Changed

- **Channel protocol v2.** The tmux status row now carries six colour groups (scene, random seed, playhead, hardware, team, meter) after the marker. The shader measures the cell width from the marker, so the channel follows font size and scaling. `build/protocol.py` is the single description of the layout.
- The hook is split into `hooks/clawd-state.sh` (I/O), `hooks/clawd-lib.sh` (decisions) and the generated `hooks/clawd-pools.sh` (pool tables).
- The hook needs bash 5 or newer and does nothing on older bash. Every tmux call runs under a 2 s timeout.
- Performance: fewer glow taps (25 to 21, fitted bilinear), an early exit in the marker-row search, chin-only reads and cheaper falloffs. A test holds the shader to an instruction-slot budget (when `fxc.exe` is available).
- Tests: a 26-test core suite covering the build output, the protocol, the hook, the meter, the pools and the shader layout.

## [1.0.0] - 2026-12-03

First public release.

### Added

- `shaders/clawdtron.hlsl`: the full monitor. Curved glass with CJK-friendly scanlines and a capped glow, a plastic case with screen light on the bezel, and a chin with nameplate, louvers, controls and an idle Clawd on a day schedule.
- `shaders/crt-lite.hlsl`: just the curved glass and scanlines.
- `install.ps1`: installs either shader into Windows Terminal with a settings backup, content-hashed file names, a Shift+F10 toggle, and `-Remove`.
- tmux mode (`tmux/clawdtron.tmux.conf`): tmux keeps the bottom rows empty and paints a marker, so the chin covers those rows instead of squeezing the glass.
- `hooks/clawd-state.sh`: a Claude Code hook that shows ten states on the chin.
- oh-my-posh theme and PowerShell profile snippet.
