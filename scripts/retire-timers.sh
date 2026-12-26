#!/bin/sh
# Take away the systemd timers an older release installed for the jobs that
# danbyte-scheduler.service runs now (RETIRED_TIMERS in the Makefile), so no
# job ever runs from both.
#
#   retire-timers.sh            stop and disable each, remove its links and
#                               sandboxing drop-ins; one an admin had switched
#                               off is added to DANBYTE_SCHEDULER_OFF in .env
#   retire-timers.sh links      remove only the unit-file links (the upgrade's
#                               link-units: a rollback links them again, and
#                               their enablement is still there to find)
#   retire-timers.sh off NAME…  add jobs to DANBYTE_SCHEDULER_OFF in .env
#
# Run as the service user, from the app tree. Idempotent: on an install that
# never had the timers it does nothing.
set -u

APP="$(cd "$(dirname "$0")/.." && pwd)"
SYSTEMD_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"

retired() { sed -n 's/^RETIRED_TIMERS[[:space:]]*:=[[:space:]]*//p' "$APP/Makefile" | head -n 1; }

sc() { timeout 90 systemctl --user "$@"; }

# off <name...>: each job's short name joins DANBYTE_SCHEDULER_OFF in .env,
# comma-separated.
off() {
  [ $# -gt 0 ] || return 0
  _env="$APP/.env"
  _cur=$(sed -n 's/^[[:space:]]*DANBYTE_SCHEDULER_OFF[[:space:]]*=[[:space:]]*//p' "$_env" 2>/dev/null \
    | tail -n 1 | tr -d "\"'" | tr ',' ' ')
  _new=$(printf '%s\n' $_cur "$@" | sed 's/^danbyte-//; s/\.timer$//; s/\.service$//' \
    | awk 'NF && !seen[$0]++' | tr '\n' ',' | sed 's/,$//')
  # Commas, not spaces: .env is also read by shells, and an unquoted space
  # there would run the rest of the line as a command.
  [ "$_new" != "$(printf '%s\n' $_cur | awk 'NF' | tr '\n' ',' | sed 's/,$//')" ] || return 0
  if [ -f "$_env" ] && grep -q '^[[:space:]]*DANBYTE_SCHEDULER_OFF[[:space:]]*=' "$_env"; then
    _tmp="$_env.retire.$$"
    awk -v v="$_new" '/^[[:space:]]*DANBYTE_SCHEDULER_OFF[[:space:]]*=/ { print "DANBYTE_SCHEDULER_OFF=" v; next } { print }' \
      "$_env" >"$_tmp" && cat "$_tmp" >"$_env"
    rm -f "$_tmp"
  else
    printf '\n# Jobs switched off as timers before the scheduler ran them.\nDANBYTE_SCHEDULER_OFF=%s\n' "$_new" >>"$_env"
  fi
  echo "scheduler: switched off as before: $*"
}

links() {
  _n=0
  for _t in $(retired); do
    for _f in "$SYSTEMD_DIR/$_t.timer" "$SYSTEMD_DIR/$_t.service"; do
      if [ -L "$_f" ] || [ -e "$_f" ]; then rm -f "$_f" && _n=$((_n + 1)); fi
    done
  done
  [ "$_n" = 0 ] || sc daemon-reload >/dev/null 2>&1 || :
}

retire() {
  _gone="" _off=""
  for _t in $(retired); do
    _have=0
    for _f in "$SYSTEMD_DIR/$_t.timer" "$SYSTEMD_DIR/$_t.service" "$SYSTEMD_DIR"/*.wants/"$_t".timer; do
      if [ -L "$_f" ] || [ -e "$_f" ]; then _have=1; fi
    done
    # Danbyte's own drop-ins only: one of the admin's stays, and is no reason
    # to come back on every run.
    for _f in "$SYSTEMD_DIR/$_t.service.d/10-hardening.conf" "$SYSTEMD_DIR/$_t.service.d/20-hardening-paths.conf"; do
      if [ -L "$_f" ] || [ -e "$_f" ]; then _have=1; fi
    done
    [ "$_have" = 1 ] || continue
    # An enable link in a .wants directory means on, even when the file it
    # names is gone (a git pull deletes the old tree's .timer before this
    # runs, and is-enabled then fails); only without one ask systemd.
    _wanted=0
    for _f in "$SYSTEMD_DIR"/*.wants/"$_t".timer; do
      if [ -L "$_f" ] || [ -e "$_f" ]; then _wanted=1; fi
    done
    if [ "$_wanted" = 0 ] && { [ -L "$SYSTEMD_DIR/$_t.timer" ] || [ -e "$SYSTEMD_DIR/$_t.timer" ]; }; then
      _en=$(sc is-enabled "$_t.timer" 2>/dev/null | head -n 1)
      _ac=$(sc is-active "$_t.timer" 2>/dev/null | head -n 1)
      case "$_en" in enabled|enabled-runtime) ;; *)
        [ "$_ac" = active ] || _off="$_off $_t" ;;
      esac
    fi
    # Stopped while their unit files are still there, then disabled: a timer
    # whose file goes first is left "failed" in the manager.
    sc stop "$_t.timer" "$_t.service" >/dev/null 2>&1 || :
    sc disable "$_t.timer" >/dev/null 2>&1 || :
    rm -f "$SYSTEMD_DIR/$_t.timer" "$SYSTEMD_DIR/$_t.service" "$SYSTEMD_DIR"/*.wants/"$_t".timer
    _gone="$_gone $_t"
  done
  [ -n "$_gone" ] || return 0
  # shellcheck disable=SC2086
  off $_off
  # shellcheck disable=SC2086
  /bin/sh "$APP/scripts/unit-hardening.sh" forget $_gone
  sc daemon-reload >/dev/null 2>&1 || :
  for _t in $_gone; do
    sc reset-failed "$_t.timer" >/dev/null 2>&1 || :
    sc reset-failed "$_t.service" >/dev/null 2>&1 || :
  done
  echo "retired timers (danbyte-scheduler runs their jobs):$_gone"
}

case "${1:-retire}" in
  retire) retire ;;
  links) links ;;
  off) shift; off "$@" ;;
  *) echo "usage: $0 [retire|links|off NAME...]" >&2; exit 2 ;;
esac
