#!/usr/bin/env bash
# Installs one fixed release of Danbyte on a new Azure VM. azuredeploy.json
# carries this file; cloud-init puts it on the VM and starts it as
# danbyte-first-boot.service, which also starts it again after a restart.
#
#   danbyte-first-boot status            how far it is
#   sudo danbyte-first-boot password     the first password of the user admin
#   sudo danbyte-first-boot retry        try again after it failed
#
# The installer prints the first admin password. So all output goes to a log
# that only root can open, never to the journal, the console or cloud-init.
# Why it works this way: docs/architecture/server.md, "The Azure template".
set -euo pipefail
umask 077

# Tests put the server's files under a scratch root; empty on a real server.
R="${DANBYTE_HOST_ROOT:-}"
CONF="$R/etc/danbyte-first-boot.conf"
BASE="$R/var/lib/danbyte-first-boot"
PRIVATE="$BASE/private"
STATE="$BASE/state"
LOG="$PRIVATE/install.log"
SECRET="$PRIVATE/first-password"
APP="$R/opt/danbyte/danbyte"
HARDEN="$R/usr/local/libexec/danbyte/danbyte-harden"
UNIT=danbyte-first-boot.service
DOWNLOADS=6
INSTALLS=4
SHOWN_FOR=3600

conf() { sed -n "s/^$1=//p" "$CONF" | head -n 1; }

say() { printf '%s %s\n' "$(date -u +%FT%TZ)" "$*"; }

# One line that everybody may read: running, done or failed, and why.
state() {
  printf '%s\n' "$*" >"$STATE.tmp"
  chmod 644 "$STATE.tmp"
  mv -f "$STATE.tmp" "$STATE"
  say "== $*"
}

fail() {
  state "failed: $* The log is $LOG. Try again with: sudo danbyte-first-boot retry"
  systemctl disable "$UNIT" || true
  exit 1
}

left() {
  if [ "$1" -ne 0 ] && grep -qs '^running' "$STATE"; then
    fail "It stopped at an unexpected point."
  fi
}

as_danbyte() { runuser -u danbyte -- "$@"; }

# host-sync.json is the last thing the installer writes.
installed() { [ -f "$R/etc/danbyte/host-sync.json" ] && [ -f "$APP/.env" ]; }

check_vm() {
  printf '%s' "$HOST" | grep -Eq '^([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z][a-z0-9-]*[a-z0-9]$' \
    || fail "\"$HOST\" is not a name this site can have."
  printf '%s' "$VERSION" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+(-[a-z0-9]+)?$' \
    || fail "\"$VERSION\" is not a release."
  local kb
  kb="$(sed -n 's/^MemTotal: *\([0-9]*\) kB$/\1/p' "$R/proc/meminfo")"
  # A 4 GB size shows a bit less than 4 GB.
  [ "${kb:-0}" -ge 3300000 ] || fail "This VM has less than 4 GB of memory. Choose a larger size."
  # Danbyte makes this account itself. As the name of the person who signs in
  # it would run the services with that person's rights.
  if [ ! -e "$PRIVATE/attempts" ] && id -u danbyte; then
    fail "The user name danbyte is taken by Danbyte itself. Choose another one."
  fi
}

download() {
  local try=1 wait=15 url
  url="https://github.com/danbyte-net/danbyte/releases/download/v$VERSION/$NAME.tar.gz"
  while :; do
    if [ -f "$BUNDLE" ] && printf '%s  %s\n' "$SHA256" "$BUNDLE" | sha256sum -c --status; then
      return 0
    fi
    [ "$try" -le "$DOWNLOADS" ] || return 1
    state "running: downloading Danbyte $VERSION"
    rm -f "$BUNDLE"
    curl -fsSL --proto '=https' --proto-redir '=https' --tlsv1.2 --connect-timeout 20 \
      --speed-limit 10000 --speed-time 60 -o "$BUNDLE" "$url" \
      && printf '%s  %s\n' "$SHA256" "$BUNDLE" | sha256sum -c && continue
    say "download $try of $DOWNLOADS failed"
    try=$((try + 1))
    [ "$try" -le "$DOWNLOADS" ] || return 1
    sleep "$wait"
    wait=$((wait * 2))
  done
}

