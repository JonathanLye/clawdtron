#!/usr/bin/env bash
# clawd-meter.sh <percent> - context use for the clawdtron shader (meter group, build/protocol.py).
#
# The Claude Code statusline calls this with context_window.used_percentage (0..100, integer
# or decimal like 42.7). It sets the pane option @clawd_meter to the colour
#   #22 GG 02   GG = 4 * v + 2,  v = round(percent * 63 / 100), halves rounded up
# (the percent is clamped to 0..100 and read to 3 decimals) and refreshes the status line of
# the session's clients. One tmux call reads the current value and the clients; a second call
# writes, and only when the value changed.
#
# Never blocks and never fails: outside tmux, on bad input (anything but [-]digits[.digits]),
# without tmux or when tmux fails it does nothing, prints nothing and exits 0. Each tmux call
# runs under timeout 2 when timeout(1) exists.
exec 2>/dev/null
[[ -n ${TMUX:-} && ${TMUX_PANE:-} =~ ^%[0-9]+$ ]] || exit 0
[[ ${1:-} =~ ^(-?)([0-9]+)([.]([0-9]+))?$ ]] || exit 0
neg="${BASH_REMATCH[1]}" int="${BASH_REMATCH[2]}" frac="${BASH_REMATCH[4]}000"
int="${int#"${int%%[!0]*}"}"   # drop leading zeros (no octal, and the length check below holds)
if [[ -n $neg ]]; then
  v=0
elif ((${#int} > 3)); then
  v=63
else
  milli=$((10#${int:-0} * 1000 + 10#${frac:0:3}))   # thousandths of a percent
  ((milli > 100000)) && milli=100000
  v=$(((milli * 63 + 50000) / 100000))
fi
printf -v want '#%02x%02x%02x' 34 $((4 * v + 2)) 2

command -v tmux >/dev/null || exit 0
# both tmux calls under timeout 2 when there is one: a hung server cannot hold the statusline
if command -v timeout >/dev/null; then tm() { timeout 2 tmux "$@"; }; else tm() { tmux "$@"; }; fi
state=$(tm display -p -t "$TMUX_PANE" '#{@clawd_meter}' \; \
  list-clients -t "$TMUX_PANE" -F '#{client_name}') || exit 0
refresh=() first=1
while IFS= read -r line; do
  if ((first)); then
    first=0
    [[ $line == "$want" ]] && exit 0
  elif [[ -n $line ]]; then
    refresh+=(\; refresh-client -S -t "$line")
  fi
done <<<"$state"
tm set -p -t "$TMUX_PANE" @clawd_meter "$want" "${refresh[@]}"
exit 0
