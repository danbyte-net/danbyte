#!/usr/bin/env bash
# Danbyte one-shot installer - turns a fully-offline release bundle into a
# running production install. Run as root from inside the unpacked bundle:
#
#   sudo tar xzf danbyte-<version>-linux-x86_64.tar.gz
#   cd danbyte-<version>-linux-x86_64
#   sudo ./install.sh --host danbyte.example.com
#
# It: installs OS services (postgres/redis/nginx), creates the dedicated
# `danbyte` user under /opt, deploys the app to /opt/danbyte/danbyte, builds the
# venv from the bundled wheelhouse + CPython, generates secrets, creates the DB,
# migrates + bootstraps an admin, installs the systemd units, writes logs to
# /var/log/danbyte, and puts nginx/TLS in front.
#
# Offline scope: no PyPI/npm/python.org access needed (all bundled). OS packages
# (postgresql, redis-server, nginx) still come from your distro - on an airgapped
# box, point apt at your local mirror first, or pre-install them.
#
# Re-run on a box that already runs Danbyte, it UPGRADES: the root steps as
# above, then the bundle's own upgrade stage (scripts/upgrade/stage.sh) as the
# service user's transient unit danbyte-upgrade.service - the same stage the
# in-app upgrade runs: services stopped first, a snapshot, one-transaction
# migrations, a verify before anything serves, and everything put back if a
# step fails. Once it is done, the root unit danbyte-install-host.service
# (scripts/install-host.sh) applies nginx, logrotate and the certificate unit
# from a root-only copy of this bundle's files (scripts/host-sync.sh). A
# dropped SSH session stops neither; this script only follows them.
# --host-only does those root steps alone, for the release that runs - on a
# git checkout too, since it changes no code. Root only ever runs files from
# this bundle, never from the app directory, and writes into that directory
# only as the service user: the account owns it, and a link it put there
# would take root's write somewhere else (#287).
# bubblewrap is installed by default: the DWG converter runs only inside it
# (#424), and sandboxed scripts get their own namespaces from it
# (docs/features/scripts.md). --without-bubblewrap skips it: DWG drawings are
# then refused and scripts run under Landlock alone. An existing install that
# gains bubblewrap here keeps its scripts on Landlock unless .env already
# chose a script sandbox. --with-script-sandbox is still accepted.
# A fresh install that puts Redis on the server gives it a random password
# and writes it to .env. A Redis that was there before may have other users:
# it is left as it is unless --redis-password (fresh installs only) says so.
# An upgrade never changes it (docs: Hardening).
# --harden also locks down the server (scripts/danbyte-harden): it asks its
# questions before anything is installed and does the work at the end.
set -euo pipefail

# ── Config (env or flags) ────────────────────────────────────────────────────
SERVICE_USER="${SERVICE_USER:-danbyte}"
# Empty = auto-detect below. /opt/danbyte is only the default for a NEW install;
# an existing install must keep living wherever it already is.
SERVICE_HOME="${SERVICE_HOME:-}"
SERVICE_HOME_DEFAULT="/opt/danbyte"
LOG_DIR="${DANBYTE_LOG_DIR:-/var/log/danbyte}"
HOST="${DANBYTE_HOST:-}"
UNATTENDED=0
DO_NGINX=1
FORCE=0
SKIP_BACKUP=0
HOST_ONLY=0
ADOPT=0
SCRIPT_SANDBOX=1
REDIS_AUTH=0
REDIS_CONF="${REDIS_CONF:-/etc/redis/redis.conf}"
HARDEN=0
HARDEN_ARGS=()
# Root-only: the copy of this bundle's files the root steps of an upgrade
# run from, and their summaries.
HS_BASE=/var/lib/danbyte/installer
while [ $# -gt 0 ]; do
  case "$1" in
    --host) HOST="$2"; shift 2 ;;
    --host=*) HOST="${1#*=}"; shift ;;
    --service-home) SERVICE_HOME="$2"; shift 2 ;;
    --no-nginx) DO_NGINX=0; shift ;;
    --unattended|-y) UNATTENDED=1; shift ;;
    --force) FORCE=1; shift ;;
    --skip-backup) SKIP_BACKUP=1; shift ;;
    --host-only) HOST_ONLY=1; shift ;;
    --adopt) ADOPT=1; shift ;;
    --with-script-sandbox) SCRIPT_SANDBOX=1; shift ;;
    --without-bubblewrap) SCRIPT_SANDBOX=0; shift ;;
    --redis-password) REDIS_AUTH=1; shift ;;
    --harden) HARDEN=1; shift ;;
    --allow|--allow-ssh|--proxy|--keep-open)
      [ $# -ge 2 ] || { echo "$1 needs a value" >&2; exit 2; }
      HARDEN_ARGS+=("$1" "$2"); shift 2 ;;
    --allow=*|--allow-ssh=*|--proxy=*|--keep-open=*|--allow-acme|--no-allow-acme|--ssh-keys-only|--dry-run)
      HARDEN_ARGS+=("$1"); shift ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done
if [ "$HARDEN" -eq 0 ] && [ "${#HARDEN_ARGS[@]}" -gt 0 ]; then
  echo "${HARDEN_ARGS[0]} only works together with --harden" >&2; exit 2
fi

# App-level transport hardening (Secure cookies / HSTS / http→https) belongs ON
# only when there's TLS in front. With --no-nginx there's no terminator, so
# forcing it True would make the browser drop the session cookie → login loop.
if [ "$DO_NGINX" -eq 1 ]; then HTTPS_VAL=True; else HTTPS_VAL=False; fi

