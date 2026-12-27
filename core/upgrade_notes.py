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

    # An upgrade from the app deletes its bundle when it is done, so the
    # installer of the website fetches it again and checks its SHA-256. In
    # /root, so nobody else can change what root runs, and removed afterwards.
    v = __version__
    return (
        f"curl -fsSL https://danbyte.net/install.sh | sudo DANBYTE_VERSION={v} \\\n"
        f"  sh -c 'cd /root && bash -s -- --host-only && rm -rf danbyte-install-{v}'"
    )


def host_sync_offline() -> str:
    """The same without internet access. Beside the command and not in it: the
    command is there to be copied as it is."""
    from danbyte import __version__

    return (f"Without internet access, copy danbyte-{__version__}-linux-x86_64.tar.gz to the "
            "server, unpack it and run sudo ./install.sh --host-only in its folder.")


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
    "scripts/danbyte-harden",
    "deploy/harden/ports.json",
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


def _scheduled_drift_targets() -> list:
    """The targets the schedule starts. Before 0.22 it started every one, so
    the upgrade kept them on where it was in use."""
    from integrations.dispatch_drift import drift_targets

    from .models import DeploymentSettings

    if not DeploymentSettings.load().config_drift_enabled:
        return []
    return [{"page": f"/automation-targets/{t.pk}", "label": f"{t.name} ({t.tenant.name})"}
            for t in drift_targets()]


def _old_signature_targets() -> list:
    """The webhook targets that still take a result signed without its run."""
    from integrations.models import AutomationTarget

    return [{"page": f"/automation-targets/{t.pk}", "label": f"{t.name} ({t.tenant.name})"}
            for t in AutomationTarget.objects.filter(accept_old_signature=True)
            .select_related("tenant").order_by("tenant__name", "name")]


def _agreements_that_change() -> list:
    from monitoring.sla_stale import differing

    return differing()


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
    return f"{n} check{'' if n == 1 else 's'} can't sign in now."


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
    return f"{n} user{' signs' if n == 1 else 's sign'} in with OpenID Connect."


def _no_schedules() -> bool:
    from discovery.models import InventoryProfile

    return not InventoryProfile.objects.filter(interval_hours__gt=0).exists()


def _no_token_reads() -> bool:
    return not _reading_tokens().exists()


def _tokens_that_read() -> str:
    rows = list(_reading_tokens()[:21])
    said = [f"{t.name} ({t.user.get_username()}, {t.tenant.name})" for t in rows[:20]]
    return "On for: " + ", ".join(said) + (" and more." if len(rows) > 20 else ".")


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

    return not DeploymentSettings.load().terminal_on or not any(
        rows.exists() for rows in _without_key())


def _machines_without_key() -> str:
    n = sum(rows.count() for rows in _without_key())
    return f"{n} host{' has' if n == 1 else 's have'} an SSH login but no accepted host key."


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
        said.append(f"Everyone still sees times in {dep.display_timezone or 'UTC'}, "
                    "because this time zone was set before the upgrade.")
    tenants = list(TenantSettings.objects.filter(override_datetime=True, one_timezone=True)
                   .select_related("tenant").order_by("tenant__name")[:5])
    if tenants:
        said.append("Tenants with one time zone for everyone: " + ", ".join(
            f"{t.tenant.name} ({t.display_timezone or 'UTC'})" for t in tenants) + ".")
    return " ".join(said) or "No time zone was set before, so each user now sees their own."


#: The root-owned copy of scripts/danbyte-harden, the list of ports it opens,
#: and its answers, which are there only on a hardened server.
HARDEN_COMMAND = "/usr/local/libexec/danbyte/danbyte-harden"
HARDEN_PORTS = "/usr/local/libexec/danbyte/harden-ports.json"
HARDEN_ANSWERS = "/etc/danbyte/harden.json"


def _harden_installed() -> bool:
    from pathlib import Path

    return Path(HARDEN_COMMAND).exists()


