# clawd-lib.sh - pure decision functions for hooks/clawd-state.sh (sourced; no I/O, no tmux).
# Colours follow build/protocol.py: R = group signature, G/B = 4*v+2 for v in 0..63.
# Tested through the hook in build/tests/test_hook.py. Needs bash 5+ like the hook (EPOCHREALTIME there;
# assoc arrays and ${x,,} here).

# clawd_hex <sig> <g> <b> -> #rrggbb
clawd_hex() { printf '#%02x%02x%02x' "$1" $((4 * $2 + 2)) $((4 * $3 + 2)); }

# clawd_scene_hex <pool_id 0..4095>: G = high 6 bits, B = low 6 bits (sig 0x0e)
clawd_scene_hex() { clawd_hex 14 $(($1 >> 6)) $(($1 & 63)); }

# clawd_rand_hex <seed 0..63> <member 0..63> (sig 0x12)
clawd_rand_hex() { clawd_hex 18 "$1" "$2"; }

# clawd_hw_hex <pwr> <act> <switch> <effort>: G = pwr | act<<2 | switch<<4, B = effort (sig 0x1a)
clawd_hw_hex() { clawd_hex 26 $(($1 | $2 << 2 | $3 << 4)) "$4"; }

# clawd_effort_num <level> -> 0..5
clawd_effort_num() {
  case "${1:-}" in
    low) printf 1 ;; medium) printf 2 ;; high) printf 3 ;; xhigh) printf 4 ;; max) printf 5 ;;
    *) printf 0 ;;
  esac
}

# clawd_classify_bash <command>: looks at the first command of a | && || ; chain only,
# after dropping leading VAR=value assignments.
clawd_classify_bash() {
  local c="${1:-}" re="^[A-Za-z_][A-Za-z0-9_]*=(\"[^\"]*\"|'[^']*'|[^[:space:]]*)[[:space:]]+(.*)\$"
  c="${c%%[|;&]*}"
  c="${c#"${c%%[![:space:]]*}"}"
  while [[ $c =~ $re ]]; do c="${BASH_REMATCH[2]}"; done
  local -a w
  read -r -a w <<<"$c"
  local w0="${w[0]:-}" w1="${w[1]:-}" w2="${w[2]:-}" two="${w[0]:-} ${w[1]:-}" x
  case "$w0" in
    sudo) printf bash_sudo; return ;;
    pytest|jest|vitest) printf bash_test; return ;;
  esac
  case "$two" in
    "npm test"|"pnpm test"|"yarn test"|"cargo test"|"go test") printf bash_test; return ;;
  esac
  [[ $two == "npm run" && $w2 == test ]] && { printf bash_test; return; }
  if [[ ($w0 == python || $w0 == python3) && $w1 == -m && ($w2 == pytest || $w2 == unittest) ]]; then
    printf bash_test; return
  fi
  if [[ $two == "uv run" ]]; then
    for x in "${w[@]:2}"; do
      [[ $x == pytest || $x == unittest ]] && { printf bash_test; return; }
    done
  fi
  case "$two" in
    "git merge"|"git rebase") printf bash_merge; return ;;
    "git push"|"fly deploy"|"kubectl apply") printf bash_push; return ;;
    "git log"|"git commit"|"git show"|"git diff"|"git status") printf bash_git; return ;;
    "pip install"|"pip3 install"|"uv add"|"cargo add"|"cargo install"|"apt install"|"apt-get install")
      printf bash_install; return ;;
    "systemctl restart") printf bash_reboot; return ;;
  esac
  [[ $two == "gh pr" && $w2 == merge ]] && { printf bash_prmerge; return; }
  [[ $two == "uv pip" && $w2 == install ]] && { printf bash_install; return; }
  if [[ ($w0 == npm || $w0 == pnpm || $w0 == yarn) && ($w1 == install || $w1 == add || $w1 == i) ]]; then
    printf bash_install; return
  fi
  case "$w0" in
    deploy|vercel) printf bash_push ;;
    tar|zip|unzip|gzip|7z) printf bash_zip ;;
    ping|curl|wget) printf bash_ping ;;
    reboot|shutdown) printf bash_reboot ;;
    *) printf bash ;;
  esac
}