# Resolve where this install lives. Re-running the installer to upgrade must
# find the EXISTING install, not assume the current default: older installs live
# under /srv/danbyte (or a custom --service-home), and the service user already
# carries that path as its home. Hard-coding /opt here made the upgrade abort on
# `chmod 755 /opt/danbyte: No such file or directory` for every such box.
# Priority: explicit flag/env > existing service user's home > /opt default.
if [ -z "$SERVICE_HOME" ]; then
  if id -u "$SERVICE_USER" >/dev/null 2>&1; then
    SERVICE_HOME="$(getent passwd "$SERVICE_USER" | cut -d: -f6)"
  fi
  SERVICE_HOME="${SERVICE_HOME:-$SERVICE_HOME_DEFAULT}"
fi
APP="$SERVICE_HOME/danbyte"
BUNDLE="$(cd "$(dirname "$0")" && pwd)"

step() { printf '\n\033[1;36m▶ %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m! %s\033[0m\n' "$*" >&2; }
die()  { printf '\033[1;31m✗ %s\033[0m\n' "$*" >&2; exit 1; }
# working <text> <command...> - runs a command that prints nothing for a while.
# On a terminal a line with a turning sign and the time shows that it runs.
working() {
  local text="$1" pid="" rc=0
  shift
  if [ -t 1 ]; then
    (
      s=0
      while kill -0 "$$" 2>/dev/null; do
        for c in '|' '/' '-' '\'; do
          printf '\r  %s %s … %d:%02d ' "$c" "$text" $((s / 60)) $((s % 60))
          sleep 0.25
        done
        s=$((s + 1))
      done
    ) &
    pid=$!
  else
    echo "  $text …"
  fi
  "$@" || rc=$?
  if [ -n "$pid" ]; then
    kill "$pid" 2>/dev/null || true
    wait "$pid" 2>/dev/null || true
    printf '\r\033[K'
  fi
  return "$rc"
}
tree_version() { sed -n 's/^__version__ *= *"\([^"]*\)".*/\1/p' "$1/danbyte/__init__.py" 2>/dev/null; }
# Where the upgrade stage keeps its journal and recovery marker.
upgrade_root() {
  if [ "$(stat -c %d "$(dirname "$APP")")" = "$(stat -c %d "$APP")" ]; then
    echo "$(dirname "$APP")/.danbyte-upgrade"
  else
    echo "$APP/.danbyte-upgrade"
  fi
}

[ "$(id -u)" -eq 0 ] || die "run as root (sudo ./install.sh)"
[ -d "$BUNDLE/vendor/wheels" ] && [ -x "$BUNDLE/vendor/python/bin/python3" ] \
  || die "this doesn't look like an offline bundle (missing vendor/)."
[ "$(stat -c %u "$BUNDLE/install.sh")" -eq 0 ] \
  || warn "the bundle's files are not owned by root; whoever owns them could change what root runs next - extract it with sudo tar xzf, or sudo chown -R root: it"
EXISTING=0
if [ -f "$APP/manage.py" ] && [ -f "$APP/.env" ]; then
  EXISTING=1
  # --host-only changes no code, so a git checkout takes it as well.
  [ ! -d "$APP/.git" ] || [ "$FORCE" -eq 1 ] || [ "$HOST_ONLY" -eq 1 ] \
    || die "$APP is a git checkout - upgrade it from Settings -> Updates or with danbyte-admin upgrade, not with a bundle (--force to overlay it anyway)."
  if [ -z "$HOST" ] && [ -f /etc/nginx/sites-available/danbyte.conf ]; then
    # Keep the name the site already answers to.
    HOST="$(sed -n 's/^[[:space:]]*server_name[[:space:]]\+\([^;]*\);.*/\1/p' /etc/nginx/sites-available/danbyte.conf | head -n 1)"
  fi
fi
[ -n "$HOST" ] || HOST="$(hostname -I 2>/dev/null | awk '{print $1}')"
[ -n "$HOST" ] || die "could not determine a host; pass --host <name-or-ip>"
# An install's Redis password is never changed for it: that would cut off
# the running workers and the jobs they hold (docs: Hardening).
[ "$REDIS_AUTH" -eq 0 ] || [ "$EXISTING" -eq 0 ] \
  || die "--redis-password is for a fresh install; this host already runs Danbyte, whose Redis is left as it is - see the Hardening page, Redis authentication, for turning a password on"
ADMIN_LOGIN="$(logname 2>/dev/null || echo "${SUDO_USER:-}")"

# ── --harden: the questions now, the work once Danbyte runs ─────────────────
# From the bundle, as everything root runs here, with the server's own Python
# or, when it has none yet, the bundle's.
HARDEN_PY=/usr/bin/python3
[ -x "$HARDEN_PY" ] || HARDEN_PY="$BUNDLE/vendor/python/bin/python3"
[ "$UNATTENDED" -eq 0 ] || HARDEN_ARGS+=(-y)
if [ "$HARDEN" -eq 1 ]; then
  HARDEN_ANSWERS="$(mktemp)"
  trap 'rm -f "$HARDEN_ANSWERS"' EXIT
  "$HARDEN_PY" -I "$BUNDLE/scripts/danbyte-harden" --app "$APP" --save "$HARDEN_ANSWERS" \
    "${HARDEN_ARGS[@]}" || exit $?
  [ -s "$HARDEN_ANSWERS" ] || exit 0  # --dry-run
fi
harden_now() {
  [ "$HARDEN" -eq 1 ] || return 0
  step "Hardening this server"
  set -- --answers "$HARDEN_ANSWERS"
  [ "$UNATTENDED" -eq 0 ] || set -- "$@" -y
  "$HARDEN_PY" -I "$BUNDLE/scripts/danbyte-harden" "$@" && return 0
  warn "Danbyte is installed, but the server is not hardened. Try again: sudo danbyte-harden"
  return 1
}

