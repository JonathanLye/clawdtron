#!/usr/bin/env bash
# Tell the clawdtron shader what Claude Code is doing in this pane (channel v2, build/protocol.py).
#
# Claude Code runs this (async) on its hook events with the event JSON on stdin.
# clawd_decide (hooks/clawd-lib.sh) maps the event to a scene pool (hooks/clawd-pools.sh)
# and the monitor's hardware bits; this script writes them as colours into pane options
#   @clawd_scene (pool id)   @clawd_rand (seed, member)   @clawd_play (frame, wobble)
#   @clawd_hw (power, ACT, switch, effort)   @clawd_team (helpers | leaving, helper frame)
# which tmux paints on its last status row (tmux/clawdtron.tmux.conf) for the shader to read.
# Private pane state: @clawd_seq @clawd_mode @clawd_agents @clawd_effort @clawd_pwr @clawd_sw
# @clawd_seed and the tokens @clawd_tok @clawd_hwtok @clawd_team_tok. @clawd_seq (ms at hook
# start) makes an older hook that finishes last write nothing. @clawd_seed is the pane's loop
# seed (ruling R21): rolled on SessionStart (not compact) and the main Stop, or when the pane
# has none; every other scene write, the steppers' included, reuses it for @clawd_rand.
#
# The shader cannot know when an event happened, so anything with a start time is stepped by
# a short-lived process this script starts detached (setsid -f). Each one owns its colour
# through a token: every write is one tmux command that runs only while the pane option still
# holds the token, and the stepper exits as soon as a newer event has replaced it.
#   --later <token> <pool> <seconds> [seed]
#                                          timed fall-back scene for a looping pool
#   --step <token> <pool> <member> <after_pool> <hold_s> [seed]
#                                          oneshot clip: @clawd_play frames 0..n-1 at the clip's
#                                          frame times (CLAWD_FRAMES), the last frame held until
#                                          hold_s since start, then frame 63 and after_pool;
#                                          the compact clip also decays the wobble 63 -> 0
#                                          (seed: the pane's loop seed for the scene they write;
#                                          without one they roll their own)
#   --act-off <hwtok> <hw colour>          a failed tool shows ACT 2; 0.6 s later this writes
#                                          the colour with ACT 0 (@clawd_hwtok)
#   --team-step <token> <enter|leave> <count>
#                                          helper walk-in (start.0) / walk-out (end.0) frames
#                                          in @clawd_team, then frame 63 (@clawd_team_tok)
# CLAWD_TIME_SCALE (tests only) scales all of these waits; unset it is 1 (see tscale below).
# SubagentStart / SubagentStop change @clawd_agents under flock on clawd-<pane>.lock in
# $XDG_RUNTIME_DIR, or in $HOME/.cache/clawdtron (mode 700) without it (no lock within 1 s, or
# neither directory: the event is skipped).
# SessionStart resets it to 0. The main agent's Stop sets it, under the same lock, to the
# payload's background_tasks entries with type subagent and status running (helpers can
# outlive the turn); no list there, or no lock within 1 s: the count is left alone.
#
# One writer per group (spec 5.2), with one exception: the meter group belongs to
# hooks/clawd-meter.sh, but at a session boundary (SessionStart other than compact, and
# SessionEnd) this script unsets the pane's @clawd_meter inside its guarded write, so a new
# session does not show the last one's context use; effort goes to 0 there as well.
#
# Never blocks and never fails: outside tmux, without tmux or jq, or on any error it does
# nothing, prints nothing and exits 0. Each tmux call runs under timeout 2 when timeout(1) exists.
exec 2>/dev/null
[[ -n ${EPOCHREALTIME:-} ]] || exit 0   # bash 5+ (older bash has no EPOCHREALTIME): do nothing
t0="$EPOCHREALTIME"   # hook start, for @clawd_seq
[[ -n ${TMUX:-} && ${TMUX_PANE:-} =~ ^%[0-9]+$ ]] || exit 0
command -v tmux >/dev/null && command -v jq >/dev/null || exit 0
# every tmux call goes through tm: under timeout 2 when there is one, so a hung server cannot
# keep a hook or stepper around
if command -v timeout >/dev/null; then tm() { timeout 2 tmux "$@"; }; else tm() { tmux "$@"; }; fi