# Taken away before another try: with the files of a half installation there,
# the installer would upgrade it. .env stays when it is complete, because the
# database may have its password already; the installer then keeps it.
clean_half() {
  say "clearing a half installation"
  DEBIAN_FRONTEND=noninteractive dpkg --configure -a || true
  id -u danbyte || return 0
  as_danbyte env XDG_RUNTIME_DIR="/run/user/$(id -u danbyte)" \
    systemctl --user stop 'danbyte-*' || true
  [ -d "$APP" ] || return 0
  if ! as_danbyte grep -Eq '^DJANGO_SUPERUSER_PASSWORD=.+' "$APP/.env"; then
    as_danbyte rm -f "$APP/.env"
  fi
  as_danbyte find "$APP" -mindepth 1 -maxdepth 1 ! -name .env -exec rm -rf {} +
}

install_danbyte() {
  local n dir="$PRIVATE/$NAME"
  while ! installed; do
    n=$(($(cat "$PRIVATE/attempts" 2>/dev/null || echo 0) + 1))
    [ "$n" -le "$INSTALLS" ] || return 1
    # Written before the try, so a restart in the middle counts too.
    echo "$n" >"$PRIVATE/attempts"
    sync
    [ "$n" -eq 1 ] || clean_half
    state "running: installing Danbyte $VERSION, try $n of $INSTALLS"
    rm -rf "$dir"
    tar -C "$PRIVATE" --no-same-owner -xzf "$BUNDLE"
    # Its own umask: what it writes under /etc is for others to read. Redis
    # gets its password by name: after a stopped try the installer finds a
    # Redis there, takes it for somebody else's and leaves it without one.
    if (umask 022 && cd / && exec bash "$dir/install.sh" --unattended --host "$HOST" \
        --redis-password) </dev/null 9>&- \
        && installed; then
      return 0
    fi
    say "try $n of $INSTALLS failed"
    [ "$n" -lt "$INSTALLS" ] || return 1
    sleep 60
  done
}

# Out of .env and the log, into one file. Each step can be done twice.
keep_password() {
  local pw
  pw="$(as_danbyte sed -n 's/^DJANGO_SUPERUSER_PASSWORD=//p' "$APP/.env")"
  if [ -n "$pw" ]; then
    printf '%s\n' "$pw" >"$SECRET.tmp"
    mv -f "$SECRET.tmp" "$SECRET"
    sync
    as_danbyte sed -i '/^DJANGO_SUPERUSER_PASSWORD=/d' "$APP/.env"
  fi
  if [ -s "$SECRET" ]; then
    # What is written after this goes to the new file.
    grep -vF -f "$SECRET" "$LOG" >"$LOG.tmp" || true
    mv -f "$LOG.tmp" "$LOG"
    exec >>"$LOG" 2>&1
  fi
}

answers() {
  local _
  for _ in $(seq 1 60); do
    curl -fsSk --max-time 10 --resolve "$HOST:443:127.0.0.1" -o /dev/null \
      "https://$HOST/api/health/" && return 0
    sleep 5
  done
  return 1
}

# Azure's own firewall decides who reaches port 22. The one on the server
# lets SSH through, so a new address is allowed in one place, not two. With
# -y nobody has to confirm; a restart half way is put back here first.
harden() {
  local n
  for n in 1 2 3; do
    [ ! -e "$R/var/lib/danbyte-harden/before/manifest.json" ] || "$HARDEN" revert || true
    (umask 022 && "$HARDEN" --allow any --allow-ssh any --proxy no --keep-open none -y) \
      </dev/null && return 0
    say "firewall: try $n of 3 failed"
    [ "$n" -eq 3 ] || sleep 30
  done
  return 1
}