# ── --host-only: the root steps alone, for the release that runs ────────────
# What an upgrade ends with - logrotate, the certificate unit, the nginx site -
# without a second upgrade stage, e.g. when they failed or were skipped.
if [ "$HOST_ONLY" -eq 1 ]; then
  [ "$EXISTING" -eq 1 ] || die "--host-only needs an install to apply them to, and $APP has none"
  ver="$(tree_version "$BUNDLE")"
  from="$(tree_version "$APP")"
  /bin/sh -c '. "$1" && [ "$(ver_cmp "$2" "$3")" = 0 ]' _ "$BUNDLE/scripts/upgrade/lib.sh" "$ver" "$from" \
    || die "--host-only takes the bundle of the release that runs: $APP runs $from, this bundle is $ver"
  [ ! -f "$(upgrade_root)/active" ] || die "an earlier upgrade is unfinished - run: danbyte-admin upgrade recover"
  if [ -e "$APP/.upgrade.lock" ] \
      && [ "$(sed -n 's/.*"state": *"\([a-z]*\)".*/\1/p' "$APP/.upgrade-status.json" 2>/dev/null)" = running ]; then
    die "an upgrade is running - wait for it"
  fi
  set -- --app "$APP" --user "$SERVICE_USER" --host "$HOST" --log-dir "$LOG_DIR" --version "$ver"
  [ "$DO_NGINX" -eq 1 ] || set -- "$@" --no-nginx
  [ "$ADOPT" -eq 0 ] || set -- "$@" --adopt
  /bin/sh "$BUNDLE/scripts/install-host.sh" "$@" || exit $?
  harden_now || exit 1
  exit 0
fi

# ── 1. OS services ───────────────────────────────────────────────────────────
# nginx is only needed when this installer manages the TLS front end; --no-nginx
# means you terminate TLS elsewhere (or run direct), so don't require it.
# `make` drives the service/proxy install steps below (make install-services,
# proxy-install); a minimal server won't have it, so install it like any other
# OS dependency rather than assuming it's present.
if [ "$DO_NGINX" -eq 1 ]; then
  step "OS packages (postgresql, redis-server, nginx, make)"
  PKGS="postgresql redis-server nginx make"
  CHECK_BINS="psql redis-server nginx make"
else
  step "OS packages (postgresql, redis-server, make) - skipping nginx (--no-nginx)"
  PKGS="postgresql redis-server make"
  CHECK_BINS="psql redis-server make"
fi
# Nothing else can use a Redis that isn't there yet. With danbyte-auth.conf an
# installer was stopped halfway: it gets a new password, one .env knows too.
if [ "$EXISTING" -eq 0 ]; then
  if [ -e "$(dirname "$REDIS_CONF")/danbyte-auth.conf" ] \
      || { ! command -v redis-server >/dev/null 2>&1 && [ ! -e "$REDIS_CONF" ]; }; then
    REDIS_AUTH=1
  fi
fi
need_pkg=0
for b in $CHECK_BINS; do command -v "$b" >/dev/null 2>&1 || need_pkg=1; done
if [ "$need_pkg" -eq 1 ]; then
  if command -v apt-get >/dev/null 2>&1; then
    # A fresh image's package lists are usually older than the archive;
    # without a refresh the install fails on 404s for packages that moved.
    # A host that just booted is often still installing its own updates and
    # holds the dpkg lock: wait for it rather than fail.
    apt_lists() { DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=900 update -qq >/dev/null 2>&1; }
    working "Reading the package lists" apt_lists || true
    DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=900 install -y $PKGS \
      || die "apt could not install $PKGS - install them, then re-run."
  else
    die "$PKGS missing and apt-get not found - pre-install them."
  fi
fi
systemctl enable --now postgresql redis-server >/dev/null 2>&1 || true

# WeasyPrint (label-template PDFs) renders via Pango/cairo/GDK-PixBuf shared
# libraries - pip can't provide them. Install idempotently when apt is present so
# label printing works on fresh installs and existing upgrades alike.
if command -v apt-get >/dev/null 2>&1; then
  step "PDF rendering libraries (WeasyPrint: pango/cairo/gdk-pixbuf)"
  DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=900 install -y \
    libpango-1.0-0 libpangocairo-1.0-0 libcairo2 libgdk-pixbuf-2.0-0 \
    libffi8 fonts-dejavu-core \
    || warn "Could not install WeasyPrint libraries - label PDF printing may fail until they're present."
fi

# ── 2. Node runtime (bundled → /usr/bin/node if the host's is missing/too old) ─
# rolldown-vite's native binding is engine-gated to Node ≥ 20.19; a stale system
# node makes `vite preview` (the frontend unit) crash at boot. So don't accept
# just any existing node - install the bundled runtime whenever the host's is
# absent OR below the floor.
step "Node runtime"
NODE_MIN_MAJOR=20
NODE_MIN_MINOR=19
install_bundled_node() {
  install -d /opt/danbyte-node
  cp -a "$BUNDLE/vendor/node/." /opt/danbyte-node/
  ln -sfn /opt/danbyte-node/bin/node /usr/bin/node
  ln -sfn /opt/danbyte-node/bin/npm  /usr/bin/npm
  echo "  installed bundled node → /usr/bin/node ($(/usr/bin/node -v))"
}
# Check the EXACT binary the systemd units call (/usr/bin/node), not whatever
# `node` resolves to on PATH - a new node at /usr/local/bin won't help a unit
# hardcoded to /usr/bin/node.
NODE_BIN=/usr/bin/node
node_ok() {
  [ -x "$NODE_BIN" ] || return 1
  local v major minor
  v="$("$NODE_BIN" -v 2>/dev/null | sed 's/^v//')"
  major="${v%%.*}"
  minor="${v#*.}"; minor="${minor%%.*}"
  [ -n "$major" ] || return 1
  [ "$major" -gt "$NODE_MIN_MAJOR" ] && return 0
  [ "$major" -eq "$NODE_MIN_MAJOR" ] && [ "$minor" -ge "$NODE_MIN_MINOR" ]
}
if node_ok; then
  echo "  using existing $NODE_BIN ($("$NODE_BIN" -v))"
