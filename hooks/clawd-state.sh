#!/usr/bin/env bash
# Tell the clawdtron shader's Clawd what Claude Code is doing in this tab.
#
# Claude Code runs this on its hook events with the event JSON on stdin. The event
# is mapped to a state number and written to the tmux session option @clawd_color;
# tmux paints that colour into its last status row (tmux/clawdtron.tmux.conf) and the
# shader reads it back from the picture. The numbers match STATES in build/build_atlas.py.
#
#   0 idle   1 think   2 run   3 edit   4 read   5 web
#   6 wait (needs you)   7 done   8 error   9 team (subagents)   10 tidy (compacting)
#
# Never blocks and never fails: outside tmux, or on any error, it does nothing.
exec 2>/dev/null
[ -n "${TMUX:-}" ] && [ -n "${TMUX_PANE:-}" ] || exit 0
command -v tmux >/dev/null || exit 0

set_state() {   # set_state <number> <token>
  local hex
  hex=$(printf '#0b06%02x' $(( 4 * $1 + 2 )))
  tmux set -t "$TMUX_PANE" @clawd_color "$hex" \; set -t "$TMUX_PANE" @clawd_tok "$2"
  local c
  for c in $(tmux list-clients -t "$TMUX_PANE" -F '#{client_name}'); do
    tmux refresh-client -S -t "$c"
  done
}

# Timed fall-back, started detached by this script: after <seconds> switch to
# <state>, unless a newer event has replaced the token in the meantime.
if [ "${1:-}" = "--later" ]; then   # --later <token> <state> <seconds>
  sleep "$4"
  [ "$(tmux show -t "$TMUX_PANE" -v @clawd_tok)" = "$2" ] && set_state "$3" "$2"
  exit 0
fi

command -v jq >/dev/null || exit 0
IFS='|' read -r ev tool ntype src < <(
  jq -r '[.hook_event_name // "", .tool_name // "", .notification_type // "", .source // ""] | join("|")')

later_state="" later_s=""
case "$ev" in
  SessionStart)       [ "$src" = "compact" ] && state=1 || state=0 ;;
  SessionEnd)         state=0 ;;
  UserPromptSubmit)   state=1 ;;
  PostToolUse)        state=1 ;;
  PreCompact)         state=10 ;;
  PermissionRequest)  state=6 ;;
  Notification)
    case "$ntype" in
      permission_prompt|elicitation_dialog) state=6 ;;
      *) exit 0 ;;
    esac ;;
  PreToolUse)
    case "$tool" in
      Edit|Write|MultiEdit|NotebookEdit)  state=3 ;;
      Read|Grep|Glob|LS|ToolSearch)       state=4 ;;
      WebSearch|WebFetch|mcp__*)          state=5 ;;
      Agent|Task|Workflow)                state=9 ;;
      AskUserQuestion|ExitPlanMode)       state=6 ;;
      *)                                  state=2 ;;
    esac ;;
  PostToolUseFailure) state=8; later_state=1; later_s=4 ;;
  Stop)               state=7; later_state=0; later_s=8 ;;
  *) exit 0 ;;
esac

tok="$$.$RANDOM"
set_state "$state" "$tok"
if [ -n "$later_state" ]; then
  setsid -f "$0" --later "$tok" "$later_state" "$later_s" </dev/null >/dev/null 2>&1
fi
exit 0