run() {
  install -d -m 755 "$BASE"
  install -d -m 700 "$PRIVATE"
  exec 9>"$PRIVATE/lock"
  flock -n 9 || { echo "It is running already." >&2; exit 1; }
  touch "$LOG"
  chmod 600 "$LOG"
  exec >>"$LOG" 2>&1
  if grep -qs '^done' "$STATE"; then exit 0; fi
  # Something the lines below don't expect still ends in a state. A server
  # that shuts down is no failure: the next start goes on.
  trap 'trap - EXIT; exit 143' TERM INT HUP
  trap 'left $?' EXIT
  # The restart of services after apt must not take this one.
  export HOME=/root LC_ALL=C.UTF-8 NEEDRESTART_SUSPEND=1
  HOST="$(conf HOST | tr '[:upper:]' '[:lower:]')"
  VERSION="$(conf VERSION)"
  SHA256="$(conf SHA256)"
  NAME="danbyte-$VERSION-linux-x86_64"
  BUNDLE="$PRIVATE/$NAME.tar.gz"
  if ! installed; then
    state "running: starting"
    check_vm
    download || fail "Danbyte $VERSION could not be downloaded, or it was not the right file."
    install_danbyte || fail "The installer did not finish."
  fi
  keep_password
  state "running: checking that the site answers"
  answers || fail "Danbyte is installed, but the site does not answer."
  state "running: setting up the firewall"
  harden || fail "Danbyte is installed and runs, but the firewall on the server is not set up."
  rm -rf "$BUNDLE" "${PRIVATE:?}/$NAME"
  state "done: Danbyte $VERSION is installed. Open https://$HOST/"
  systemctl disable "$UNIT" || true
}

status() {
  if [ -r "$STATE" ]; then cat "$STATE"; else echo "running: not started yet"; fi
}

password() {
  local shown="$PRIVATE/password-shown"
  if ! grep -qs '^done' "$STATE" && [ ! -s "$SECRET" ]; then
    status
    echo "There is no password yet."
    return 1
  fi
  if [ -e "$shown" ] && [ $(($(date +%s) - $(stat -c %Y "$shown"))) -ge "$SHOWN_FOR" ]; then
    rm -f "$SECRET"
  fi
  if [ ! -s "$SECRET" ]; then
    echo "The first password was shown before and is gone from the server."
    echo "Set a new one over SSH: sudo -iu danbyte danbyte users passwd admin"
    return 1
  fi
  echo "Address:  https://$(conf HOST)/"
  echo "User:     admin"
  echo "Password: $(cat "$SECRET")"
  echo
  echo "Sign in and change it now. It is deleted from the server in an hour."
  [ -e "$shown" ] || touch "$shown"
  # The timer below is gone after a restart; then the start itself deletes it.
  install -d -m 755 "$R/etc/tmpfiles.d"
  printf 'r! %s\n' "$SECRET" >"$R/etc/tmpfiles.d/danbyte-first-password.conf"
  chmod 644 "$R/etc/tmpfiles.d/danbyte-first-password.conf"
  systemd-run --quiet --collect --on-active="$SHOWN_FOR" rm -f "$SECRET" || true
}

need_root() { [ "$(id -u)" -eq 0 ] || { echo "Run it with sudo." >&2; exit 1; }; }

case "${1:-status}" in
  run) need_root; run ;;
  status) status ;;
  password) need_root; password ;;
  retry)
    need_root
    if grep -qs '^done' "$STATE"; then status; exit 0; fi
    if systemctl is-active --quiet "$UNIT"; then status; exit 0; fi
    # Zero and not gone: the account danbyte may be there from an earlier try.
    [ ! -e "$PRIVATE/attempts" ] || echo 0 >"$PRIVATE/attempts"
    systemctl enable --quiet "$UNIT"
    systemctl start --no-block "$UNIT"
    echo "Started. See how far it is with: danbyte-first-boot status"
    ;;
  motd)
    if [ -s "$SECRET" ] && [ ! -e "$PRIVATE/password-shown" ]; then
      echo "Danbyte: first password with: sudo danbyte-first-boot password"
    elif ! grep -qs '^done' "$STATE"; then
      echo "Danbyte: $(status)"
    fi
    ;;
  *) echo "use: danbyte-first-boot status|password|retry" >&2; exit 2 ;;
esac