def harden_answered() -> bool:
    """danbyte-harden ran on this server and wasn't taken back."""
    from pathlib import Path

    try:
        return Path(HARDEN_ANSWERS).is_file()
    except OSError:
        return False


def _release_ports() -> list[dict]:
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    try:
        return json.loads((root / "deploy/harden/ports.json").read_text())["ports"]
    except (OSError, ValueError, KeyError):
        return []


def _closed_ports() -> list[dict]:
    """Ports this release needs that a hardened server's firewall doesn't
    know yet: an upgrade from the web app has no root to open them."""
    import json
    from pathlib import Path

    if not harden_answered():
        return []
    try:
        known = {(p["port"], p["protocol"]) for p in json.loads(Path(HARDEN_PORTS).read_text())["ports"]}
    except (OSError, ValueError, KeyError, TypeError):
        known = set()
    return [p for p in _release_ports() if (p["port"], p["protocol"]) not in known]


def _which_closed_ports() -> str:
    return "Closed now: " + ", ".join(
        f"{p['port']}/{p['protocol']} ({p['name']})" for p in _closed_ports()) + "."


def _newest_port() -> str:
    """The release that last added a port. It is in the note's id and version,
    so the next port is a new step, also for who did the last one."""
    return max((p["since"] for p in _release_ports()),
               key=lambda v: [int(n) for n in v.split(".")], default="0.1.0")