else
  if [ -e "$NODE_BIN" ]; then
    echo "  $NODE_BIN ($("$NODE_BIN" -v 2>/dev/null || echo unknown)) is below the ${NODE_MIN_MAJOR}.${NODE_MIN_MINOR} floor - installing bundled node"
  fi
  install_bundled_node
fi

# ── 3. Service user ──────────────────────────────────────────────────────────
step "Service user '$SERVICE_USER' ($SERVICE_HOME)"
if ! id -u "$SERVICE_USER" >/dev/null 2>&1; then
  adduser --disabled-password --gecos "Danbyte service" --home "$SERVICE_HOME" "$SERVICE_USER"
fi
loginctl enable-linger "$SERVICE_USER"
[ -n "$ADMIN_LOGIN" ] && [ "$ADMIN_LOGIN" != "root" ] && usermod -aG "$SERVICE_USER" "$ADMIN_LOGIN" || true
# Create-if-missing + set mode in one step. A bare `chmod` aborts the whole run
# under `set -e` when the home doesn't exist yet (e.g. the account was made
# without one), which is never worth failing an upgrade over.
install -d -o "$SERVICE_USER" -g "$SERVICE_USER" -m 755 "$SERVICE_HOME"
SVC_UID="$(id -u "$SERVICE_USER")"

# Log directory - the app (running as the service user) writes danbyte.log +
# gunicorn logs here; see settings.LOGGING / deploy/gunicorn.conf.py.
install -d -o "$SERVICE_USER" -g "$SERVICE_USER" -m 755 "$LOG_DIR"

# Run a command as the service user with a working `systemctl --user`.
as_user() {
  sudo -u "$SERVICE_USER" env \
    HOME="$SERVICE_HOME" USER="$SERVICE_USER" \
    XDG_RUNTIME_DIR="/run/user/$SVC_UID" \
    DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$SVC_UID/bus" \
    "$@"
}
# The app's .env is read and written as the service user, never by root:
# the file and its folder are that account's, and root following a link
# put in its place would append to whatever the link names (#287). Values
# go through a pipe, never onto a command line another user can read.
env_get() {  # <key>: its value; fails when .env has none
  as_user grep -E "^$1=" "$APP/.env" | cut -d= -f2-
}
env_backfill() {  # <key> <value>: appends KEY=VALUE when .env has no KEY
  # shellcheck disable=SC2016  # $1 and $2 are the inner shell's
  printf '%s' "$2" | as_user sh -c \
    'v=$(cat); grep -qE "^$2=" "$1" && exit 0; printf "\n%s=%s\n" "$2" "$v" >>"$1"' \
    _ "$APP/.env" "$1" \
    || warn "could not add $1 to $APP/.env as $SERVICE_USER - add it yourself"
}
# Fresh installs only (#502): the distro's Redis asks for a password. Its redis.conf gains one include line at the end and nothing
# else; the password is in a file of its own, readable by root and the redis
# group only. A redis.conf that already sets a password or ACL users is left
# alone. The password comes on stdin, never on a command line.
REDIS_GROUP="${REDIS_GROUP:-redis}"
redis_require_password() {
  local pw inc _
  pw=$(cat)
  inc="$(dirname "$REDIS_CONF")/danbyte-auth.conf"
  [ -f "$REDIS_CONF" ] || { warn "no $REDIS_CONF"; return 1; }
  if grep -Eq '^[[:space:]]*(requirepass|aclfile|user)[[:space:]]' "$REDIS_CONF"; then
    warn "$REDIS_CONF already sets a password or ACL users"; return 1
  fi
  ( umask 077 && printf 'requirepass %s\n' "$pw" >"$inc.tmp" ) || return 1
  chgrp "$REDIS_GROUP" "$inc.tmp" && chmod 640 "$inc.tmp" && mv -f "$inc.tmp" "$inc" \
    || { rm -f "$inc.tmp"; warn "could not write $inc"; return 1; }
  grep -qxF "include $inc" "$REDIS_CONF" \
    || printf '\n# Danbyte (install.sh): the password is in its own file.\ninclude %s\n' \
         "$inc" >>"$REDIS_CONF" || return 1
  systemctl restart redis-server || { warn "redis-server did not restart"; return 1; }
  command -v redis-cli >/dev/null 2>&1 || return 0
  for _ in $(seq 1 40); do
    REDISCLI_AUTH="$pw" redis-cli ping 2>/dev/null | grep -q PONG && return 0
    sleep 0.25
  done
  warn "Redis does not answer with the new password"; return 1
}
# Wait for the user manager (linger spins it up) so systemctl --user works.
for _ in $(seq 1 20); do [ -S "/run/user/$SVC_UID/bus" ] && break; sleep 0.5; done

# Unprivileged ICMP: the monitoring workers ping via SOCK_DGRAM ICMP (no
# cap_net_raw), which the kernel only allows for gids inside
# net.ipv4.ping_group_range. Grant the service group so scans/pings work.
SVC_GID="$(id -g "$SERVICE_USER")"
echo "net.ipv4.ping_group_range = $SVC_GID $SVC_GID" \
  > /etc/sysctl.d/99-danbyte-icmp.conf
sysctl -q -w "net.ipv4.ping_group_range=$SVC_GID $SVC_GID" || true