# own directory, through symlinks (dirname-free: only readlink, and only for a link)
src="${BASH_SOURCE[0]}"
[[ $src == */* ]] || src="./$src"
while [[ -L $src ]]; do
  dir="$(cd -P "${src%/*}" && pwd)" || exit 0
  src="$(readlink "$src")" || exit 0
  [[ $src == /* ]] || src="$dir/$src"
done
dir="$(cd -P "${src%/*}" && pwd)" || exit 0
source "$dir/clawd-lib.sh" && source "$dir/clawd-pools.sh" || exit 0
declare -p CLAWD_POOL >/dev/null || exit 0

# hex_to <var> <sig> <g> <b>: clawd_hex into a variable, without a subshell
hex_to() { printf -v "$1" '#%02x%02x%02x' "$2" $((4 * $3 + 2)) $((4 * $4 + 2)); }

# scene_rand <pool name>: sets $scene, $rand and $member (oneshot pools pick a random member;
# the seed is $seed, the pane's loop seed, rolled here when it is not 0..63)
scene_rand() {
  local n="${CLAWD_NMEM[$1]:-0}"
  member=0
  [[ -n ${CLAWD_FRAMES["$1.0"]+x} && $n =~ ^[0-9]+$ ]] && ((n > 0)) && member=$((RANDOM % n))
  [[ ${seed:-} =~ ^[0-9]{1,2}$ ]] && ((10#$seed < 64)) && seed=$((10#$seed)) || seed=$((RANDOM % 64))
  scene=$(clawd_scene_hex "${CLAWD_POOL[$1]}")
  rand=$(clawd_rand_hex "$seed" "$member")
}

# seed_arg <arg>: a stepper's optional seed argument (empty, or 0..63) into $seed; false if bad
seed_arg() {
  seed=""
  [[ -z $1 ]] && return 0
  [[ $1 =~ ^[0-9]{1,2}$ ]] && ((10#$1 < 64)) || return 1
  seed=$((10#$1))
}

refresh=()   # refresh-client -S for every client of the pane's session (filled from a read)

# read_clients: fills refresh from the clients of the pane's session
read_clients() {
  local clients c
  clients=$(tm list-clients -t "$TMUX_PANE" -F '#{client_name}') || return 1
  while IFS= read -r c; do [[ -n $c ]] && refresh+=(\; refresh-client -S -t "$c"); done <<<"$clients"
  return 0
}

# guarded <option> <token> <commands>: one tmux call that runs the commands only while the
# pane option holds the token. False when it does not (or tmux is gone): the stepper stops.
# The marker is printed by the guarded branch itself, so a refresh of a client that went
# away (tmux exits 1) does not stop the stepper.
guarded() {
  local out
  out=$(tm if -F -t "$TMUX_PANE" "#{==:#{$1},$2}" "$3 ; display -p ok" "${refresh[@]}")
  [[ $out == ok* ]]
}

# CLAWD_TIME_SCALE (for tests): a positive number that scales every animation wait - the
# --later delay, the --step frame / wobble / hold times, the --act-off 0.6 s and the
# --team-step frames. Unset, empty or anything but a positive number: 1, the real timing.
# The safety limits (timeout 2, flock -w 1) are never scaled. tscale is per mille.
tscale=1000
if [[ ${CLAWD_TIME_SCALE:-} =~ ^([0-9]{1,4})(\.([0-9]+))?$ ]]; then
  ts="${BASH_REMATCH[3]}000"
  ts=$((10#${BASH_REMATCH[1]} * 1000 + 10#${ts:0:3}))
  ((ts > 0)) && tscale=$ts
fi

# stepper clock: tick sets $now (ms); nap_until <ms> sleeps until that many ms after $start
# (scaled by tscale) by waiting for input on a pipe that never gets any (read -t, no sleep
# process per frame)
tick() { local t="${EPOCHREALTIME/[.,]/}"; now=$((10#$t / 1000)); }
nap_until() {
  local d frac t=$1
  ((tscale == 1000)) || t=$((t * tscale / 1000))
  tick
  d=$((start + t - now))
  if ((d > 0)); then
    printf -v frac '%03d' $((d % 1000))
    read -r -t "$((d / 1000)).$frac" -u "$nap_fd"
  fi
  return 0
}

case ${1:-} in
  --step|--act-off|--team-step)
    LC_ALL=C   # read -t wants a '.' decimal point
    [[ ${EPOCHREALTIME:-} =~ ^[0-9]+[.,][0-9]{6}$ ]] || exit 0
    exec {nap_fd}<> <(:) || exit 0 ;;
esac

if [[ ${1:-} == --later ]]; then   # --later <token> <pool> <seconds> [seed]
  tok="${2:-}" pool="${3:-}" secs="${4:-}"
  [[ $tok =~ ^[0-9.]+$ && $secs =~ ^[0-9]+$ && -n $pool && -n ${CLAWD_POOL[$pool]+x} ]] || exit 0
  seed_arg "${5:-}" || exit 0
  if ((tscale == 1000)); then sleep "$secs"
  else ms=$((10#$secs * tscale)); printf -v secs '%d.%03d' $((ms / 1000)) $((ms % 1000)); sleep "$secs"; fi
  scene_rand "$pool"
  read_clients || exit 0
  tm if -F -t "$TMUX_PANE" "#{==:#{@clawd_tok},$tok}" \
    "set -p -t $TMUX_PANE @clawd_scene '$scene' ; set -p -t $TMUX_PANE @clawd_rand '$rand'" \
    "${refresh[@]}"
  exit 0
fi

if [[ ${1:-} == --step ]]; then   # --step <token> <pool> <member> <after_pool> <hold_s> [seed]
  tok="${2:-}" pool="${3:-}" mem="${4:-}" after="${5:-}" hold="${6:-}"
  [[ $tok =~ ^[0-9.]+$ && $mem =~ ^[0-9]+$ && $hold =~ ^[0-9]+$ && -n $pool ]] || exit 0
  seed_arg "${7:-}" || exit 0
  [[ -n ${CLAWD_FRAMES["$pool.$mem"]+x} ]] || exit 0
  [[ -z $after || -n ${CLAWD_POOL[$after]+x} ]] || exit 0
  read -r -a durs <<<"${CLAWD_FRAMES["$pool.$mem"]}"
  n=${#durs[@]}
  ((n > 63)) && n=63
  ((n > 0)) || exit 0
  wsteps=0
  [[ ${pool%@*} == compact ]] && wsteps=8   # wobble 63, 54, .. 0 at i * 1200/7 ms
  read_clients || exit 0
  tick
  start=$now
  p="set -p -t $TMUX_PANE"
  fi=0 at=0 wi=0 frame=0 wob=0   # at = start time of frame fi
  while ((fi < n || wi < wsteps)); do
    next=-1
    ((fi < n)) && next=$at
    if ((wi < wsteps)); then
      w_at=$((wi * 1200 / 7))
      ((next < 0 || w_at < next)) && next=$w_at
    fi
    while ((fi < n && at <= next)); do frame=$fi at=$((at + 10#${durs[fi]})) fi=$((fi + 1)); done
    while ((wi < wsteps && wi * 1200 / 7 <= next)); do wob=$((63 - 9 * wi)) wi=$((wi + 1)); done
    nap_until "$next"
    hex_to play 22 "$frame" "$wob"
    guarded @clawd_tok "$tok" "$p @clawd_play '$play'" || exit 0
  done
  end=$at   # clip length; the last frame stays up until hold_s, or just ends a longer clip
  ((end < 10#$hold * 1000)) && end=$((10#$hold * 1000))
  nap_until "$end"
  hex_to play 22 63 0
  last="$p @clawd_play '$play'"
  if [[ -n $after ]]; then
    scene_rand "$after"
    last+=" ; $p @clawd_scene '$scene' ; $p @clawd_rand '$rand'"
  fi
  guarded @clawd_tok "$tok" "$last"
  exit 0
fi

if [[ ${1:-} == --act-off ]]; then   # --act-off <hwtok> <hw colour with ACT 0>
  tok="${2:-}" hex="${3:-}"
  [[ $tok =~ ^[0-9.]+$ && $hex =~ ^#1a[0-9a-f]{4}$ ]] || exit 0
  read_clients || exit 0
  tick
  start=$now
  nap_until 600
  guarded @clawd_hwtok "$tok" "set -p -t $TMUX_PANE @clawd_hw '$hex'"
  exit 0
fi

if [[ ${1:-} == --team-step ]]; then   # --team-step <token> <enter|leave> <count after>
  tok="${2:-}" way="${3:-}" count="${4:-}"
  [[ $tok =~ ^[0-9.]+$ && $count =~ ^[0-9]+$ ]] || exit 0
  count=$((10#$count))
  ((count > 31)) && count=31
  case $way in
    enter) clip=start.0 g=$count ;;                 # the new count from the start
    leave) clip=end.0 g=$((count + 1)) ;;           # the leaving helper is still drawn
    *) exit 0 ;;
  esac
  [[ $way == leave ]] && { ((g > 31)) && g=31; g=$((g | 32)); }
  [[ -n ${CLAWD_FRAMES[$clip]+x} ]] || exit 0
  read -r -a durs <<<"${CLAWD_FRAMES[$clip]}"
  n=${#durs[@]}
  ((n > 63)) && n=63
  read_clients || exit 0
  tick
  start=$now at=0
  for ((k = 0; k < n; k++)); do
    nap_until "$at"
    hex_to team 30 "$g" "$k"
    guarded @clawd_team_tok "$tok" "set -p -t $TMUX_PANE @clawd_team '$team'" || exit 0
    at=$((at + 10#${durs[k]}))
  done
  nap_until "$at"
  hex_to team 30 "$count" 63
  guarded @clawd_team_tok "$tok" "set -p -t $TMUX_PANE @clawd_team '$team'"
  exit 0
fi

# hook start in ms (CLAWD_SEQ_MS overrides, for tests)
if [[ ${CLAWD_SEQ_MS:-} =~ ^[0-9]+$ ]]; then seq=$((10#$CLAWD_SEQ_MS))
elif [[ $t0 =~ ^([0-9]+)[.,]([0-9]{3}) ]]; then
  seq=$((10#${BASH_REMATCH[1]} * 1000 + 10#${BASH_REMATCH[2]}))
else printf -v seq '%(%s)T' -1; seq=$((seq * 1000)); fi

# one jq call; fields joined by US (0x1f), newlines and US removed, command = first line only
US=$'\x1f'
IFS="$US" read -r EV TOOL NTYPE SRC CMD AGENT PMODE ERR ELEVEL BGRUN < <(
  jq -r 'def s: if . == null then "" elif type == "string" then . else tostring end
                | gsub("[\n\r\u001f]"; " ");
         [(.hook_event_name | s), (.tool_name | s), (.notification_type | s), (.source | s),
          ((.tool_input.command? // "") | if type == "string" then split("\n")[0] else . end | s),
          (.agent_id | s), (.permission_mode | s), (.error | s), ((.effort.level? // "") | s),
          (.background_tasks? | if type == "array"
             then map(select(type == "object" and .type == "subagent" and .status == "running"))
                  | length | tostring
             else "" end)]
         | join("\u001f")' 2>/dev/null)
[[ -n ${EV:-} ]] || exit 0

# team count: concurrent SubagentStart/Stop hooks read-modify-write @clawd_agents, so they
# take a per-pane lock before the read; no lock within 1 s -> skip the event quietly.
# The main Stop sets the count from its payload under the same lock; without the lock it
# still shows its scene and only leaves the count alone.
# lock_path: sets $lock to clawd-<pane>.lock in $XDG_RUNTIME_DIR, else in $HOME/.cache/clawdtron
# (made with mode 700); never a predictable name in a shared directory like /tmp
lock_path() {
  local d
  if [[ -n ${XDG_RUNTIME_DIR:-} ]]; then d="$XDG_RUNTIME_DIR"
  elif [[ ${HOME:-} == /* ]]; then
    d="$HOME/.cache/clawdtron"
    [[ -d $d ]] || mkdir -p -m 700 "$d" || return 1
  else return 1; fi
  lock="$d/clawd-${TMUX_PANE#%}.lock"
}
lfd="" lock="" bgrun=""
if [[ $EV == SubagentStart || $EV == SubagentStop ]]; then
  command -v flock >/dev/null || exit 0
  lock_path || exit 0
  exec {lfd}>"$lock" || exit 0
  flock -w 1 "$lfd" || exit 0
elif [[ $EV == Stop && -z ${AGENT:-} && ${BGRUN:-} =~ ^[0-9]{1,9}$ ]] && command -v flock >/dev/null; then
  if lock_path && exec {lfd}>"$lock"; then
    if flock -w 1 "$lfd"; then bgrun=$((10#$BGRUN)); else exec {lfd}>&-; lfd=""; fi
  else lfd=""; fi
fi

# one tmux read: pane state + the session's clients
state=$(tm display -p -t "$TMUX_PANE" \
  '#{@clawd_mode}|#{@clawd_agents}|#{@clawd_effort}|#{@clawd_pwr}|#{@clawd_sw}|#{@clawd_seed}' \; \
  list-clients -t "$TMUX_PANE" -F '#{client_name}') || exit 0
{
  IFS='|' read -r MODE AGENTS EFFORT_PREV PWR_PREV SW_PREV SEED_PREV
  while IFS= read -r c; do [[ -n $c ]] && refresh+=(\; refresh-client -S -t "$c"); done
} <<<"$state"
[[ $AGENTS =~ ^[0-9]+$ ]] || AGENTS=0
AGENTS=$((10#$AGENTS))
[[ $EFFORT_PREV =~ ^[0-5]$ ]] || EFFORT_PREV=""
[[ $PWR_PREV =~ ^[0-2]$ ]] || PWR_PREV=""
[[ $SW_PREV =~ ^[01]$ ]] || SW_PREV=""
[[ $SEED_PREV =~ ^[0-9]{1,2}$ ]] || SEED_PREV=""

pool="" needs_you=0 pwr=1 act=0 sw=0 effort=0 reset=0 later_pool="" later_s="" noop=1 fresh=0 reroll=0
while IFS='=' read -r k v; do
  case "$k" in
    pool|needs_you|pwr|act|sw|effort|reset|later_pool|later_s|noop|fresh|reroll) printf -v "$k" '%s' "$v" ;;
  esac
done < <(clawd_decide)
((noop == 0)) || exit 0
[[ $pwr =~ ^[0-2]$ && $act =~ ^[0-2]$ && $sw =~ ^[01]$ && $effort =~ ^[0-5]$ ]] || exit 0
[[ $fresh =~ ^[01]$ && $reroll =~ ^[01]$ ]] || exit 0
seed=""   # the pane's loop seed; scene_rand rolls a new one when this is not 0..63
((reroll)) || seed="$SEED_PREV"

season=$(clawd_season)
[[ -n $pool ]] && pool=$(clawd_seasonal "$pool" "$season")
[[ -n $later_pool ]] && later_pool=$(clawd_seasonal "$later_pool" "$season")
[[ -z $pool || -n ${CLAWD_POOL[$pool]+x} ]] || exit 0
[[ -z $later_pool || ( -n ${CLAWD_POOL[$later_pool]+x} && $later_s =~ ^[0-9]+$ ) ]] || later_pool=""
[[ $later_s =~ ^[0-9]+$ ]] || later_s=0

# a failed tool (main or helper) flashes ACT red: 2 now, back to 0 after 0.6 s (--act-off)
act_off=""
if [[ $EV == PostToolUseFailure ]]; then
  act_off=$(clawd_hw_hex "$pwr" 0 "$sw" "$effort")
  act=2
fi

mode=""
((needs_you)) && mode=needs_you
hw=$(clawd_hw_hex "$pwr" "$act" "$sw" "$effort")
p="set -p -t $TMUX_PANE"
hwtok="$$.$RANDOM"
cmds="$p @clawd_seq $seq ; $p @clawd_mode '$mode' ; $p @clawd_effort $effort ; $p @clawd_pwr $pwr"
cmds+=" ; $p @clawd_sw $sw ; $p @clawd_hw '$hw' ; $p @clawd_hwtok $hwtok"
# session boundary: the last session's context meter goes (back to the global default)
((fresh)) && cmds+=" ; set -p -u -t $TMUX_PANE @clawd_meter"
tok="$$.$RANDOM" oneshot=0
if [[ -n $pool ]]; then
  scene_rand "$pool"   # sets $seed to the seed it used
  # a oneshot clip starts at frame 0 (--step takes it from there); a loop is played by the shader
  if [[ -n ${CLAWD_FRAMES["$pool.0"]+x} ]]; then
    oneshot=1 wob=0
    [[ ${pool%@*} == compact ]] && wob=63
    hex_to play 22 0 "$wob"
  else
    hex_to play 22 63 0
  fi
  cmds+=" ; $p @clawd_scene '$scene' ; $p @clawd_rand '$rand' ; $p @clawd_play '$play'"
  cmds+=" ; $p @clawd_seed $seed ; $p @clawd_tok $tok"
fi

# team writes are not under the @clawd_seq guard: concurrent helper hooks are ordered by the
# lock, not by their start times. A new @clawd_team_tok stops any running walk-in/out.
team=() team_step=() ttok="$$.$RANDOM"
if ((reset)); then
  hex_to thex 30 0 63
  [[ -n $pool ]] || { hex_to play 22 63 0; team=(\; set -p -t "$TMUX_PANE" @clawd_play "$play"); }
  team+=(\; set -p -t "$TMUX_PANE" @clawd_agents 0 \; set -p -t "$TMUX_PANE" @clawd_team_tok "$ttok"
         \; set -p -t "$TMUX_PANE" @clawd_team "$thex")
elif [[ -n $bgrun ]]; then   # main Stop: the helpers still running in the background
  n=$bgrun g=$bgrun
  ((g > 31)) && g=31
  hex_to thex 30 "$g" 63
  team=(\; set -p -t "$TMUX_PANE" @clawd_agents "$n" \; set -p -t "$TMUX_PANE" @clawd_team_tok "$ttok"
        \; set -p -t "$TMUX_PANE" @clawd_team "$thex")
elif [[ -n $lfd ]]; then
  if [[ $EV == SubagentStart ]]; then
    n=$((AGENTS + 1)) g=$((AGENTS + 1))
    ((g > 31)) && g=31
    hex_to thex 30 "$g" 0
    team_step=(enter "$n")
  elif ((AGENTS > 0)); then   # @clawd_agents drops now; the colour keeps the helper until it left
    n=$((AGENTS - 1)) g=$AGENTS
    ((g > 31)) && g=31
    hex_to thex 30 $((g | 32)) 0
    team_step=(leave "$n")
  else
    n=0
    hex_to thex 30 0 63
  fi
  team=(\; set -p -t "$TMUX_PANE" @clawd_agents "$n" \; set -p -t "$TMUX_PANE" @clawd_team_tok "$ttok"
        \; set -p -t "$TMUX_PANE" @clawd_team "$thex")
fi

tm if -F -t "$TMUX_PANE" "#{e|<:#{@clawd_seq},$seq}" "$cmds" "${team[@]}" "${refresh[@]}"
[[ -n $lfd ]] && exec {lfd}>&-   # release the lock; the steppers must not inherit it

# the steppers check their token before every write, so a dropped write starts nothing visible
spawn() { setsid -f "$0" "$@" </dev/null >/dev/null 2>&1; }
if ((oneshot)); then
  spawn --step "$tok" "$pool" "$member" "$later_pool" "$later_s" "$seed"
elif [[ -n $pool && -n $later_pool ]]; then
  spawn --later "$tok" "$later_pool" "$later_s" "$seed"
fi
[[ -n $act_off ]] && spawn --act-off "$hwtok" "$act_off"
((${#team_step[@]})) && spawn --team-step "$ttok" "${team_step[@]}"
exit 0