NOTES: tuple[UpgradeNote, ...] = (
    UpgradeNote(
        id=f"{_newest_port()}-harden-ports",
        version=_newest_port(),
        title="Open the new ports in the firewall",
        body=(
            "This server is hardened, and this release uses ports that its firewall "
            "keeps closed. The command shows them and asks before it opens them."
        ),
        snippet="sudo danbyte-harden update",
        docs="getting-started/hardening/#firewall",
        platforms=("systemd",),
        check=lambda: not _closed_ports(),
        says=_which_closed_ports,
    ),
    UpgradeNote(
        id="0.22.0-harden-command",
        version="0.22.0",
        title="Get the command that hardens this server",
        body=(
            "Only needed if you want Danbyte to set up a firewall, fail2ban and SSH on "
            "this server. After this step, run sudo danbyte-harden."
        ),
        docs="getting-started/hardening/#firewall",
        platforms=("systemd",),
        check=_harden_installed,
        host=True,
    ),
    UpgradeNote(
        id="0.22.0-switched-off-lost",
        version="0.22.0",
        title="Users who may have lost access to a tenant",
        body=(
            "Before 0.22, a permission that was turned off still gave access to its "
            "tenants in some cases. This is fixed. The users below had access to a "
            "tenant only because of this. If a user still needs it, turn the "
            "permission on again or add the tenant to the user."
        ),
        docs="features/permissions/#which-tenants",
        check=lambda: not _lost_a_tenant(),
        links=lambda: _named(_lost_a_tenant()),
    ),
    UpgradeNote(
        id="0.22.0-switched-off-kept",
        version="0.22.0",
        title="Check the tenants of these users",
        body=(
            "These users have a tenant in their profile, but all their permissions "
            "there are turned off. Danbyte does not know if someone added the tenant "
            "on purpose, so nothing was removed. Remove the tenant if the user should "
            "not have it."
        ),
        docs="features/permissions/#which-tenants",
        check=lambda: not _kept_a_tenant(),
        links=lambda: _named(_kept_a_tenant()),
    ),
    UpgradeNote(
        id="0.22.0-drift-targets",
        version="0.22.0",
        title="Look at what the scheduled drift check starts",
        body=(
            "Config drift on a schedule starts automation targets for all devices of "
            "their tenant. Until now it started every enabled target, also one whose job "
            "writes configuration. Now a target must say that it is for this, and the ones "
            "below were kept on. Open each and see what its job does. If it can change a "
            "device, turn off Use for scheduled drift checks."
        ),
        docs="features/iac-runner/#scheduled-drift-checks",
        check=lambda: not _scheduled_drift_targets(),
        links=_scheduled_drift_targets,
    ),
    UpgradeNote(
        id="0.22.0-down-for-long",
        version="0.22.0",
        title="Check the SLAs with hosts that were down for long",
        body=(
            "A host that is down for long now counts as down in every SLA. Before, it "
            "counted as not measured after 10 failed checks, so the SLA looked better "
            "than it was. Each SLA changes with its next period, and a rolling one has "
            "changed already. Closed periods stay as they are. These SLAs get another "
            "figure. To keep the old rule for a contract that says so, edit the SLA and "
            "set Down for long counts as to Not measured."
        ),
        docs="features/sla/rules/#counting-rules",
        check=lambda: not _agreements_that_change(),
        links=_agreements_that_change,
    ),
    UpgradeNote(
        id="0.22.0-own-timezone",
        version="0.22.0",
        title="Check the time zone",
        body=(
            "Each user now sees times in the time zone of their computer. To show one "
            "time zone to everyone, go to Settings → General → Date & time, for all "
            "tenants or for one."
        ),
        says=_whose_timezone,
        docs="getting-started/upgrade-notes/#time-zones-022",
    ),
    UpgradeNote(
        id="0.22.0-planned-secrets",
        version="0.22.0",
        title="Check passwords and keys in planned changes",
        body=(
            "Some planned changes contained a password or key, for example a Wi-Fi or "
            "IPsec pre-shared key. Users who could open the plan may have seen it. The "
            "upgrade removed these from the plans and the change log, but not from old "
            "assistant chats. Change the password or key if the wrong user saw it."
        ),
        docs="getting-started/upgrade-notes/#keys-in-planned-changes-022",
        check=_no_plan_secrets_cleaned,
    ),
    UpgradeNote(
        id="0.22.0-tokens-and-secrets",
        version="0.22.0",
        title="Check which API tokens can read saved passwords",
        body=(
            "An API token can now read a saved password or key only if this is turned "
            "on for the token. The same goes for accepting SSH host keys and moving "
            "saved logins. The upgrade turned it on for tokens that may have read one "
            "in the last 90 days, so your tools keep working. Users change their own "
            "tokens under Preferences → API tokens. To forbid it for all tokens, go to "
            "Settings → Security → API tokens and saved passwords."
        ),
        says=_tokens_that_read,
        docs="access/prove-its-you/#api-tokens",
        check=_no_token_reads,
    ),
    UpgradeNote(
        id="0.22.0-accepted-host-keys",
        version="0.22.0",
        title="Accept the SSH host keys of your devices and VMs",
        body=(
            "The SSH terminal now uses a saved login only if someone accepted the SSH "
            "host key of the device or VM, for its current address. Keys you accepted "
            "before still count. Users who can change SSH host keys can accept a key "
            "when they connect. Other users can't connect until then."
        ),
        says=_machines_without_key,
        docs="features/device-access/#which-machine-a-login-goes-to",
        check=_no_machine_without_key,
    ),
    UpgradeNote(
        id="0.22.0-ssh-checks",
        version="0.22.0",
        title="Accept the SSH host keys for your SSH checks",
        body=(
            "An SSH check now signs in only if the host key is accepted. Checks that "
            "signed in before keep working if Danbyte already knew the key. The other "
            "checks do not sign in and show Degraded until you accept the key on the "
            "page of the device, VM or IP address."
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
        title="Send auth_time from your identity provider",
        body=(
            "Danbyte now asks users to sign in again before they see a saved password, "
            "accept a host key or use a personal login. With OpenID Connect this works "
            "only if the identity provider sends the auth_time claim. In Entra ID, add "
            "it under Token configuration."
        ),
        says=_who_signs_in_with_sso,
        docs="access/prove-its-you/#identity-providers",
        check=_no_oidc,
    ),
    UpgradeNote(
        id="0.22.0-schedules-need-scan",
        version="0.22.0",
        title="Give the scan permission to users who plan discovery",
        body=(
            "To authorize a discovery profile or start its schedule, a user now needs "
            "the scan permission. Schedules that already run keep running."
        ),
        docs="features/discovery-safety/#permissions",
        check=_no_schedules,
    ),
    UpgradeNote(
        id="0.22.0-changelog-detail",
        version="0.22.0",
        title="The change log no longer saves every sync",
        body=(
            "Before 0.22, every sync was saved in the change log. Now it has only what "
            "users change and what a sync changes on an object. To save every sync "
            "again, go to Settings → Backups & retention → Retention → Change log and choose "
            "Changes and all syncs. A superuser can delete the old entries there."
        ),
        docs="features/change-log/#syncs-and-polls",
    ),
    UpgradeNote(
        id="0.22.0-nginx-library-csp",
        version="0.22.0",
        title="Allow the browser to open the device library",
        body=(
            "Only needed if the Danbyte server has no internet access. Browse library "
            "then uses your browser instead, and nginx must allow the host of the "
            "library in connect-src. Until then you can only upload files."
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
        title="Check if the upgrade to 0.19 deleted prefixes",
        body=(
            "The upgrade to 0.19.0 or 0.19.1 deleted every prefix with an invalid "
            "CIDR, for example with a space or with /255.255.255.0, and all IP "
            "addresses in it. Most installations had none. To check, compare the "
            "backup from before that upgrade with the current data. The command below "
            "changes nothing. First protect that backup, because Danbyte deletes old "
            "upgrade backups. To get the data back, add the prefixes from the list "
            "again, or restore the backup. A restore loses all changes made since "
            "then."
        ),
        snippet=_PREFIX_LOSS,
        docs="getting-started/upgrade-notes/#prefixes-the-019-upgrade-deleted",
    ),
    UpgradeNote(
        id="0.20.0-unit-sandbox",
        version="0.20.0",
        title="Allow Danbyte to write to your backup folder",
        body=(
            "The Danbyte services can now write only to their own folders. On some "
            "systems, such as Debian 13, the test of a local backup target in another "
            "folder fails with \"Read-only file system\". Add the folder to .env and run "
            "the commands below. DANBYTE_UNIT_HARDENING=off turns the limit off."
        ),
        snippet=_UNIT_PATHS,
        docs="getting-started/hardening/#systemd-sandboxing",
        platforms=("systemd",),
        check=_local_targets_covered,
    ),
    UpgradeNote(
        id="0.20.0-redis-password",
        version="0.20.0",
        title="Optional: set a password for Redis",
        body=(
            "Every account on this server can read the cache and the job queue in "
            "Redis. A password stops that. You don't need it if nothing else runs on "
            "this server. Set the same password in Redis and in .env, then restart "
            "both. A job that runs at that moment fails. Jobs that wait are kept."
        ),
        snippet=_REDIS_AUTH,
        docs="getting-started/hardening/#redis-authentication",
        check=_redis_auth_on,
    ),
    UpgradeNote(
        id="0.20.0-secret-orphans",
        version="0.20.0",
        title="Optional: delete passwords of deleted logins",
        body=(
            "Before 0.20, deleting a login left its password or key in the secret "
            "store. The first command lists these. Add --delete to delete them, and "
            "--remote to also delete them in Vault or Key Vault."
        ),
        snippet=_SECRET_CLEANUP,
        docs="access/secret-store/#removing-orphaned-secrets",
        check=_no_secret_orphans,
    ),
    UpgradeNote(
        id="0.20.0-nginx-maintenance-csp",
        version="0.20.0",
        title="Protect the maintenance page",
        body=(
            "Adds a Content-Security-Policy to the page that nginx shows while Danbyte "
            "restarts."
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
        title="Limit sign-in attempts in nginx",
        body=(
            "nginx then allows about one sign-in attempt per second from each IP "
            "address, with a burst of 5. Users behind one NAT address share this "
            "limit. If nginx is behind another proxy, set real_ip first."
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
        title="Allow only TLS 1.2 and 1.3 in nginx",
        body=(
            "Browsers from the last eight years work. Very old clients and scripts "
            "that need TLS 1.0 or 1.1 can no longer connect."
        ),
        snippet=_NGINX_TLS,
        docs="getting-started/hardening/",
        platforms=("systemd",),
        check=_tls_pinned,
        host=True,
    ),
    UpgradeNote(
        id="0.20.0-outpost-discovery",
        version="0.20.0",
        title="Update Outposts that should run discovery",
        body=(
            "A discovery profile can now run on an Outpost with agent 0.10.0 or later. "
            "Upload the new agent under Monitoring → Engines → Outpost versions and "
            "install it on those Outposts. Checks keep working on older agents. An "
            "Outpost that was installed before 0.10.0 runs as root and does not use "
            "nmap. On that server, run sudo /opt/danbyte-outpost/danbyte-outpost "
            "migrate-service-user, or run the installer again."
        ),
        docs="features/discovery-outposts/",
        check=_outposts_run_discovery,
    ),
    UpgradeNote(
        id="0.20.0-nginx-vuln-csp",
        version="0.20.0",
        title="Allow the browser to download vulnerability data",
        body=(
            "Only needed if the source of the vulnerability data is Browser. nginx "
            "must allow the hosts of NVD, EPSS and OSV in connect-src."
        ),
        snippet=_NGINX_VULN_CSP,
        docs="features/vulnerabilities/data/#browser-mode",
        platforms=("systemd",),
        check=_vuln_csp_allows_browser_sync,
        host=True,
    ),
    UpgradeNote(
        id="0.20.0-nginx-wasm-csp",
        version="0.20.0",
        title="Allow compressed 3D models",
        body=(
            "The browser needs WebAssembly to open compressed 3D models and STEP or "
            "IGES files. nginx must allow 'wasm-unsafe-eval' in script-src. Until then "
            "these models do not load."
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
        title="Allow vector tiles on the site map",
        body=(
            "nginx must allow the host of the tiles in connect-src, and worker-src "
            "'self' blob:. Until then the site map shows raster tiles."
        ),
        snippet=_NGINX_MAP_CSP,
        docs="features/site-map/tiles/#vector-basemap-and-label-language",
        platforms=("systemd",),
        check=_map_csp_allows_vector,
        host=True,
    ),
    UpgradeNote(
        id="0.19.0-nginx-assets",
        version="0.19.0",
        title="Let nginx send the files of the web app",
        body=(
            "Pages then load faster, because nginx sends these files itself and the "
            "browser keeps them for a year."
        ),
        docs="getting-started/upgrading/#after-an-upgrade",
        platforms=("systemd",),
        check=_host_files_applied,
        host=True,
    ),
    UpgradeNote(
        id="0.17.0-host-files",
        version="0.17.0",
        title="Update the nginx, logrotate and certificate files of this server",
        body=(
            "An upgrade from the web app can't change files that belong to root. If you "
            "changed the nginx site yourself, it is not replaced. Run the commands from "
            "the release bundle, never from the app directory, because the Danbyte "
            "account can change the files there."
        ),
        docs="getting-started/upgrading/#after-an-upgrade",
        platforms=("systemd",),
        check=_host_files_applied,
        host=True,
    ),
    UpgradeNote(
        id="0.17.0-tls-unit-root-script",
        version="0.17.0",
        title="Update the certificate service",
        body=(
            "The service that installs certificates runs as root, but its script was "
            "in a folder that the Danbyte account can change. The script is now in "
            "/usr/local/libexec/danbyte/, which only root can change."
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
        title="Choose your administrators",
        body=(
            "\"All object types\" no longer includes users, groups and permissions. No "
            "other account could manage users, so the upgrade created permissions "
            f"named \"{KEPT_ACCESS_GRANT}\" to keep the access. Add your administrators "
            "to the Administrator group and then delete these permissions. If you "
            "can't sign in, create an administrator on the server."
        ),
        snippet="scripts/danbyte-admin users create",
        docs="features/permissions/#permissions",
        check=_no_kept_access_grant,
    ),
    UpgradeNote(
        id="0.16.13-nginx-temp-size",
        version="0.16.13",
        title="Correct the size of backup files in nginx",
        body=(
            "0.16.12 wrote the size as 10g. nginx does not accept that, so nginx -t "
            "fails. 10240m is the same size."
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
        title="Fix images and documents that do not load",
        body=(
            "Only for nginx sites made with make proxy-install. nginx did not tell "
            "Danbyte that the request used HTTPS, so documents and images did not "
            "load."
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
        title="Install logrotate for the Danbyte logs",
        body=(
            "Before 0.16.12, lines could get lost when a log file was rotated. "
            "logrotate now does this. The gunicorn logs are then in the same folder as "
            "danbyte.log."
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
        title="Fix uploads of large backups",
        body=(
            "Only if you added the /api/backups/ block before 0.16.12. Uploads that "
            "took longer than a minute failed. nginx now receives the whole file "
            "first. It needs free disk space for one backup."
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
        title="Protect uploaded files",
        body=(
            "Uploaded documents, images and floor plans are now shown only to users "
            "who can see the object. Change the /media/ block in nginx. Until then "
            "these files do not load."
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
        title="Install the certificate service",
        body=(
            "Needed to change the certificate of this website under Settings → Network "
            "→ Site certificate. New installations already have it."
        ),
        snippet=_TLS_UNIT,
        docs="monitoring/certificates/site/",
        platforms=("systemd",),
        check=_tls_unit_installed,
        host=True,
    ),
    UpgradeNote(
        id="0.16.0-nginx-acme",
        version="0.16.0",
        title="Allow Let's Encrypt in nginx",
        body=(
            "Only needed if you want a certificate from Let's Encrypt with HTTP-01. "
            "nginx must send /.well-known/acme-challenge/ on port 80 to Danbyte."
        ),
        snippet=_NGINX_ACME,
        docs="monitoring/certificates/site/",
        platforms=("systemd",),
        check=_acme_proxied,
        host=True,
    ),
    UpgradeNote(
        id="0.16.0-nginx-backups",
        version="0.16.0",
        title="Allow large backup uploads in nginx",
        body=(
            "Only needed if you manage the nginx site yourself. Add this block above "
            "the /api/ block. Without it, uploads of large backups fail."
        ),
        snippet=_NGINX_BACKUPS,
        docs="getting-started/backup-restore/#reverse-proxy",
        platforms=("systemd",),
        check=_backups_location,
        host=True,
    ),
    UpgradeNote(
        id="0.23.0-old-signature",
        version="0.23.0",
        title="Change the webhook runners that report back",
        body=(
            "A webhook runner now signs its result together with the id of the run, so "
            "that a result counts for one run only. The targets below still accept the "
            "old signature, so nothing stops now. Change the runner of each one, then "
            "edit the target and turn off Accept the old signature. If a runner never "
            "reports back, turn it off right away."
        ),
        docs="features/automation-targets/#new-signature",
        check=lambda: not _old_signature_targets(),
        links=_old_signature_targets,
    ),
)


def _host_synced() -> bool:
    """Whether root ran the host steps of the release that runs and nginx took
    them. nginx's file is often for root alone, so a check that reads it can't
    see that; the stamp says it. An edited site is left to the note's own check."""
    import json
    from pathlib import Path

    try:
        stamp = json.loads(Path(HOST_SYNC_STAMP).read_text())
    except (OSError, ValueError):
        return False
    return _host_files_applied() and stamp.get("nginx") in ("current", "re-rendered", "fresh")


def _done(note: UpgradeNote) -> bool:
    if note.host and _host_synced():
        return True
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
        "title": "Update this server as root",
        "body": (
            "An upgrade from the web app can't do these steps, because they need "
            "root. Run this command on the server, as a user who can use sudo. "
            "It downloads the release again and does all of them. Never run "
            "install.sh from the app directory, because the Danbyte account can "
            f"change the files there. {host_sync_offline()}"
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