# bubblewrap for the DWG converter and sandboxed scripts: the workers find
# /usr/bin/bwrap at run time and use it when it works for the service user.
# Checked here as that user, so a host whose kernel or AppArmor policy refuses
# unprivileged user namespaces says so now; the installer changes no such
# policy itself.
if [ "$SCRIPT_SANDBOX" -eq 1 ]; then
  step "Sandbox (bubblewrap)"
  if ! command -v bwrap >/dev/null 2>&1; then
    if command -v apt-get >/dev/null 2>&1; then
      DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=900 install -y bubblewrap \
        || warn "could not install bubblewrap - DWG drawings are refused and sandboxed scripts run under Landlock alone."
    else
      warn "apt-get not found - install bubblewrap yourself; until then DWG drawings are refused and sandboxed scripts run under Landlock alone."
    fi
    # Scripts on auto would move from Landlock to bubblewrap with it, which
    # keeps them off the network but for the API. An install upgraded here
    # keeps what its scripts had, unless .env already chose.
    if [ "$EXISTING" -eq 1 ] && command -v bwrap >/dev/null 2>&1 \
        && ! env_get DANBYTE_SCRIPT_SANDBOX >/dev/null 2>&1; then
      env_backfill DANBYTE_SCRIPT_SANDBOX landlock
      echo "  scripts stay on Landlock (DANBYTE_SCRIPT_SANDBOX=landlock in .env); set auto for namespaces"
    fi
  fi
  if command -v bwrap >/dev/null 2>&1; then
    if as_user bwrap --unshare-user --unshare-pid --unshare-net --ro-bind / / true >/dev/null 2>&1; then
      echo "  bubblewrap works for $SERVICE_USER"
    else
      warn "bubblewrap is installed but cannot create user namespaces for $SERVICE_USER (kernel or AppArmor policy) - sandboxed scripts run under Landlock alone; see docs/features/scripts.md."
    fi
  fi
fi

# ── Existing install: the bundle's upgrade stage does steps 4-9 ─────────────
# Then the root steps, as their own unit: this script only follows both, so
# a dropped session (sudo hands its SIGHUP on) skips nothing.
upgrade_existing() {
  local root work ver from now lock unit_state mark state step last hs told hpid rc
  local -a hargs
  step "Upgrading the existing install in $APP"
  root="$(upgrade_root)"
  mark="$root/active"
  [ ! -f "$mark" ] || die "an earlier upgrade is unfinished - run: danbyte-admin upgrade recover"
  unit_state="$(as_user systemctl --user is-active danbyte-upgrade.service 2>/dev/null || true)"
  if [ "$unit_state" = active ] || [ "$unit_state" = activating ]; then
    [ "$FORCE" -eq 1 ] || die "danbyte-upgrade.service is running - wait for it, or pass --force"
  fi
  if systemctl is-active --quiet danbyte-install-host.service; then
    [ "$FORCE" -eq 1 ] \
      || die "an earlier install.sh is still finishing (journalctl -u danbyte-install-host) - wait for it, or pass --force"
    systemctl stop danbyte-install-host.service || true
  fi
  lock="$APP/.upgrade.lock"
  if [ -e "$lock" ]; then
    # The app's rule: a lock whose unit is gone and that is older than five
    # minutes is stale.
    if [ $(( $(date +%s) - $(stat -c %Y "$lock") )) -lt 300 ] && [ "$FORCE" -eq 0 ]; then
      die "an upgrade holds $lock - wait for it, or pass --force"
    fi
    as_user rm -f "$lock"
  fi
  ver="$(tree_version "$BUNDLE")"
  from="$(tree_version "$APP")"
  [ -f "$BUNDLE/scripts/upgrade/stage.sh" ] || die "this bundle has no upgrade stage"
  # The stage's own order (a pre-release is older than its final), from this
  # bundle. --force does not cover it: older code on a newer schema.
  if /bin/sh -c '. "$1" && downgrade_refused "$2" "$3" >/dev/null' _ \
      "$BUNDLE/scripts/upgrade/lib.sh" "$ver" "$from"; then
    die "this bundle is $ver and $APP runs $from - downgrades are not supported"
  fi
  now="$(date +%s)"
  # What the root steps run, copied now into a folder only root can read:
  # host-sync.sh and what it renders from, and the previous release's nginx
  # template, which tells a site edited by hand from one Danbyte rendered
  # once the stage has replaced it.
  hs="$HS_BASE/$(date -u +%Y%m%dT%H%M%SZ)"
  install -d -m 755 "$(dirname "$HS_BASE")"
  install -d -m 700 "$HS_BASE"
  rm -rf "$hs"
  install -d -m 700 "$hs"
  # shellcheck disable=SC2046  # one path per word
  (cd "$BUNDLE" && cp --parents $(bash scripts/host-sync.sh --print-sources) \
    scripts/install-host.sh danbyte/__init__.py "$hs/") || die "could not copy the root steps to $hs"
  # Read by the service user too: root opens nothing in the app directory.
  as_user cat "$APP/deploy/nginx/danbyte.prod.conf.template" >"$hs/old.template" 2>/dev/null \
    || : >"$hs/old.template"
  work="$root/$(date -u +%Y%m%dT%H%M%SZ)-$ver"
  as_user mkdir -p "$work/src"
  # Copied by the service user through a pipe: the admin's home is often
  # closed to it, and nothing it will run is left owned by root.
  tar -C "$BUNDLE" -cf - . | as_user tar -C "$work/src" -xf -
  # The same lock the app takes, so the Updates page and the auto-upgrade
  # timer see this upgrade as busy - written by the service user.
  as_user flock "$APP/.upgrade.lock.guard" sh -c \
    'umask 077; printf "%s" "$1" >"$2.tmp" && mv -f "$2.tmp" "$2"' _ \
    "{\"owner\":\"installer-$now\",\"phase\":\"launched\",\"via\":\"systemd-run\",\"launch_confirmed\":true,\"acquired_at\":$now,\"launched_at\":$now}" \
    "$lock"
  as_user sh -c 'printf "%s\n" "$1" >"$2"' _ \
    "{\"state\":\"running\",\"step\":\"launching\",\"pct\":0,\"version_to\":\"$ver\",\"version_from\":\"$from\",\"stage_api\":1,\"trigger\":\"installer\",\"started_at\":$now}" \
    "$APP/.upgrade-status.json"
  set -- systemd-run --user --collect --unit danbyte-upgrade \
    -p KillMode=mixed -p TimeoutStopSec=300 \
    --setenv=DANBYTE_DIR="$APP" --setenv=DANBYTE_UPGRADE_WORK="$work" \
    --setenv=DANBYTE_UPGRADE_SRC="$work/src" --setenv=DANBYTE_UPGRADE_VERSION="$ver" \
    --setenv=DANBYTE_UPGRADE_FROM="$from" --setenv=DANBYTE_UPGRADE_TRIGGER=installer \
    --setenv=DANBYTE_UPGRADE_STARTED_AT="$now"
  [ "$SKIP_BACKUP" -eq 1 ] && set -- "$@" --setenv=DANBYTE_SKIP_BACKUP=1
  hargs=(--app "$APP" --user "$SERVICE_USER" --host "$HOST" --log-dir "$LOG_DIR"
         --version "$ver" --from "$from" --wait-stage --lock-owner "installer-$now"
         --old-template "$hs/old.template" --log "$hs.log" --cleanup "$hs")
  [ "$DO_NGINX" -eq 1 ] || hargs+=(--no-nginx)
  [ "$ADOPT" -eq 0 ] || hargs+=(--adopt)
  # From the stage's start to the root unit's, a hang-up must not land.
  trap '' HUP INT TERM
  if ! as_user "$@" -p OnFailure=danbyte-upgrade-recover.service \
      /bin/sh "$work/src/scripts/upgrade/stage.sh" --kind bundle >/dev/null 2>&1; then
    unit_state="$(as_user systemctl --user is-active danbyte-upgrade.service 2>/dev/null || true)"
    if [ "$unit_state" != active ] && [ "$unit_state" != activating ]; then
      # An older systemd without OnFailure= on transient units: the stage's
      # recovery timer covers it.
      as_user "$@" /bin/sh "$work/src/scripts/upgrade/stage.sh" --kind bundle >/dev/null \
        || { as_user rm -f "$lock"; rm -rf "$hs"; die "could not start danbyte-upgrade.service"; }
    fi
  fi
  hpid=""
  if ! systemd-run --unit danbyte-install-host --collect --quiet \
      -p "Description=Danbyte installer: the root steps after the upgrade" \
      /bin/sh "$hs/scripts/install-host.sh" "${hargs[@]}" >/dev/null 2>&1; then
    # Not as a unit, then, but out of this session all the same.
    setsid /bin/sh "$hs/scripts/install-host.sh" "${hargs[@]}" </dev/null >/dev/null 2>&1 &
    hpid=$!
  fi
  trap - HUP INT TERM
  echo "  running as danbyte-upgrade.service, then the root steps as danbyte-install-host.service;"
  echo "  both carry on if this session drops. Follow them:"
  echo "    sudo -u $SERVICE_USER XDG_RUNTIME_DIR=/run/user/$SVC_UID journalctl --user -fu danbyte-upgrade"
  echo "    sudo journalctl -fu danbyte-install-host     (what it says at the end: $hs.log)"
  [ -z "$hpid" ] || warn "danbyte-install-host.service did not start; the root steps run detached (pid $hpid)"
  trap 'printf "\n  still running - what it says at the end: %s.log\n" "$hs"; exit 130' INT
  last=""
  told=0
  while [ ! -f "$hs.log.rc" ]; do
    sleep 2
    state="$(sed -n 's/.*"state": *"\([a-z]*\)".*/\1/p' "$APP/.upgrade-status.json" 2>/dev/null || true)"
    step="$(sed -n 's/.*"step": *"\([a-z_]*\)".*/\1/p' "$APP/.upgrade-status.json" 2>/dev/null || true)"
    if [ -n "$step" ] && [ "$step" != "$last" ]; then echo "  - $step"; last="$step"; fi
    if [ "$told" -eq 0 ] && [ "$state" = running ] && [ -f "$mark" ]; then
      unit_state="$(as_user systemctl --user is-active danbyte-upgrade.service 2>/dev/null || true)"
      if [ "$unit_state" != active ] && [ "$unit_state" != activating ]; then
        warn "the upgrade stopped part-way; its recovery finishes or rolls it back within five minutes"
        told=1
      fi
    fi
    if ! systemctl is-active --quiet danbyte-install-host.service \
        && { [ -z "$hpid" ] || ! kill -0 "$hpid" 2>/dev/null; }; then
      sleep 1
      break
    fi
  done
  trap - INT
  cat "$hs.log" 2>/dev/null || true
  rc="$(cat "$hs.log.rc" 2>/dev/null || true)"
  if [ -z "$rc" ]; then
    warn "the root steps ended without saying how - see: journalctl -u danbyte-install-host"
    rc=1
  fi
  echo
  [ "$rc" -ne 0 ] || harden_now || rc=1
  exit "$rc"
}

