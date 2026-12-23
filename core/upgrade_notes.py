"""Operator steps a release needs after the upgrade itself.

Some changes cannot ride a migration: an nginx location, a new volume, a
system package. Each such step is an :class:`UpgradeNote` here, shipped
with the code on every path (git, bundle, image). After an upgrade the
notes for the running version are *pending* until a deployment admin marks
them done; ``DeploymentSettings.upgrade_notes_done`` holds the ids. A
fresh install seeds that list with everything up to its own version, so it
never sees steps for what it started on.

Add a note in the same change as the feature that needs it.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from .version import deployment_method, is_newer, release_core, system_version

PLATFORMS = ("systemd", "docker")
#: The most links one card shows.
LINKS = 20


@dataclass(frozen=True)
class UpgradeNote:
    id: str
    version: str
    title: str
    body: str
    snippet: str = ""
    docs: str = ""
    #: A page of the web app to go on from, and what the link is called.
    page: str = ""
    page_label: str = ""
    platforms: tuple[str, ...] = PLATFORMS
    # Returns True when the step is already done; such a note is never shown.
    check: Callable[[], bool] | None = None
    #: Pages to go through one by one, ``{page, label}`` each.
    links: Callable[[], list[dict]] | None = None
    # What this install itself is like, said after the body.
    says: Callable[[], str] | None = None
    # A step on the host as root (nginx, logrotate, the certificate unit):
    # the snippet starts with the one command that does all of those.
    host: bool = False

    def as_dict(self, by_hand: bool = False) -> dict:
        """``by_hand``: a root step's own snippet alone, without the command
        that does every root step (the combined card shows that once)."""
        from django.conf import settings

        # @@APP@@: this install's app directory, as the templates spell it.
        links = self.links() if self.links else []
        snippet = self.snippet.replace("@@APP@@", str(settings.BASE_DIR))
        if self.host and not by_hand:
            snippet = f"{host_sync_command()}\n# or by hand:\n{snippet}" if snippet \
                else host_sync_command()
        return {
            "id": self.id,
            "version": self.version,
            "title": self.title,
            "body": " ".join(filter(None, (self.body, self.says and self.says()))),
            "snippet": snippet,
            "docs": self.docs,
            "page": self.page,
            "page_label": self.page_label,
            "links": links[:LINKS],
            "more": max(len(links) - LINKS, 0),
            "platforms": list(self.platforms),
        }


def host_sync_command() -> str:
    """What does the root steps of every release at once: logrotate, the
    certificate unit, and the nginx site - re-rendered only while it is still
    what Danbyte rendered (a changed one gets danbyte.conf.new beside it).

    From the unpacked bundle of the release that runs, which root owns, and
    never from the app directory: the service account owns that, and a
    script changed there would run as root (#287). A git install takes the
    same bundle - ``--host-only`` changes no code."""
    from danbyte import __version__

    from .version import DEFAULT_RELEASE_REPO

    # An upgrade from the app deletes its bundle when it is done, so the
    # command fetches a copy root owns rather than send anyone looking.
    v = __version__
    name = f"danbyte-{v}-linux-x86_64"
    return (
        f"# as root, outside the app directory (an upgrade from the app keeps no bundle);\n"
        f"# offline, copy {name}.tar.gz and its .sha256 here instead of curl:\n"
        f"cd /root\n"
        f"curl -fLO {DEFAULT_RELEASE_REPO}/releases/download/v{v}/{name}.tar.gz\n"
        f"curl -fLO {DEFAULT_RELEASE_REPO}/releases/download/v{v}/{name}.tar.gz.sha256\n"
        f"sha256sum -c {name}.tar.gz.sha256\n"
        f"sudo tar xzf {name}.tar.gz && cd {name}\n"
        "sudo ./install.sh --host-only"
    )


# The block as the installer renders it today - with buffering on (0.16.12),
# so a host that adds it now needs no second step (#242).
_NGINX_BACKUPS = """\
location ^~ /api/backups/ {
    proxy_pass http://127.0.0.1:8000;
    proxy_set_header Host $http_host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_request_buffering on;
    proxy_max_temp_file_size 10240m;
    proxy_read_timeout 600s;
    client_max_body_size 8g;
}
# then: sudo nginx -t && sudo systemctl reload nginx"""

_NGINX_BACKUPS_BUFFER = """\
# in the /api/backups/ block, replace "proxy_request_buffering off;" with:
    proxy_request_buffering on;
    proxy_max_temp_file_size 10240m;
# then: sudo nginx -t && sudo systemctl reload nginx"""

# deploy/logrotate/danbyte as the installer fills it in, spelled out: root
# installs what the snippet shows, never a file from the app directory,
# which the service account could have changed (#287).
_LOGROTATE = """\
# as root (adjust the log dir and the user to yours):
sudo tee /etc/logrotate.d/danbyte >/dev/null <<'EOF'
/var/log/danbyte/*.log {
    su danbyte danbyte
    size 10M
    rotate 5
    compress
    delaycompress
    copytruncate
    missingok
    notifempty
}
EOF
# then, as the service user:
systemctl --user restart danbyte-web danbyte-workers danbyte-ws danbyte-fastlane danbyte-scheduler"""

# The certificate unit alone - which the installer's root steps leave out on
# an install without nginx - from the same root-owned bundle.
_TLS_UNIT = "sudo make install-tls-unit APP=@@APP@@   # the unit alone, in the same bundle"

_NGINX_ACME = """\
# in the :80 server, before the redirect:
location /.well-known/acme-challenge/ {
    proxy_pass http://127.0.0.1:8000;
    proxy_set_header Host $http_host;
}
# then: sudo nginx -t && sudo systemctl reload nginx"""


_NGINX_MEDIA = """\
# in /etc/nginx/sites-available/danbyte.conf, replace the /media/ block:
location /media/ {
    proxy_pass http://127.0.0.1:8000;
    proxy_set_header Host $http_host;
    proxy_set_header X-Forwarded-Proto $scheme;
    access_log off;
}
# then: sudo nginx -t && sudo systemctl reload nginx"""


def _media_proxied() -> bool:
    """True when the site's nginx config already hands /media/ to Danbyte.

    Reads the config if it can; a config it cannot find or read says
    nothing, so the note stays up rather than being hidden on a guess.
    """
    import re
    from pathlib import Path

    for path in (Path("/etc/nginx/sites-enabled/danbyte.conf"),
                 Path("/etc/nginx/sites-available/danbyte.conf")):
        try:
            text = path.read_text()
        except OSError:
            continue
        block = re.search(r"location\s+/media/\s*\{([^}]*)\}", text)
        return bool(block and "proxy_pass" in block.group(1))
    return False


def _backups_buffered() -> bool:
    """True when the site's nginx no longer streams backup uploads through."""
    from pathlib import Path

    for path in (Path("/etc/nginx/sites-enabled/danbyte.conf"),
                 Path("/etc/nginx/sites-available/danbyte.conf")):
        try:
            text = path.read_text()
        except OSError:
            continue
        return "proxy_request_buffering off" not in text
    return False


def _logrotate_installed() -> bool:
    """Done when the config exists, or when nothing writes log files at all."""
    import os
    from pathlib import Path

    if not os.getenv("DANBYTE_LOG_DIR", "").strip():
        return True
    return Path("/etc/logrotate.d/danbyte").exists()


def _tls_unit_installed() -> bool:
    from .site_tls import UNIT_FILE

    return UNIT_FILE.exists()


TLS_SERVICE_FILE = "/etc/systemd/system/danbyte-tls.service"


def _tls_unit_runs_root_owned_script() -> bool:
    """Done when the certificate unit runs a script outside the app's tree
    (or there is no unit to fix: the 0.16.0 note installs one)."""
    from pathlib import Path

    from django.conf import settings

    try:
        text = Path(TLS_SERVICE_FILE).read_text()
    except FileNotFoundError:
        return True
    except OSError:
        return False
    app = str(Path(settings.BASE_DIR).resolve())
    for line in text.splitlines():
        if line.strip().startswith("ExecStart="):
            return app not in line and str(settings.BASE_DIR) not in line
    return False


#: What scripts/host-sync.sh last applied - install.sh runs it after its
#: upgrade and with ``--host-only``.
HOST_SYNC_STAMP = "/etc/danbyte/host-sync.json"
#: The files it renders the host from, in the order it hashes them (its
#: ``--print-sources``).
HOST_SYNC_SOURCES = (
    "scripts/host-sync.sh",
    "scripts/danbyte-tls-apply.sh",
    "deploy/logrotate/danbyte",
    "deploy/systemd/danbyte-tls.path.template",
    "deploy/systemd/danbyte-tls.service.template",
    "deploy/nginx/danbyte.prod.conf.template",
)


def host_sources_digest(base=None) -> str | None:
    """sha256 of those files in ``base`` (default: this tree), the way
    host-sync stamps them; None when one is missing."""
    import hashlib
    from pathlib import Path

    from django.conf import settings

    root = Path(base or settings.BASE_DIR)
    digest = hashlib.sha256()
    for rel in HOST_SYNC_SOURCES:
        try:
            digest.update((root / rel).read_bytes())
        except OSError:
            return None
    return digest.hexdigest()


def _host_files_applied() -> bool:
    """Done when host-sync last ran with this tree's host files and nginx
    took the site (one it left alone because it was edited by hand counts).
    A stamp it cannot read says nothing, so the note stays up."""
    import json
    from pathlib import Path

    want = host_sources_digest()
    if want is None:
        return True  # this tree carries no host files to apply
    try:
        stamp = json.loads(Path(HOST_SYNC_STAMP).read_text())
    except (OSError, ValueError):
        return False
    return isinstance(stamp, dict) and stamp.get("sources") == want and stamp.get("ok") is not False


_NGINX_TEMP_SIZE = """\
# nginx takes k or m for this size, never g:
sudo sed -i 's/proxy_max_temp_file_size 10g;/proxy_max_temp_file_size 10240m;/' \\
    /etc/nginx/sites-available/danbyte.conf
sudo nginx -t && sudo systemctl reload nginx"""

_NGINX_PROTO = """\
# in /etc/nginx/sites-available/danbyte.conf, add to the /media/ and the
# /static/ block (the https server):
    proxy_set_header X-Forwarded-Proto $scheme;
# then: sudo nginx -t && sudo systemctl reload nginx"""


def _site_config() -> str | None:
    """The site's nginx config, or None when it cannot be read."""
    from pathlib import Path

    for path in (Path("/etc/nginx/sites-enabled/danbyte.conf"),
                 Path("/etc/nginx/sites-available/danbyte.conf")):
        try:
            return path.read_text()
        except OSError:
            continue
    return None


def _acme_proxied() -> bool:
    """Done when the site's nginx hands ACME challenges to Danbyte."""
    import re

    text = _site_config()
    if text is None:
        return False
    block = re.search(r"location\s+(?:\^~\s+)?/\.well-known/acme-challenge/\s*\{([^}]*)\}", text)
    return bool(block and "proxy_pass" in block.group(1))


def _backups_location() -> bool:
    """Done when the site's nginx has its own location for backup uploads."""
    import re

    text = _site_config()
    if text is None:
        return False
    return bool(re.search(r"location\s+(?:\^~\s+)?/api/backups/\s*\{", text))


def _temp_size_valid() -> bool:
    """Done when no size in the config carries a g suffix nginx refuses."""
    import re

    text = _site_config()
    if text is None:
        return False
    return not re.search(r"proxy_max_temp_file_size\s+\d+[gG]\s*;", text)


def _proxied_blocks_forward_proto() -> bool:
    """Done when every /media/ and /static/ block that proxies to Danbyte
    says which scheme the request came in on."""
    import re

    text = _site_config()
    if text is None:
        return False
    for block in re.findall(r"location\s+/(?:media|static)/\s*\{([^}]*)\}", text):
        if "proxy_pass" in block and "X-Forwarded-Proto" not in block:
            return False
    return True


#: The grant auth_api 0025 makes when trimming all-object grants would have
#: left nobody able to manage users. The migration keeps a frozen copy; a
#: test pins the two.
KEPT_ACCESS_GRANT = "Kept user management (0.17 upgrade)"


def _no_kept_access_grant() -> bool:
    """Done once the grant the 0.17 upgrade made to keep user management no
    longer reaches an active account with users, groups or permissions:
    deleted, renamed, disabled, trimmed or emptied.

    Only that grant counts. An all-object grant an admin names the access
    types on after the upgrade (view on users for auditors, say) is a
    deliberate choice, not something the upgrade left behind.
    """
    from django.contrib.auth import get_user_model

    from auth_api.models import ObjectPermission
    from auth_api.object_types import ACCESS_TYPES

    User = get_user_model()
    # 0026 splits it by verbs: "<name>: view, change" counts too.
    for perm in ObjectPermission.objects.filter(
        name__startswith=KEPT_ACCESS_GRANT, enabled=True
    ):
        if not any(t in (perm.object_types or []) for t in ACCESS_TYPES):
            continue
        if perm.users.filter(is_active=True).exists() or User.objects.filter(
            is_active=True, groups__in=perm.groups.all()
        ).exists():
            return False
    return True


_NGINX_MAP_CSP = """\
# in /etc/nginx/sites-available/danbyte.conf, in the Content-Security-Policy:
#   connect-src: add https://vector.openstreetmap.org (or your vector host)
#   then add:    worker-src 'self' blob:;
sudo sed -i "s|connect-src 'self'|connect-src 'self' https://vector.openstreetmap.org|; \\
s|; frame-ancestors|; worker-src 'self' blob:; frame-ancestors|" \\
    /etc/nginx/sites-available/danbyte.conf
sudo nginx -t && sudo systemctl reload nginx"""


def _map_csp_allows_vector() -> bool:
    """Done when the site's CSP lets the vector basemap run its worker."""
    text = _site_config()
    if text is None:
        return False
    return "worker-src" in text


_VULN_HOSTS = "https://services.nvd.nist.gov https://api.first.org https://api.osv.dev"
_NGINX_VULN_CSP = f"""\
# in /etc/nginx/sites-available/danbyte.conf, in the Content-Security-Policy:
#   connect-src: add {_VULN_HOSTS}
#   (and the host of any NVD, EPSS or OSV mirror set under Vulnerability data)
grep -q services.nvd.nist.gov /etc/nginx/sites-available/danbyte.conf || \\
sudo sed -i "s|\\(connect-src [^;]*\\);|\\1 {_VULN_HOSTS};|" \\
    /etc/nginx/sites-available/danbyte.conf
sudo nginx -t && sudo systemctl reload nginx"""


def _vuln_csp_allows_browser_sync() -> bool:
    """Done when the site's CSP lets the browser reach NVD (#451)."""
    text = _site_config()
    if text is None:
        return False
    return "services.nvd.nist.gov" in text


_LIBRARY_HOST = "https://danbyte-net.github.io"
_NGINX_LIBRARY_CSP = f"""\
# in /etc/nginx/sites-available/danbyte.conf, in the Content-Security-Policy:
#   connect-src: add {_LIBRARY_HOST}
#   (or the host of your own MODEL_PACK_CATALOG_URL)
grep -q danbyte-net.github.io /etc/nginx/sites-available/danbyte.conf || \\
sudo sed -i "s|\\(connect-src [^;]*\\);|\\1 {_LIBRARY_HOST};|" \\
    /etc/nginx/sites-available/danbyte.conf
sudo nginx -t && sudo systemctl reload nginx"""


def _library_csp_allows_browser() -> bool:
    """Done when the site's CSP lets the browser read the device library."""
    text = _site_config()
    if text is None:
        return False
    return "danbyte-net.github.io" in text


_NGINX_WASM_CSP = """\
# in /etc/nginx/sites-available/danbyte.conf, in the Content-Security-Policy:
#   script-src: add 'wasm-unsafe-eval' (WebAssembly compile only, not eval)
grep -q wasm-unsafe-eval /etc/nginx/sites-available/danbyte.conf || \\
sudo sed -i "s|\\(script-src [^;]*\\);|\\1 'wasm-unsafe-eval';|" \\
    /etc/nginx/sites-available/danbyte.conf
sudo nginx -t && sudo systemctl reload nginx"""


def _wasm_csp_allows_models() -> bool:
    """Done when the site's CSP lets WebAssembly compile (3D models)."""
    text = _site_config()
    if text is None:
        return False
    return "'wasm-unsafe-eval'" in text


#: The TLS lines of the production template's 443 server (#497); a test
#: pins them to the template.
NGINX_TLS_LINES = """\
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_ciphers ECDHE-ECDSA-AES128-GCM-SHA256:ECDHE-RSA-AES128-GCM-SHA256:ECDHE-ECDSA-AES256-GCM-SHA384:ECDHE-RSA-AES256-GCM-SHA384:ECDHE-ECDSA-CHACHA20-POLY1305:ECDHE-RSA-CHACHA20-POLY1305;
    ssl_prefer_server_ciphers off;
    ssl_session_timeout 1d;
    ssl_session_cache shared:DanbyteSSL:10m;
    ssl_session_tickets off;"""

_NGINX_TLS = f"""\
# in /etc/nginx/sites-available/danbyte.conf, in the 443 server, after
# ssl_certificate_key:
{NGINX_TLS_LINES}
# then: sudo nginx -t && sudo systemctl reload nginx"""


def _tls_pinned() -> bool:
    """Done when the site's nginx names its own TLS protocols and suites."""
    import re

    text = _site_config()
    if text is None:
        return False
    return all(re.search(rf"(?m)^\s*{d}\s+[^;#]+;", text) for d in ("ssl_protocols", "ssl_ciphers"))


_NGINX_RATE_LIMITS = """\
# in /etc/nginx/sites-available/danbyte.conf - at the top, beside the maps:
limit_req_zone $binary_remote_addr zone=danbyte_auth:10m rate=1r/s;
limit_req_zone $binary_remote_addr zone=danbyte_csp:10m rate=2r/s;
# in the 443 server, before location /api/:
    location ~ ^/api/auth/(login|mfa/verify|mfa/resend|password-reset|password-reset/confirm|set-password)/$ {
        limit_req zone=danbyte_auth burst=5 nodelay;
        limit_req_status 429;
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $http_host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
    location = /api/csp-report/ {
        limit_req zone=danbyte_csp burst=20 nodelay;
        limit_req_status 429;
        client_max_body_size 16k;
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $http_host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
# and at the end of the 443 server:
    error_page 429 @danbyte_rate_limited;
    location @danbyte_rate_limited {
        internal;
        default_type application/json;
        return 429 '{"detail":"Too many attempts from this address. Wait a minute and try again."}';
    }
# then: sudo nginx -t && sudo systemctl reload nginx"""


def _rate_limited() -> bool:
    """Done when the site's nginx limits the sign-in endpoints."""
    import re

    text = _site_config()
    if text is None:
        return False
    return bool(re.search(r"(?m)^\s*limit_req\s+zone=danbyte_auth\b", text))


#: The maintenance page's policy line (#498); a test pins it to the template.
NGINX_MAINTENANCE_CSP_LINE = (
    "        add_header Content-Security-Policy \"default-src 'none'; "
    "style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; "
    "frame-ancestors 'self'\" always;"
)

_NGINX_MAINTENANCE_CSP = f"""\
# in /etc/nginx/sites-available/danbyte.conf, in location @danbyte_maintenance,
# after add_header Retry-After:
{NGINX_MAINTENANCE_CSP_LINE}
# then: sudo nginx -t && sudo systemctl reload nginx"""


def _maintenance_csp() -> bool:
    """Done when the site's maintenance page names a policy of its own."""
    import re

    text = _site_config()
    if text is None:
        return False
    text = re.sub(r"(?m)#.*$", "", text)
    start = text.find("location @danbyte_maintenance")
    if start < 0:
        return False
    block = text[start + 1:]
    end = block.find("location ")
    block = block if end < 0 else block[:end]
    return bool(re.search(r"add_header\s+Content-Security-Policy\s", block))


_REDIS_AUTH = """\
# 1. pick a quiet moment: Jobs shows nothing running (queued jobs are kept)
# 2. as root: give Redis the password, without restarting it yet
pw=$(openssl rand -hex 32)
( umask 027; printf 'requirepass %s\\n' "$pw" > /etc/redis/danbyte-auth.conf )
chgrp redis /etc/redis/danbyte-auth.conf
printf '\\ninclude /etc/redis/danbyte-auth.conf\\n' >> /etc/redis/redis.conf
# 3. the same password in .env, as the service user
printf '\\nREDIS_PASSWORD=%s\\n' "$pw" | sudo -u danbyte tee -a @@APP@@/.env >/dev/null
# 4. Redis, then every Danbyte unit, back to back
systemctl restart redis-server && danbyte services restart
# Docker: set REDIS_PASSWORD in the stack's .env, then docker compose up -d"""


_UNIT_PATHS = """\
# as the service user: every local backup directory outside the default one
echo 'DANBYTE_UNIT_WRITABLE_PATHS=/srv/danbyte-backups' >> @@APP@@/.env
cd @@APP@@ && make unit-hardening
systemctl --user restart danbyte-web
# what each unit got:  make unit-hardening-status"""


def _local_targets_covered() -> bool:
    """Done when every local backup target is the default backup directory
    or listed in DANBYTE_UNIT_WRITABLE_PATHS: the web unit's sandbox then
    lets the target's test write there."""
    import os
    from pathlib import Path

    from django.conf import settings

    from backups.models import BackupTarget

    allowed = [Path(str(settings.DANBYTE_BACKUP_DIR))]
    raw = os.getenv("DANBYTE_UNIT_WRITABLE_PATHS", "").replace(":", " ").replace(",", " ")
    allowed += [Path(p) for p in raw.split()]
    for cfg in BackupTarget.objects.filter(kind="local").values_list("config", flat=True):
        path = Path(os.path.abspath(os.path.expanduser((cfg or {}).get("path") or "")))
        if not any(path == a or a in path.parents for a in allowed):
            return False
    return True


def _redis_auth_on() -> bool:
    """Done when Danbyte sends Redis a password or reaches it over a unix
    socket."""
    from django.conf import settings

    conf = getattr(settings, "DANBYTE_REDIS", None)
    return bool(conf and (conf.password or conf.unix))


def _outposts_run_discovery() -> bool:
    """Done when every Outpost a discovery profile runs on says it can run
    discovery work (or no profile runs on an Outpost)."""
    try:
        from discovery.models import InventoryProfile
        from discovery.outposts import capabilities
        from monitoring.models import MonitoringEngine
    except ImportError:
        return True
    if not InventoryProfile.objects.exclude(runs_on="server").exists():
        return True
    return all(capabilities(e).get("kinds") for e in MonitoringEngine.objects.filter(
        kind=MonitoringEngine.REMOTE, enabled=True))


#: Migration api 0265 marks this note done when the fixed version ran here
#: (#501); a test pins the two ids.
PREFIX_CLEANUP_NOTE = "0.19.2-prefix-cleanup"

_PREFIX_LOSS = """\
# as the service user, in the app directory (Docker: docker compose exec backend python manage.py …):
.venv/bin/python manage.py prefix_loss_report --backup <id of the backup taken before the 0.19 upgrade>
# a pg_dump -Fc file of your own instead:
.venv/bin/python manage.py prefix_loss_report --dump /path/to/danbyte.dump"""

_SECRET_CLEANUP = """\
# as the service user, in the app directory (Docker: docker compose exec backend python manage.py …):
.venv/bin/python manage.py cleanup_secret_store            # lists, removes nothing
.venv/bin/python manage.py cleanup_secret_store --delete   # local store
.venv/bin/python manage.py cleanup_secret_store --delete --remote   # Vault / Key Vault too"""


def _no_secret_orphans() -> bool:
    """Done when only the local store is configured and it holds no secret
    whose record is gone. An external store cannot be checked cheaply, so the
    note stays up while one is configured."""
    from monitoring.secret_refs import owner_exists
    from monitoring.secret_store import configured_stores

    stores = configured_stores()
    if any(not getattr(store, "transactional", False) for _, store in stores):
        return False
    return all(
        owner_exists(tenant, ref)
        for _, store in stores
        for tenant, ref in store.managed_refs()
    )


def _lost_a_tenant() -> list:
    from auth_api.switched_off import concerned

    return concerned()[0]


def _kept_a_tenant() -> list:
    from auth_api.switched_off import concerned

    return concerned()[1]


def _named(pairs) -> list[dict]:
    from auth_api.switched_off import links

    return links(pairs)


def _reading_tokens():
    from auth_api.models import ApiToken

    return ApiToken.objects.filter(reads_secrets=True, kind="user").select_related(
        "user", "tenant").order_by("tenant__name", "user__username", "name")


def _no_checks_waiting() -> bool:
    from monitoring.host_key_trust import waiting_checks

    return not waiting_checks()


def _checks_waiting() -> str:
    from monitoring.host_key_trust import waiting_checks

    n = len(waiting_checks())
    return f"{n} check{' does' if n == 1 else 's do'} not sign in now."


def _oidc_people():
    from django.contrib.auth import get_user_model

    return get_user_model().objects.filter(
        is_active=True, profile__auth_source="sso", profile__sso_provider__enabled=True,
        profile__sso_provider__protocol="oidc")


def _no_oidc() -> bool:
    from auth_api.models import IdentityProvider

    return not IdentityProvider.objects.filter(enabled=True, protocol="oidc").exists()


def _who_signs_in_with_sso() -> str:
    n = _oidc_people().count()
    return f"{n} {'person signs' if n == 1 else 'people sign'} in that way here."


def _no_schedules() -> bool:
    from discovery.models import InventoryProfile

    return not InventoryProfile.objects.filter(interval_hours__gt=0).exists()


def _no_token_reads() -> bool:
    return not _reading_tokens().exists()


def _tokens_that_read() -> str:
    rows = list(_reading_tokens()[:21])
    said = [f"{t.name} ({t.user.get_username()}, {t.tenant.name})" for t in rows[:20]]
    return "Allowed now: " + ", ".join(said) + (" and more." if len(rows) > 20 else ".")


def _without_key():
    """Devices and virtual machines with an SSH login of their own and no
    accepted host key."""
    from monitoring.models import DeviceCredential, SSHHostKey

    kept = DeviceCredential.objects.filter(kind__in=("ssh_password", "ssh_key"))
    known = SSHHostKey.objects.filter(uploaded=True)
    return [
        kept.filter(**{f"{field}__isnull": False}).exclude(
            **{f"{field}__in": known.filter(**{f"{field}__isnull": False}).values(field)}
        ).order_by().values(field).distinct()
        for field in ("device", "virtual_machine")]


def _no_machine_without_key() -> bool:
    from core.models import DeploymentSettings

    return not DeploymentSettings.load().ssh_terminal_enabled or not any(
        rows.exists() for rows in _without_key())


def _machines_without_key() -> str:
    n = sum(rows.count() for rows in _without_key())
    return f"{n} machine{' has' if n == 1 else 's have'} an SSH login and no accepted key."


def _no_plan_secrets_cleaned() -> bool:
    """Done when the upgrade took no key out of a planned change (planning
    0016 marks the ones it did)."""
    from planning.models import PlannedChange

    return not PlannedChange._base_manager.filter(
        display__contains=[{"cleaned": True}]).exists()


# Newest first.
def _whose_timezone() -> str:
    """Where one zone is still shown to everybody, after 0.22's migration."""
    from .models import DeploymentSettings, TenantSettings

    dep = DeploymentSettings.load()
    said = []
    if dep.one_timezone:
        said.append(f"Here everybody still sees times in {dep.display_timezone or 'UTC'}, "
                    "because that zone was saved in the settings.")
    tenants = list(TenantSettings.objects.filter(override_datetime=True, one_timezone=True)
                   .select_related("tenant").order_by("tenant__name")[:5])
    if tenants:
        said.append("Tenants with one zone for everybody: " + ", ".join(
            f"{t.tenant.name} ({t.display_timezone or 'UTC'})" for t in tenants) + ".")
    return " ".join(said) or "Here nobody had saved a zone, so this is what people see now."


NOTES: tuple[UpgradeNote, ...] = (
    UpgradeNote(
        id="0.22.0-switched-off-lost",
        version="0.22.0",
        title="People who may have lost a tenant",
        body=(
            "A permission that was switched off went on opening its tenants while anybody "
            "else had one there that was on. It doesn't any more. These people reached a "
            "tenant only that way. If one still needs it, switch the permission on again or "
            "add the tenant to the person."
        ),
        docs="features/permissions/#which-tenants",
        check=lambda: not _lost_a_tenant(),
        links=lambda: _named(_lost_a_tenant()),
    ),
    UpgradeNote(
        id="0.22.0-switched-off-kept",
        version="0.22.0",
        title="Look at these people's tenants",
        body=(
            "They have a tenant on their profile, and every permission of theirs there is "
            "switched off. A sign-in through a directory or an identity provider may have "
            "added it by mistake, or somebody did by hand: Danbyte can't tell, so it removed "
            "nothing. Take away the ones that shouldn't be there."
        ),
        docs="features/permissions/#which-tenants",
        check=lambda: not _kept_a_tenant(),
        links=lambda: _named(_kept_a_tenant()),
    ),
    UpgradeNote(
        id="0.22.0-own-timezone",
        version="0.22.0",
        title="Check whose time zone people see",
        body=(
            "Each person now sees times in the zone of their own computer, unless "
            "you show one zone to everybody. Change it under Settings → Branding & "
            "identity → Date & time, or per tenant under Settings → Tenant policy."
        ),
        says=_whose_timezone,
        docs="getting-started/upgrading/#time-zones-022",
    ),
    UpgradeNote(
        id="0.22.0-planned-secrets",
        version="0.22.0",
        title="Decide whether to change keys that were in planned changes",
        body=(
            "Some planned changes held a password or key, such as a Wi-Fi or "
            "IPsec pre-shared key, that people who could see the plan may have "
            "been able to read. The upgrade removed them from the plans and the "
            "change log; change a key if somebody saw it who shouldn't have. "
            "Text in assistant conversations is left as it was."
        ),
        docs="getting-started/upgrading/#keys-in-planned-changes-022",
        check=_no_plan_secrets_cleaned,
    ),
    UpgradeNote(
        id="0.22.0-tokens-and-secrets",
        version="0.22.0",
        title="Check which API tokens read stored secrets",
        body=(
            "An API token now reads a stored password or key, or the private key of a "
            "certificate request, only when it was allowed to. The same goes for "
            "accepting SSH host keys and moving stored logins. "
            "Tokens that may have read one in the last 90 days, by the change log, were "
            "allowed, so push tools keep working. Each person changes their own under "
            "Preferences → API tokens. To forbid it for the whole install: Settings → "
            "Security → API tokens and secrets."
        ),
        says=_tokens_that_read,
        docs="access/prove-its-you/#api-tokens",
        check=_no_token_reads,
    ),
    UpgradeNote(
        id="0.22.0-accepted-host-keys",
        version="0.22.0",
        title="Accept the SSH host keys of your machines",
        body=(
            "The browser terminal now sends a stored login only to a machine whose SSH "
            "host key somebody accepted, at the address it was accepted for. Keys "
            "accepted before now count for the address each machine has today. A key "
            "that was only observed is no longer enough. Whoever may change SSH host "
            "keys can accept it while connecting; others are refused until then."
        ),
        says=_machines_without_key,
        docs="features/device-access/#which-machine-a-login-goes-to",
        check=_no_machine_without_key,
    ),
    UpgradeNote(
        id="0.22.0-ssh-checks",
        version="0.22.0",
        title="Accept the host keys your SSH checks sign in to",
        body=(
            "An SSH check now sends its password or key only where somebody accepted the "
            "host key. Checks that signed in before go on wherever Danbyte had noted the "
            "key. The others don't sign in and show as degraded until a key is accepted, "
            "on the machine's page or that of the address."
        ),
        says=_checks_waiting,
        docs="monitoring/ssh-host-keys/#accepted-for-an-address",
        page="/monitoring/checks?sign_in=waiting",
        page_label="Show these checks",
        check=_no_checks_waiting,
    ),
    UpgradeNote(
        id="0.22.0-auth-time",
        version="0.22.0",
        title="Let people prove who they are with single sign-on",
        body=(
            "Reading a stored secret, accepting a host key and using a login of one's own "
            "now ask who is there. Somebody who signs in through OpenID Connect can only "
            "answer when the provider sends the auth_time claim. Entra ID leaves it out "
            "until you add it under Token configuration."
        ),
        says=_who_signs_in_with_sso,
        docs="access/prove-its-you/#identity-providers",
        check=_no_oidc,
    ),
    UpgradeNote(
        id="0.22.0-schedules-need-scan",
        version="0.22.0",
        title="Give scan to who sets up discovery schedules",
        body=(
            "Authorising a discovery profile or starting its schedule now takes the scan "
            "permission, as Run now does. Schedules that run already go on."
        ),
        docs="features/discovery-safety/#permissions",
        check=_no_schedules,
    ),
    UpgradeNote(
        id="0.22.0-changelog-detail",
        version="0.22.0",
        title="The change log no longer records every sync",
        body=(
            "Each read of a source used to be logged as an edit of its connection. "
            "From this version the change log holds what people change and what a sync "
            "changes on an object. To log every sync and poll as well, set Change log "
            "detail to Everything under Settings → Branding & identity. The entries "
            "from before stay until a superuser removes them."
        ),
        docs="features/change-log/#syncs-and-polls",
    ),
    UpgradeNote(
        id="0.22.0-nginx-library-csp",
        version="0.22.0",
        title="Let the browser read the device library",
        body=(
            "When the server can't reach the device library, Browse library can "
            "read it through your browser instead. The nginx "
            "Content-Security-Policy needs the library's host in connect-src; "
            "until then an offline server only offers the file upload. Not "
            "needed when the server has internet. Root runs this from the bundle "
            "of this release, never from the app directory."
        ),
        snippet=_NGINX_LIBRARY_CSP,
        docs="dcim/model-packs/#without-internet",
        platforms=("systemd",),
        check=_library_csp_allows_browser,
        host=True,
    ),
    UpgradeNote(
        id=PREFIX_CLEANUP_NOTE,
        version="0.19.2",
        title="Check whether the 0.19 upgrade deleted prefixes",
        body=(
            "The upgrade to 0.19.0 or 0.19.1 deleted every prefix whose CIDR was "
            "not an address (a space, a netmask such as /255.255.255.0, or other "
            "text), and every IP address in those prefixes. Its log said only: "
            "deleted N prefix(es) whose cidr is not an address. Most installs had "
            "none. If yours did, or the log is gone, compare the backup taken "
            "before that upgrade with this one; the command changes nothing. "
            "Protect that backup first: only the newest pre-upgrade backups are "
            "kept. To get the rows back, restore it (that loses what changed "
            "since) or re-create them from the listing."
        ),
        snippet=_PREFIX_LOSS,
        docs="getting-started/upgrading/#prefixes-the-019-upgrade-deleted",
    ),
    UpgradeNote(
        id="0.20.0-unit-sandbox",
        version="0.20.0",
        title="Let the sandboxed units write to your backup directory",
        body=(
            "The app units now run under systemd sandboxing drop-ins, which the "
            "upgrade placed. Where the host gives user units a mount namespace "
            "(Debian 13, for one), the web unit writes only to Danbyte's own "
            "folders, so testing a local backup target elsewhere fails with "
            "\"Read-only file system\". List such directories in .env and apply "
            "the drop-ins again. DANBYTE_UNIT_HARDENING=off removes them."
        ),
        snippet=_UNIT_PATHS,
        docs="getting-started/hardening/#systemd-sandboxing",
        platforms=("systemd",),
        check=_local_targets_covered,
    ),
    UpgradeNote(
        id="0.20.0-redis-password",
        version="0.20.0",
        title="Optional: give Redis a password",
        body=(
            "Redis takes no password on this install, so any account on the host "
            "can reach the cache, the job queue and the WebSocket layer. Danbyte "
            "can now send one (REDIS_PASSWORD, or a unix socket) to all of them. "
            "The upgrade changed nothing: set it in Redis and in .env, then "
            "restart Redis and every Danbyte unit together. A job running at "
            "that moment fails and can be re-queued; queued jobs are kept. Skip "
            "this on a host that runs nothing else."
        ),
        snippet=_REDIS_AUTH,
        docs="getting-started/hardening/#redis-authentication",
        check=_redis_auth_on,
    ),
    UpgradeNote(
        id="0.20.0-secret-orphans",
        version="0.20.0",
        title="Optional: remove secrets left by deleted credentials",
        body=(
            "Deleting a managed device or shared credential used to leave its "
            "password or key in the secret store, readable to anyone with the "
            "store's own access. Deletes now take the secret along. Secrets "
            "left by earlier deletes are still there: list them, then remove "
            "them. Nothing is removed without --delete, and nothing from Vault "
            "or Key Vault without --remote."
        ),
        snippet=_SECRET_CLEANUP,
        docs="monitoring/certificates/#removing-orphaned-secrets",
        check=_no_secret_orphans,
    ),
    UpgradeNote(
        id="0.20.0-nginx-maintenance-csp",
        version="0.20.0",
        title="Give the maintenance page its own CSP",
        body=(
            "Every page now carries a script policy with a fresh nonce from the "
            "frontend server; that needs no step (DANBYTE_CSP_MODE in .env "
            "steps it back). The maintenance page nginx shows while Danbyte "
            "restarts sends its own headers and so had no policy at all; it now "
            "allows no script, only its inline style. Root runs this from the "
            "bundle of this release, never from the app directory."
        ),
        snippet=_NGINX_MAINTENANCE_CSP,
        docs="getting-started/hardening/#content-security-policy",
        platforms=("systemd",),
        check=_maintenance_csp,
        host=True,
    ),
    UpgradeNote(
        id="0.20.0-nginx-rate-limits",
        version="0.20.0",
        title="Rate-limit sign-in at nginx",
        body=(
            "nginx now holds each client address to about one sign-in attempt a "
            "second (a burst of five), across login, the second factor and "
            "password reset, and limits the CSP report sink. A flood from one "
            "address no longer ties up the web workers. An office behind one "
            "NAT address shares the budget; behind another proxy, nginx needs "
            "real_ip so it sees the client. Root runs this from the bundle of "
            "this release, never from the app directory."
        ),
        snippet=_NGINX_RATE_LIMITS,
        docs="getting-started/hardening/#edge-rate-limits",
        platforms=("systemd",),
        check=_rate_limited,
        host=True,
    ),
    UpgradeNote(
        id="0.20.0-nginx-tls",
        version="0.20.0",
        title="Pin modern TLS in nginx",
        body=(
            "The nginx site now takes TLS 1.2 and 1.3 only, and on TLS 1.2 only "
            "forward-secret AEAD suites, instead of whatever the distro's "
            "nginx.conf offers. Browsers from the last eight years or so are "
            "unaffected; a very old client or script that only speaks TLS 1.0 "
            "or 1.1, or has no ECDHE, stops connecting. Root runs this from the "
            "bundle of this release, never from the app directory."
        ),
        snippet=_NGINX_TLS,
        docs="getting-started/hardening/#tls",
        platforms=("systemd",),
        check=_tls_pinned,
        host=True,
    ),
    UpgradeNote(
        id="0.20.0-outpost-discovery",
        version="0.20.0",
        title="Update the Outposts that should run discovery",
        body=(
            "A discovery profile can now run on an Outpost, for hosts the "
            "server cannot reach. That needs Outpost agent 0.10.0 or later: an "
            "older agent is handed no discovery work, and its hosts show "
            "\"Outpost cannot run it\" with the version it needs. Upload the new "
            "agent under Monitoring, Engines, Outpost versions and roll "
            "it out to those sites. Checks keep working on older agents. An "
            "Outpost installed before 0.10.0 runs as root and keeps nmap off "
            "(the Outposts list shows a root badge): on that host run sudo "
            "/opt/danbyte-outpost/danbyte-outpost migrate-service-user, or re-run "
            "the installer."
        ),
        docs="monitoring/outposts/#discovery-on-an-outpost",
        check=_outposts_run_discovery,
    ),
    UpgradeNote(
        id="0.20.0-nginx-vuln-csp",
        version="0.20.0",
        title="Let the browser sync vulnerability data",
        body=(
            "Browser mode for vulnerability data has the admin's browser fetch "
            "NVD, FIRST EPSS and OSV and hand the answers to Danbyte. The nginx "
            "Content-Security-Policy needs those hosts in connect-src; until "
            "then the sync page says the policy blocks them. Only needed for "
            "the Browser update source. Root runs this from the bundle of this "
            "release, never from the app directory."
        ),
        snippet=_NGINX_VULN_CSP,
        docs="features/vulnerabilities/#browser-mode",
        platforms=("systemd",),
        check=_vuln_csp_allows_browser_sync,
        host=True,
    ),
    UpgradeNote(
        id="0.20.0-nginx-wasm-csp",
        version="0.20.0",
        title="Let the 3D room decode compressed models",
        body=(
            "A 3D model packed with gltfpack -c (meshopt compression) is "
            "decoded in the browser by WebAssembly, as are Simplify and STEP or "
            "IGES uploads. The nginx Content-Security-Policy needs "
            "'wasm-unsafe-eval' in script-src, which lets WebAssembly compile "
            "and nothing else; until then such a model does not load. Root "
            "runs this from the bundle of this release, never from the app "
            "directory."
        ),
        snippet=_NGINX_WASM_CSP,
        docs="getting-started/hardening/#content-security-policy",
        platforms=("systemd",),
        check=_wasm_csp_allows_models,
        host=True,
    ),
    UpgradeNote(
        id="0.20.0-nginx-map-csp",
        version="0.20.0",
        title="Let the Site map load vector tiles",
        body=(
            "The vector basemap fetches its tiles in the browser and draws them "
            "in a web worker. The nginx Content-Security-Policy needs the tile "
            "host in connect-src and worker-src 'self' blob:. Until then an "
            "install set to vector tiles falls back to the raster ones. Root "
            "runs this from the bundle of this release, never from the app "
            "directory."
        ),
        snippet=_NGINX_MAP_CSP,
        docs="features/site-map/#vector-basemap-and-label-language",
        platforms=("systemd",),
        check=_map_csp_allows_vector,
        host=True,
    ),
    UpgradeNote(
        id="0.19.0-nginx-assets",
        version="0.19.0",
        title="Let nginx serve the frontend's build files",
        body=(
            "nginx now serves the hashed files under /assets/ from disk, cached "
            "for a year, with the compressed copies the build writes. Until "
            "the site is re-rendered they still come from the frontend server, "
            "revalidated on every page load. Root runs this from the bundle "
            "of this release, never from the app directory."
        ),
        docs="getting-started/upgrading/#after-an-upgrade",
        platforms=("systemd",),
        check=_host_files_applied,
        host=True,
    ),
    UpgradeNote(
        id="0.17.0-host-files",
        version="0.17.0",
        title="Apply this release's nginx, logrotate and certificate-unit files",
        body=(
            "They come with the release and need root. install.sh applies them "
            "after its upgrade; an upgrade from the app cannot, and this host "
            "has not had this release's files yet. The nginx site is replaced "
            "only while it is still what Danbyte rendered. Root runs them from "
            "the bundle of this release, on a git install too, and never from "
            "the app directory: the service account owns it."
        ),
        docs="getting-started/upgrading/#after-an-upgrade",
        platforms=("systemd",),
        check=_host_files_applied,
        host=True,
    ),
    UpgradeNote(
        id="0.17.0-tls-unit-root-script",
        version="0.17.0",
        title="Let the certificate unit run a script root owns",
        body=(
            "The root unit that puts a dropped certificate in front of nginx ran "
            "its script from the Danbyte directory, which the service account "
            "owns - so that account could have changed what root runs. It now "
            "runs a copy in /usr/local/libexec/danbyte/ and answers outside "
            "the Danbyte directory. The installer's root steps install it, "
            "from the bundle."
        ),
        snippet=_TLS_UNIT,
        docs="getting-started/upgrading/#after-an-upgrade",
        platforms=("systemd",),
        check=_tls_unit_runs_root_owned_script,
        host=True,
    ),
    UpgradeNote(
        id="0.17.0-wildcard-access",
        version="0.17.0",
        title="Name an administrator, then delete the grant that kept access",
        body=(
            "All object types no longer covers users, groups and permissions, "
            "so only the Administrator group and grants that name those types "
            "manage access. This install had no other account that could "
            "manage users, so the upgrade gave the accounts that did grants "
            f"of their own, named \"{KEPT_ACCESS_GRANT}\" (one per set of "
            "verbs). Put your administrators in the Administrator group, then "
            "delete those grants. Locked out? "
            "Create an administrator on the server."
        ),
        snippet="scripts/danbyte-admin users create",
        docs="features/permissions/#all-object-types-leaves-out-access-management",
        check=_no_kept_access_grant,
    ),
    UpgradeNote(
        id="0.16.13-nginx-temp-size",
        version="0.16.13",
        title="Fix the backup temp-file size in nginx",
        body=(
            "0.16.12 wrote the backup block's temp-file size as 10g, which "
            "nginx does not accept, so nginx -t failed after the change. The "
            "same size in megabytes works."
        ),
        snippet=_NGINX_TEMP_SIZE,
        docs="getting-started/backup-restore/",
        platforms=("systemd",),
        check=_temp_size_valid,
        host=True,
    ),
    UpgradeNote(
        id="0.16.13-nginx-media-proto",
        version="0.16.13",
        title="Pass the HTTPS scheme on /media/ and /static/",
        body=(
            "A config from make proxy-install sent /media/ to Danbyte without "
            "saying the request came in over HTTPS, so Danbyte redirected it "
            "to itself and no document or image loaded."
        ),
        snippet=_NGINX_PROTO,
        docs="getting-started/upgrading/",
        platforms=("systemd",),
        check=_proxied_blocks_forward_proto,
        host=True,
    ),
    UpgradeNote(
        id="0.16.12-logrotate",
        version="0.16.12",
        title="Install the logrotate config for /var/log/danbyte",
        body=(
            "danbyte.log is written by every web and background process, and "
            "the handler that rotated it was not safe across processes: lines "
            "were lost to rotated files. With the shipped logrotate config the "
            "processes just append, rotation happens outside them, and the "
            "gunicorn access and error logs appear next to danbyte.log."
        ),
        snippet=_LOGROTATE,
        docs="getting-started/upgrading/",
        platforms=("systemd",),
        check=_logrotate_installed,
        host=True,
    ),
    UpgradeNote(
        id="0.16.12-nginx-backups-buffer",
        version="0.16.12",
        title="Let nginx buffer backup uploads and downloads",
        body=(
            "Only for a /api/backups/ block added before 0.16.12, which has "
            "proxy_request_buffering off: an upload streamed to Danbyte at the "
            "browser's speed, and the web worker was stopped after a minute, so "
            "any archive that took longer to upload failed with a 500. With "
            "buffering on, nginx takes the whole file first. It needs free "
            "space for one archive in its temporary directory."
        ),
        snippet=_NGINX_BACKUPS_BUFFER,
        docs="getting-started/backup-restore/",
        platforms=("systemd",),
        check=_backups_buffered,
        host=True,
    ),
    UpgradeNote(
        id="0.16.12-nginx-media",
        version="0.16.12",
        title="Send /media/ through Danbyte instead of serving it from disk",
        body=(
            "Uploaded documents, image attachments and floor plans are now "
            "served only to users who can view their object. An nginx config "
            "rendered before this release serves the folder straight from disk; "
            "the upgrade already closed the private folders to it, so until you "
            "change the block those files answer 403 rather than leaking - and "
            "images on object pages stay broken."
        ),
        snippet=_NGINX_MEDIA,
        docs="getting-started/upgrading/",
        platforms=("systemd",),
        check=_media_proxied,
        host=True,
    ),
    UpgradeNote(
        id="0.16.0-tls-unit",
        version="0.16.0",
        title="Install the site-certificate apply unit",
        body=(
            "Settings → Updates → Site certificate drops a certificate pair "
            "in a folder Danbyte owns; a root systemd path unit puts it in "
            "front of nginx. Fresh installs get the unit from the installer; "
            "an upgraded host gets it from the installer's root steps, run "
            "from the bundle."
        ),
        snippet=_TLS_UNIT,
        docs="monitoring/certificates/#the-sites-own-certificate",
        platforms=("systemd",),
        check=_tls_unit_installed,
        host=True,
    ),
    UpgradeNote(
        id="0.16.0-nginx-acme",
        version="0.16.0",
        title="Hand ACME challenges to Danbyte in nginx",
        body=(
            "Getting the site's own certificate from Let's Encrypt over HTTP-01 "
            "needs /.well-known/acme-challenge/ proxied to Danbyte on port 80. "
            "The installer's templates carry it; a hand-managed config does not. "
            "Skip this if you will not use HTTP-01."
        ),
        snippet=_NGINX_ACME,
        docs="monitoring/certificates/#the-sites-own-certificate",
        platforms=("systemd",),
        check=_acme_proxied,
        host=True,
    ),
    UpgradeNote(
        id="0.16.0-nginx-backups",
        version="0.16.0",
        title="Add the backup upload location to nginx",
        body=(
            "Backup archives stream through /api/backups/ and can be several "
            "gigabytes. The installer's nginx templates carry the location; a "
            "hand-managed config does not, and uploads over the default body "
            "limit fail. Add this block before the existing /api/ location."
        ),
        snippet=_NGINX_BACKUPS,
        docs="getting-started/backup-restore/#reverse-proxy",
        platforms=("systemd",),
        check=_backups_location,
        host=True,
    ),
)


def _done(note: UpgradeNote) -> bool:
    if note.check is None:
        return False
    try:
        return bool(note.check())
    except Exception:  # noqa: BLE001 - a broken check must not hide the note
        return False


def _reached(note: UpgradeNote, version: str) -> bool:
    """Has ``version`` got to the note's release? Pre-releases count as the
    release they lead to, so a 0.17.0 note applies on 0.17.0-dev1 too."""
    return not is_newer(release_core(note.version), release_core(version))


def applicable(version: str | None = None, platform: str | None = None) -> list[UpgradeNote]:
    """Notes that apply to this install: not newer than the running
    version, for this platform, and not already satisfied."""
    version = version or system_version()["version"]
    platform = platform or deployment_method()
    return [
        n for n in NOTES
        if _reached(n, version) and platform in n.platforms and not _done(n)
    ]


def ids_up_to(version: str) -> list[str]:
    """Every note id a fresh install at ``version`` starts with as done."""
    return [n.id for n in NOTES if _reached(n, version)]


def pending(dep, version: str | None = None, platform: str | None = None) -> list[UpgradeNote]:
    done = set(dep.upgrade_notes_done or [])
    return [n for n in applicable(version, platform) if n.id not in done]


# The card that stands for every pending root step (``payload``).
HOST_STEPS_ID = "host-steps"


def acknowledge(dep, ids: list[str] | None = None) -> list[str]:
    """Mark notes done; ``None`` means every pending one. Unknown ids are
    ignored; ``HOST_STEPS_ID`` means every pending root step. Returns the ids
    that were added."""
    known = {n.id for n in NOTES}
    if ids is not None and HOST_STEPS_ID in ids:
        ids = [i for i in ids if i != HOST_STEPS_ID] + [n.id for n in pending(dep) if n.host]
    wanted = [n.id for n in pending(dep)] if ids is None else [i for i in ids if i in known]
    current = list(dep.upgrade_notes_done or [])
    added = [i for i in wanted if i not in current]
    if added:
        dep.upgrade_notes_done = current + added
        dep.save(update_fields=["upgrade_notes_done", "updated_at"])
    return added


def _host_card(notes: list[UpgradeNote]) -> dict:
    """Every pending root step as one card. They all end in the same command,
    so it shows once, with the steps it covers as ``parts`` - each with its
    by-hand form, for a host that would rather not run it."""
    return {
        "id": HOST_STEPS_ID,
        "version": notes[0].version,
        "title": "Run this release's root steps",
        "body": (
            "These need root, so an upgrade from the app cannot run them. One "
            "command applies them all from this release's bundle. An upgrade "
            "from the app deletes its bundle, so fetch it again as root."
        ),
        "snippet": host_sync_command(),
        "docs": "getting-started/upgrading/#after-an-upgrade",
        "platforms": ["systemd"],
        "parts": [n.as_dict(by_hand=True) for n in notes],
    }


def payload(dep) -> dict:
    notes = pending(dep)
    host = [n for n in notes if n.host]
    cards = ([_host_card(host)] if host else []) + [n.as_dict() for n in notes if not n.host]
    return {
        "version": system_version()["version"],
        "deployment": deployment_method(),
        "pending": cards,
        "done": list(dep.upgrade_notes_done or []),
    }