# clawd_season [MMDD|YYYYMMDD] -> xmas|newyear|spring|halloween|midautumn or nothing.
# Lunar seasons (spring, midautumn) need the year, so only YYYYMMDD can produce them.
# Anything that is not a valid-looking MMDD / YYYYMMDD prints nothing. No subprocesses:
# the lunar windows are literal inclusive YYYYMMDD ranges --
#   spring    = Spring Festival day -2..+7, anchors 20270206 20280126 20290213 20300203
#   midautumn = day -1..+1,                 anchors 20270915 20281003 20290922 20300912
# (the windows are listed by hand; keep them in step with the anchors).
clawd_season() {
  local d="${1:-${CLAWD_TODAY:-}}" md w
  local -a spring=(20270204-20270213 20280124-20280202 20290211-20290220 20300201-20300210)
  local -a midautumn=(20270914-20270916 20281002-20281004 20290921-20290923 20300911-20300913)
  [[ -n $d ]] || printf -v d '%(%Y%m%d)T' -1
  [[ $d =~ ^([0-9]{4})?(0[1-9]|1[0-2])(0[1-9]|[12][0-9]|3[01])$ ]] || return 0
  md="${d: -4}"
  if ((10#$md >= 1201 && 10#$md <= 1226)); then printf xmas; return; fi
  if ((10#$md >= 1230 || 10#$md <= 102)); then printf newyear; return; fi
  if ((10#$md >= 1024 && 10#$md <= 1031)); then printf halloween; return; fi
  [[ ${#d} -eq 8 ]] || return 0
  for w in "${spring[@]}"; do
    ((10#$d >= 10#${w%-*} && 10#$d <= 10#${w#*-})) && { printf spring; return; }
  done
  for w in "${midautumn[@]}"; do
    ((10#$d >= 10#${w%-*} && 10#$d <= 10#${w#*-})) && { printf midautumn; return; }
  done
  return 0
}

# clawd_seasonal <pool> <season> -> pool@season when CLAWD_POOL has it (hooks/clawd-pools.sh)
clawd_seasonal() {
  local key="${1}@${2:-}"
  # [[ -v CLAWD_POOL ]] would test key "0" of the array; declare -p tests the table itself
  if [[ -n ${2:-} ]] && declare -p CLAWD_POOL >/dev/null 2>&1 && [[ -n ${CLAWD_POOL[$key]+x} ]]; then
    printf '%s' "$key"
  else printf '%s' "$1"; fi
}

# _clawd_team <agents> -> team1|team2|team3
_clawd_team() {
  local n="${1:-0}"
  if ((n >= 3)); then printf team3; elif ((n == 2)); then printf team2; else printf team1; fi
}

# clawd_decide: env EV TOOL NTYPE SRC CMD AGENT PMODE ERR ELEVEL + state MODE AGENTS
# EFFORT_PREV PWR_PREV SW_PREV -> key=value lines (pool empty = no scene change; noop=1 =
# write nothing). Pool names are un-seasoned; the caller applies clawd_seasonal.
# fresh=1 marks a session boundary (SessionStart other than compact, SessionEnd): effort is 0
# whatever the payload says, and the caller also clears the pane's context meter.
# reroll=1 (SessionStart other than compact, the main agent's Stop): the caller rolls a new
# loop seed for the pane (ruling R21); every other event keeps the pane's seed.
clawd_decide() {
  local ev="${EV:-}" tool="${TOOL:-}" ntype="${NTYPE:-}" agents="${AGENTS:-0}"
  local held=0
  [[ ${MODE:-} == needs_you ]] && held=1
  local pool="" ny=$held pwr="${PWR_PREV:-1}" act=0 sw="${SW_PREV:-0}" reset=0
  local later_pool="" later_s="" noop=0 effort="${EFFORT_PREV:-0}" fresh=0 reroll=0
  [[ -n ${ELEVEL:-} ]] && effort=$(clawd_effort_num "$ELEVEL")
  [[ $ev == PreToolUse ]] && act=1
  [[ $agents =~ ^[0-9]+$ ]] || agents=0

  if [[ -n ${AGENT:-} || $ev == SubagentStart || $ev == SubagentStop ]]; then
    : # subagent event: no scene change, needs-you untouched; act follows the helper's tool
  else
    local think=think keep=0   # keep=1: event does not clear needs-you
    ((agents >= 1)) && think=$(_clawd_team "$agents")
    ny=0
    case "$ev" in
      SessionStart)
        sw=1
        if [[ ${SRC:-} == compact ]]; then pool=think
        else pool=start reset=1 fresh=1 reroll=1 later_pool=think later_s=3; fi ;;
      SessionEnd) pool=end sw=0 fresh=1 later_pool=day later_s=3 ;;
      UserPromptSubmit|PostToolUse|PermissionDenied) pool=$think ;;
      PreToolUse)
        case "$tool" in
          Bash) pool=$(clawd_classify_bash "${CMD:-}") ;;
          Edit|Write|MultiEdit|NotebookEdit) pool=edit ;;
          Read|NotebookRead) pool=read ;;
          Grep|Glob|LS) pool=search ;;
          WebSearch|WebFetch) pool=web ;;
          mcp__*) pool=mcp ;;
          Agent|Task) pool=$(_clawd_team "$agents") ;;
          AskUserQuestion|ExitPlanMode) pool=wait ny=1 ;;
          *) pool=think ;;
        esac ;;
      PermissionRequest) pool=wait ny=1 keep=1 ;;
      Notification)
        keep=1
        case "$ntype" in
          permission_prompt|elicitation_dialog) pool=wait ny=1 ;;
          idle_prompt) pool=sleepy ;;
          *) noop=1 ;;
        esac ;;
      PostToolUseFailure)
        local e="${ERR:-}"
        if [[ ${e,,} =~ no\ such\ file|not\ found|404 ]]; then pool=error_404; else pool=error; fi
        later_pool=think later_s=4 ;;
      PreCompact) pool=compact later_pool=tidy later_s=3 ;;
      PostCompact) pool=tidy ;;
      Stop) pool=done reroll=1 later_pool=after later_s=8 ;;
      StopFailure)
        local t="${ERR:-} ${ntype}"
        if [[ ${t,,} =~ rate|limit|quota|usage ]]; then pool=limit; else pool=server; fi ;;
      PreModelSwitch) pool=model later_pool=think later_s=3 ;;
      *) noop=1 ;;   # PostModelSwitch and anything unknown
    esac
    if [[ ${PMODE:-} == plan ]]; then   # plan mode: every think scene, now or later, is plan
      [[ $pool == think ]] && pool=plan
      [[ $later_pool == think ]] && later_pool=plan
    fi
    if ((noop)); then
      ny=$held     # writing nothing leaves needs-you as it was
    elif ((held && keep)); then
      ny=1 pool=wait later_pool="" later_s=""
    fi
    if ((!noop)); then
      if [[ $ev == SessionEnd ]]; then pwr=0; else pwr=1; fi
    fi
  fi
  ((ny)) && pwr=2
  ((fresh)) && effort=0
  printf 'pool=%s\nneeds_you=%s\npwr=%s\nact=%s\nsw=%s\neffort=%s\nreset=%s\nlater_pool=%s\nlater_s=%s\nnoop=%s\nfresh=%s\nreroll=%s\n' \
    "$pool" "$ny" "$pwr" "$act" "$sw" "$effort" "$reset" "$later_pool" "$later_s" "$noop" "$fresh" "$reroll"
}