if [ "$EXISTING" -eq 1 ]; then
  # Settings releases from before 0.17 did not backfill themselves.
  env_backfill DANBYTE_HTTPS "$HTTPS_VAL"
  upgrade_existing
fi

if [ "$EXISTING" -eq 0 ]; then
# ── 4. Deploy the app to $APP ────────────────────────────────────────────────
step "Deploying app → $APP"
# The home, with anything an earlier run left in it, is the service user's,
# and that user unpacks the app into it through a pipe: root writes nothing
# into the app directory (#287). -p keeps the bundle's modes, as root's tar
# did: nginx reads the static files and the maintenance page as another user.
chown -R "$SERVICE_USER:$SERVICE_USER" "$SERVICE_HOME"
as_user mkdir -p "$APP"
# Everything except the outer installer copy; keep vendor/ (python+wheels+node).
unpack_app() { tar -C "$BUNDLE" --exclude=./install.sh -cf - . | as_user tar -C "$APP" -xpf -; }
working "Copying the files" unpack_app
chmod o+x "$SERVICE_HOME"
as_user chmod o+x "$APP"   # let nginx traverse to staticfiles
# …and to the frontend's build files, which it serves at /assets/ (#485).
as_user chmod o+x "$APP/frontend" "$APP/frontend/dist" 2>/dev/null || true

# ── 5. Python venv from the bundled wheelhouse ───────────────────────────────
step "Python venv (offline wheelhouse)"
working "Installing the Python packages" as_user bash -lc "cd '$APP' && vendor/python/bin/python3 -m venv .venv \
  && .venv/bin/pip install --no-index --find-links vendor/wheels -r requirements.txt >/dev/null"

# ── 5b. DWG converter (bundled) ──────────────────────────────────────────────
# The bundle's static LibreDWG dwg2dxf came over with vendor/ above, as the
# service user's, mode 0755; settings use it while DANBYTE_CAD_CONVERTER is
# unset. Checked as the account that runs it - root runs nothing in $APP.
step "DWG converter (LibreDWG dwg2dxf)"
if as_user "$APP/vendor/cad/bin/dwg2dxf" --version >/dev/null 2>&1; then
  echo "  $APP/vendor/cad/bin/dwg2dxf"
else
  warn "the bundled dwg2dxf is missing or does not run - DWG floor-plan drawings are refused until DANBYTE_CAD_CONVERTER names a converter (DXF works)."
fi
# The converter runs only inside a bubblewrap sandbox (#424): without one
# that works for the service user, DWG is refused.
if ! command -v bwrap >/dev/null 2>&1; then
  warn "bubblewrap is not installed - DWG floor-plan drawings are refused until it is (apt install bubblewrap, or re-run without --without-bubblewrap). DXF works."
elif ! as_user bwrap --unshare-user --unshare-pid --unshare-net --ro-bind / / true >/dev/null 2>&1; then
  warn "bubblewrap cannot create user namespaces for $SERVICE_USER (kernel or AppArmor policy) - DWG floor-plan drawings are refused; see docs/reference/settings.md (DANBYTE_CAD_SANDBOX)."
fi

# ── 6. Secrets + .env (reuse existing on re-run) ─────────────────────────────
step "Configuring .env"
# The bundle's interpreter: root runs nothing from the app directory.
PYGEN="$BUNDLE/vendor/python/bin/python3"
if [ -f "$APP/.env" ]; then
  echo "  keeping existing $APP/.env"
  DB_PASSWORD="$(env_get DB_PASSWORD)"
  ADMIN_PASSWORD="$(env_get DJANGO_SUPERUSER_PASSWORD || true)"
  # Backfill DANBYTE_LOG_DIR for installs that predate file logging.
  env_backfill DANBYTE_LOG_DIR "$LOG_DIR"
  # Backfill MONITORING_SECRET_KEY (now required when DEBUG=False) for installs
  # that predate it - a fresh random key; existing secrets were encrypted under
  # the SECRET_KEY-derived key, so preserve behaviour by seeding it FROM the
  # current SECRET_KEY (keeps existing SNMP/SMTP/LDAP secrets decryptable).
  env_backfill MONITORING_SECRET_KEY "$(env_get DJANGO_SECRET_KEY)"
  # Backfill DANBYTE_HTTPS to match this install's front end: True when nginx +
  # TLS is managed here, False for --no-nginx (no terminator → Secure cookies
  # would break login). Defaults off in settings so plain-http is never locked out.
  env_backfill DANBYTE_HTTPS "$HTTPS_VAL"
else
  SECRET_KEY="$("$PYGEN" -c 'import secrets;print(secrets.token_urlsafe(50))')"
  MONITORING_SECRET_KEY="$("$PYGEN" -c 'import secrets;print(secrets.token_urlsafe(50))')"
  DB_PASSWORD="$("$PYGEN" -c 'import secrets,string;print("".join(secrets.choice(string.ascii_letters+string.digits) for _ in range(24)))')"
  ADMIN_PASSWORD="$("$PYGEN" -c 'import secrets,string;print("".join(secrets.choice(string.ascii_letters+string.digits) for _ in range(20)))')"
  REDIS_ENV="REDIS_URL=redis://localhost:6379/0"
  if [ "$REDIS_AUTH" -eq 1 ]; then
    REDIS_PASSWORD="$("$PYGEN" -c 'import secrets;print(secrets.token_hex(32))')"
    printf '%s' "$REDIS_PASSWORD" | redis_require_password \
      || die "Redis was not given a password (see above). Solve that and run the installer again."
    echo "  Redis asks for a password ($REDIS_CONF includes $(dirname "$REDIS_CONF")/danbyte-auth.conf)"
    REDIS_ENV="$REDIS_ENV
# The Redis password; the same as in
# $(dirname "$REDIS_CONF")/danbyte-auth.conf.
REDIS_PASSWORD=$REDIS_PASSWORD"
  fi
  umask 077
  # Written by the service user, its own and private from the first byte;
  # the secrets reach it on stdin.
  # shellcheck disable=SC2016  # $1 is the inner shell's
  as_user sh -c 'umask 077 && cat >"$1"' _ "$APP/.env" <<EOF
DJANGO_SECRET_KEY=$SECRET_KEY
DEBUG=False
ALLOWED_HOSTS=$HOST,127.0.0.1,localhost

# Transport hardening (Secure cookies, HSTS, http->https): on when this install
# manages nginx + TLS, off for --no-nginx (no terminator → Secure cookies would
# drop the session and loop login). Flip to True once you put TLS in front.
DANBYTE_HTTPS=$HTTPS_VAL

# Encrypts stored SNMP/SSH/SMTP/LDAP credentials; required when DEBUG=False.
# Do NOT change once credentials are stored - old ciphertext becomes unreadable.
MONITORING_SECRET_KEY=$MONITORING_SECRET_KEY

DB_NAME=danbyte
DB_USER=danbyte
DB_PASSWORD=$DB_PASSWORD
DB_HOST=127.0.0.1
DB_PORT=5432

$REDIS_ENV

DANBYTE_LOG_DIR=$LOG_DIR

DJANGO_SUPERUSER_USERNAME=admin
DJANGO_SUPERUSER_EMAIL=admin@$HOST
DJANGO_SUPERUSER_PASSWORD=$ADMIN_PASSWORD
EOF
  as_user chmod 600 "$APP/.env"
fi

# ── 7. PostgreSQL role + database (idempotent) ───────────────────────────────
step "PostgreSQL role + database"
# The password may come from a .env the service account wrote: psql quotes it
# (:'pw'), so no value can end the string and run SQL as postgres.
# It goes in on stdin: sudo writes the arguments of a command to the system log.
pg_role_sql() {
  local pw="${DB_PASSWORD//\\/\\\\}"
  pw="${pw//\'/\'\'}"
  printf '%s\n' "\\set pw '$pw'" "CREATE ROLE danbyte LOGIN PASSWORD :'pw';"
}
sudo -u postgres psql -tAc "SELECT 1 FROM pg_roles WHERE rolname='danbyte'" | grep -q 1 \
  || pg_role_sql | sudo -u postgres psql -q -v ON_ERROR_STOP=1
sudo -u postgres psql -tAc "SELECT 1 FROM pg_database WHERE datname='danbyte'" | grep -q 1 \
  || sudo -u postgres psql -qc "CREATE DATABASE danbyte OWNER danbyte"

# ── 8. Migrate + bootstrap + static (offline; reads .env) ────────────────────
step "Migrate + bootstrap"
as_user bash -lc "cd '$APP' && .venv/bin/python manage.py migrate --noinput \
  && .venv/bin/python manage.py bootstrap"
working "Collecting the static files" as_user bash -lc "cd '$APP' \
  && .venv/bin/python manage.py collectstatic --noinput >/dev/null \
  && chmod -R u=rwX,go=rX staticfiles"   # nginx reads them from disk

# ── 9. systemd units ─────────────────────────────────────────────────────────
step "Installing + (re)starting services"
# ONLY the production unit set. This used to also run `install-services`, which
# links the dev units - including danbyte-infra, the docker-compose Postgres +
# Redis stack. On a host that already ran Postgres that left an idle, empty
# container competing for 5432 (issue #14).
as_user bash -lc "cd '$APP' && make install-prod-services >/dev/null"

# `danbyte` on PATH, so an administrator over SSH does not have to know where
# the app was installed. A symlink rather than a shell alias: an alias exists
# only in an interactive shell that sourced it, so it would be missing from
# sudo, cron and every non-login session - exactly when this is wanted.
# -f so a re-install or an upgrade re-points it instead of failing.
if [ -d /usr/local/bin ]; then
  ln -sfn "$APP/scripts/danbyte-admin" /usr/local/bin/danbyte
fi
DANBYTE_UNITS="danbyte-web danbyte-ws danbyte-frontend-prod danbyte-workers danbyte-fastlane danbyte-scheduler danbyte-docs"
# enable = start at boot; restart = pick up freshly-deployed code (a plain
# `enable --now` is a no-op on already-running units, so a re-install/upgrade
# would keep serving the OLD code - restart is what makes the update take).
as_user systemctl --user enable $DANBYTE_UNITS >/dev/null 2>&1 || true
working "Starting the services" as_user systemctl --user restart $DANBYTE_UNITS
# What this bundle installed, so the first upgrade can remove the files the
# next release no longer ships.
as_user sh -c 'cd "$1" && find . \( -path ./vendor -o -path ./frontend/dist -o -path ./frontend/node_modules -o -path ./staticfiles -o -path ./.git -o -path ./.venv -o -path ./media -o -path ./plugins_local -o -name __pycache__ \) -prune -o \( -type f -o -type l \) -print | grep -v "^\./install\.sh$\|^\./\.env$\|^\./\.release-files" | LC_ALL=C sort >.release-files.tmp && mv -f .release-files.tmp .release-files' _ "$APP" || true
fi

# ── 10. logrotate, nginx + TLS, the certificate unit (from this bundle) ──────
# Rotation for the log files: the app rotates nothing itself when this
# exists (#231). The nginx site and the root unit that applies a certificate
# the app drops (Settings → Network → Site certificate). Rendered from this
# bundle as root; nothing from the app directory runs as root. (An upgrade
# never gets here: its root unit does this once the stage is done.)
# Danbyte and the server's users read what the root steps write; .env is done.
umask 022
step "Host: logrotate$( [ "$DO_NGINX" -eq 1 ] && echo ", nginx + TLS for $HOST, certificate unit")"
set -- --app "$APP" --user "$SERVICE_USER" --host "$HOST" --log-dir "$LOG_DIR" --fresh
[ "$DO_NGINX" -eq 1 ] || set -- "$@" --no-nginx
bash "$BUNDLE/scripts/host-sync.sh" "$@"

# ── Done ─────────────────────────────────────────────────────────────────────
if [ "$DO_NGINX" -eq 1 ]; then
  URL="https://$HOST/"
else
  # No managed terminator - the app serves plain HTTP on the frontend port.
  URL="http://$HOST:3000/  (no nginx; put your own TLS in front, then set DANBYTE_HTTPS=True)"
fi
# host-sync says whether the certificate the site serves is self-signed.
CERT_NEXT=""
if grep -q '"certificate":"self-signed"' /etc/danbyte/host-sync.json 2>/dev/null; then
  CERT_NEXT="
  • The certificate is self-signed. Settings → Network → Site certificate
    gets a real one (Let's Encrypt in one click) or takes an uploaded pair."
fi
cat <<EOF

$(printf '\033[1;32m✓ Danbyte is installed.\033[0m')

  URL:      $URL
  Admin:    admin
  Password: ${ADMIN_PASSWORD:-<existing>}

Next:
  • Sign in, then change the admin password (User → Preferences) and remove
    DJANGO_SUPERUSER_PASSWORD from $APP/.env.${CERT_NEXT}
  • Manage services as the service user:  sudo machinectl shell $SERVICE_USER@

EOF
harden_now || exit 1
