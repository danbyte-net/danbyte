"""Django settings for the danbyte project."""
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent

# True while the Django test runner is executing. The test DB runs migrations
# with DEBUG off, so guards that fail-closed on missing prod config (the
# monitoring secrets key below) would otherwise abort the suite; tests get a
# fixed key instead of forcing every developer/CI to configure one.
TESTING = "test" in sys.argv

_DEV_SECRET_KEY = "dev-key-change-in-prod"
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", _DEV_SECRET_KEY)
# Default-closed: production must not accidentally run in debug (tracebacks leak
# source/settings, ALLOWED_HOSTS is bypassed). Dev sets DEBUG=True explicitly
# (see .env / .env.example).
DEBUG = os.getenv("DEBUG", "False") == "True"

# Fail closed: never run the public dev key outside DEBUG. Session cookies,
# invite/reset tokens, and the derived monitoring encryption key all hang off
# SECRET_KEY, so a default key in prod means forgeable sessions.
if not DEBUG and SECRET_KEY == _DEV_SECRET_KEY:
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured(
        "DJANGO_SECRET_KEY must be set to a unique value when DEBUG is off."
    )

ALLOWED_HOSTS = os.getenv(
    "ALLOWED_HOSTS",
    # In DEBUG, allow loopback + every RFC1918 host on the LAN (phones / other
    # boxes hitting the dev server). The `*` wildcard is dev-only - production
    # must set ALLOWED_HOSTS explicitly so it can't accept arbitrary Host headers.
    "localhost,127.0.0.1,*" if DEBUG else "localhost,127.0.0.1",
).split(",")

INSTALLED_APPS = [
    # NOTE: `daphne` + `channels` are intentionally NOT enabled here. Putting
    # daphne first makes `runserver` serve everything over ASGI, which routes all
    # sync Django/ORM work through asgiref's single thread-sensitive executor - a
    # single slow/blocked request then wedges *all* HTTP (the dev server hung
    # repeatedly). The WebSocket presence layer (danbyte/asgi.py, the
    # PresenceConsumer, CHANNEL_LAYERS) stays in the tree but must run as a
    # SEPARATE daphne process for `/ws/` (behind nginx), with WSGI/gunicorn still
    # serving HTTP - not by replacing runserver. Until that split exists, presence
    # uses its polling fallback (usePresence degrades automatically). See P4 notes.
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Third-party
    "rest_framework",
    "drf_spectacular",
    "drf_spectacular_sidecar",  # local Swagger UI / ReDoc assets (airgapped-safe)
    "django_filters",
    "corsheaders",
    # Before django_rq: its rqworker-pool command takes django-rq's place.
    "jobs.apps.JobsConfig",
    "django_rq",
    "taggit",
    # Local apps
    "core.apps.CoreConfig",
    "api.apps.ApiConfig",
    "customization.apps.CustomizationConfig",
    "compliance.apps.ComplianceConfig",
    "audit.apps.AuditConfig",
    "auth_api.apps.AuthApiConfig",
    "integrations.apps.IntegrationsConfig",
    "zabbix.apps.ZabbixConfig",
    "oxidized.apps.OxidizedConfig",
    "prtg.apps.PrtgConfig",
    "profiles.apps.ProfilesConfig",
    "search.apps.SearchConfig",
    "monitoring.apps.MonitoringConfig",
    "planning.apps.PlanningConfig",
    "deliveries.apps.DeliveriesConfig",
    "blueprints.apps.BlueprintsConfig",
    "oncall.apps.OncallConfig",
    "problems.apps.ProblemsConfig",
    "backups.apps.BackupsConfig",
    "scripting.apps.ScriptingConfig",
    "agents.apps.AgentsConfig",
    "assistant.apps.AssistantConfig",
    "routing.apps.RoutingConfig",
    "vulnerabilities.apps.VulnerabilitiesConfig",
    "discovery.apps.DiscoveryConfig",
]

# ─── Plugins ─────────────────────────────────────────────────────────────────
# Trusted plugins (package + restart): a comma-separated list of importable
# plugin packages, applied on restart. Each is discovered + version-gated at import
# time here (before Django builds the app registry) and appended to
# INSTALLED_APPS; a broken/incompatible one is skipped and reported via
# /api/plugins/ rather than aborting boot. PLUGINS_CONFIG holds per-plugin
# settings overrides (keyed by plugin slug).
PLUGINS = [p for p in os.getenv("PLUGINS", "").split(",") if p.strip()]
PLUGINS_CONFIG: dict = {}

# Periodic jobs the scheduler (manage.py run_scheduler) leaves alone, by short
# name ("dispatch", "digest") - the switch a job's own systemd timer used to be.
# An upgrade that retires a timer an admin had switched off adds it here.
SCHEDULER_OFF = frozenset(
    n.strip().removeprefix("danbyte-")
    for n in os.getenv("DANBYTE_SCHEDULER_OFF", "").replace(",", " ").split()
    if n.strip()
)

# Offline / airgapped installs: uploaded plugin archives are extracted here (a
# writable dir on the import path), and their module names recorded in
# `<dir>/installed.json`. Keep it OUTSIDE the app tree in production so an
# upgrade never wipes it (DANBYTE_PLUGIN_DIR). Read the manifest at import time
# and treat those names exactly like PLUGINS entries.
# Where a script's SDK client points at this install. Loopback by default;
# set it when the backend is not reachable on 127.0.0.1:8000 from a worker.
DANBYTE_INTERNAL_URL = os.getenv("DANBYTE_INTERNAL_URL", "http://127.0.0.1:8000")
# The backend has to answer to that URL's host (in Docker, the `backend`
# service name), so a set DANBYTE_INTERNAL_URL adds its host, and only that, to
# ALLOWED_HOSTS. PUBLIC_ALLOWED_HOSTS stays the operator's list: WebSocket
# origins and the public host name are taken from it, not from the internal one.
PUBLIC_ALLOWED_HOSTS = list(ALLOWED_HOSTS)
INTERNAL_HOST = ""
if os.getenv("DANBYTE_INTERNAL_URL", "").strip():
    from urllib.parse import urlsplit as _urlsplit

    INTERNAL_HOST = (_urlsplit(DANBYTE_INTERNAL_URL.strip()).hostname or "").lower()
    if ":" in INTERNAL_HOST:  # an IPv6 literal is listed in brackets
        INTERNAL_HOST = f"[{INTERNAL_HOST}]"
    if INTERNAL_HOST and INTERNAL_HOST not in ALLOWED_HOSTS and "*" not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(INTERNAL_HOST)
# Sandboxed scripts (#316): "auto" adds bubblewrap namespaces around Landlock
# where bwrap works and falls back to Landlock alone; "bwrap" refuses a run it
# cannot wrap; "landlock" is Landlock alone; "none" runs them unconfined, and
# their logs say so. All but "none" refuse a run the host cannot Landlock.
SCRIPT_SANDBOX = os.getenv("DANBYTE_SCRIPT_SANDBOX", "auto")

PLUGIN_UPLOAD_DIR = Path(os.getenv("DANBYTE_PLUGIN_DIR", BASE_DIR / "plugins_local"))
if PLUGIN_UPLOAD_DIR.is_dir() and str(PLUGIN_UPLOAD_DIR) not in sys.path:
    sys.path.insert(0, str(PLUGIN_UPLOAD_DIR))
try:
    _manifest = PLUGIN_UPLOAD_DIR / "installed.json"
    if _manifest.is_file():
        import json as _json

        _uploaded = _json.loads(_manifest.read_text() or "{}").get("plugins", [])
        PLUGINS += [p for p in _uploaded if p and p not in PLUGINS]
except Exception:  # a corrupt manifest must never block boot
    pass

# The bundled reference plugin is loaded in the test environment (only) so the
# whole plugin framework is exercised end to end by the normal suite. It never
# loads in production unless an operator names it in PLUGINS explicitly.
if TESTING and "danbyte_example_plugin" not in PLUGINS:
    PLUGINS.append("danbyte_example_plugin")

# Plugins that ship inside Danbyte itself. They pass through the same loader
# as operator-installed ones, so /api/plugins/ lists them for the per-tenant
# toggle - with nothing to upload, apply, or uninstall. Empty until one lands.
BUILTIN_PLUGINS: list[str] = []

if PLUGINS or BUILTIN_PLUGINS:
    from danbyte import __version__ as _danbyte_version
    from danbyte.plugin_loader import discover as _discover_plugins

    _plugin_load = _discover_plugins(
        BUILTIN_PLUGINS + PLUGINS, _danbyte_version, builtin=BUILTIN_PLUGINS
    )
    INSTALLED_APPS += _plugin_load.enabled
    # Read back by plugins.registry / the /api/plugins/ endpoint.
    _PLUGIN_LOAD_REPORT = _plugin_load.report
else:
    _PLUGIN_LOAD_REPORT = []

# The framework app is appended LAST so its ready() (which autodiscovers each
# plugin's danbyte_plugin module) runs after every plugin app has loaded.
INSTALLED_APPS.append("plugins.apps.PluginsConfig")

MIDDLEWARE = [
    # HTTP-01 tokens for the site certificate answer for any Host, before
    # anything validates it; every other path is untouched (core/middleware.py).
    "core.middleware.AcmeChallengeMiddleware",
    "django.middleware.security.SecurityMiddleware",
    # GZip sits high so it compresses responses after every other middleware
    # has written them. Cuts the space-map picker's ~300 KB Tailwind HTML
    # down to ~30 KB on the wire (the dense cells repeat the same class
    # strings so they compress extremely well).
    "django.middleware.gzip.GZipMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    # A NUL byte in a query parameter is a 400 before any view runs (#373).
    "core.middleware.RejectNulQueryMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "auth_api.rbac.RequestCacheMiddleware",
    "core.middleware.PatternBudgetMiddleware",
    "core.middleware.RenderSlotMiddleware",
    # When a person last used the app, at most once a minute each.
    "auth_api.last_seen.LastSeenMiddleware",
    # Signed-in /api/ responses are `private, no-store` unless the view chose
    # its own Cache-Control (#491). After auth, so it sees request.user.
    "core.middleware.ApiNoStoreMiddleware",
    # Rolling idle-session timeout (admin-configurable; no-op when unset). After
    # auth so request.user is resolved.
    "core.middleware.SessionIdleTimeoutMiddleware",
    # A restore holds the whole site behind 503 while it replaces the database.
    "core.middleware.MaintenanceMiddleware",
    # Two large list pages in flight per token or user; the next is a 429 (#452).
    "core.middleware.LargePageGuardMiddleware",
    # Captures the request user for the change-log signals.
    "audit.middleware.AuditContextMiddleware",
    # A list says which query parameters it ignored, or answers 400 in strict
    # mode (core/query_params.py).
    "core.middleware.UnknownQueryParamsMiddleware",
    # A read that asks for live data plus a change set gets exactly that.
    "planning.viewing.ViewMiddleware",
    # A write by a token that may only propose goes into a change set of its own,
    # or is refused. Before the next one: it decides which set.
    "planning.proposing.ProposeMiddleware",
    # A write made while working in a change set goes into the set, never live.
    "planning.collecting.CollectMiddleware",
    # Whoever is in a tenant that is being deleted is told so, by views that
    # are not the REST framework's too.
    "core.tenant_lock.TenantLockMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "danbyte.urls"
WSGI_APPLICATION = "danbyte.wsgi.application"
ASGI_APPLICATION = "danbyte.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "api.context_processors.sidebar_tenants",
                "api.context_processors.user_settings",
            ],
        },
    },
]

# Taken out of the environment: a command this process starts (an upgrade, a
# migration) is no web request, and would inherit it.
WSGI_SERVER = os.environ.pop("DANBYTE_WSGI_SERVER", "") == "1"

# How many seconds a web request waits for a row somebody else is saving before
# it says so (core/db_session.py, api/exception_handler.py): a few requests
# waiting for one long save would hold every web worker, and the whole site with
# them. Workers, commands and daphne wait as long as it takes. 0: so does the web.
DB_LOCK_TIMEOUT = max(0, int(os.getenv("DB_LOCK_TIMEOUT", "10")))

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.getenv("DB_NAME", "danbyte"),
        "USER": os.getenv("DB_USER", "danbyte"),
        "PASSWORD": os.getenv("DB_PASSWORD", "danbyte"),
        "HOST": os.getenv("DB_HOST", "127.0.0.1"),
        "PORT": os.getenv("DB_PORT", "5432"),
        # A dropped connection is noticed before a request uses it, and a
        # database that does not answer fails the request in 10 s, not never.
        "CONN_HEALTH_CHECKS": True,
        # Persistent connections for the gunicorn app only (#481): a new
        # connection per request was most of a small API call's cost.
        # danbyte/wsgi.py marks the process before settings load; daphne,
        # runserver, workers and commands keep 0 (a connection per request).
        "CONN_MAX_AGE": (
            int(os.getenv("DB_CONN_MAX_AGE", "60"))
            if WSGI_SERVER
            else 0
        ),
        "OPTIONS": {
            "connect_timeout": 10,
            # A review undoes itself for a person's save before a job's
            # (core/trial.py), so it has to know which connection is whose.
            "application_name": (
                "danbyte-web" if WSGI_SERVER else "danbyte"
            ),
            # JIT off for Danbyte's sessions (#443): its queries are short OLTP
            # queries, but a list with many correlated count subqueries crosses
            # jit_above_cost and Postgres spent seconds compiling it on every
            # request. DB_JIT=on keeps the server's setting (for a pooler that
            # refuses the "options" startup parameter).
            **(
                {}
                if os.getenv("DB_JIT", "off").strip().lower() in ("on", "true", "1")
                else {"options": "-c jit=off"}
            ),
        },
    }
}

# Keeps per-request cached values from expiring mid-test (danbyte/test_runner.py).
TEST_RUNNER = "danbyte.test_runner.DanbyteTestRunner"

# Redis: the cache, the RQ queues and the Channels layer all come from one
# connection read from the environment (#502, danbyte/redis_conf.py):
# REDIS_URL (redis://, rediss:// or unix://), else REDIS_SOCKET, else
# REDIS_HOST/REDIS_PORT; credentials in the URL or REDIS_USERNAME/
# REDIS_PASSWORD. A contradictory setup refuses to start rather than send the
# queue to one server and the cache to another. The password never sits in a
# URL here, only in PASSWORD/password keys that error reports mask.
from danbyte.redis_conf import RedisConfigError as _RedisConfigError  # noqa: E402
from danbyte.redis_conf import from_env as _redis_from_env  # noqa: E402

try:
    DANBYTE_REDIS = _redis_from_env(os.environ)
except _RedisConfigError as _exc:
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured(f"Redis: {_exc}") from None

CACHES = {"default": DANBYTE_REDIS.cache()}
if TESTING:
    # A test run must not share cache keys with a live instance on the same
    # Redis (a live value replaced what a test had just set).
    CACHES["default"]["KEY_PREFIX"] = f"test:{os.getenv('DB_NAME', 'danbyte')}:{os.getpid()}"

# Channels - the channel layer for real-time presence WebSockets, on the same
# Redis (database 0, as before).
CHANNEL_LAYERS = {"default": DANBYTE_REDIS.channels()}

# RQ queue DB - separate from 0 lets a second instance on the same Redis run
# its own worker pool without stealing the primary's jobs (a dev clone sets
# RQ_REDIS_DB to a spare index).
_RQ_DB = int(os.getenv("RQ_REDIS_DB", "0"))
RQ_QUEUES = {
    "default": DANBYTE_REDIS.rq(_RQ_DB, "1h"),
    "high": DANBYTE_REDIS.rq(_RQ_DB, "1h"),
    "low": DANBYTE_REDIS.rq(_RQ_DB, "24h"),
    # Discovery runs (package inventory): long, outbound, and kept off `low`
    # so they never hold up vulnerability recomputes (#451 decision 8).
    "discovery": DANBYTE_REDIS.rq(_RQ_DB, "6h"),
}

# Not run for a tenant that is being deleted (jobs/gate.py).
RQ = {"JOB_CLASS": "jobs.gate.Job"}

# List pagination (#447). A list request without ?page_size= gets API_PAGE_SIZE
# rows: serializing 10,000 rows held a sync gunicorn worker for seconds, and a
# few such requests starved every other request, the health check included.
# ?page_size= may ask for up to API_MAX_PAGE_SIZE rows in one response. The cap
# was 10,000, and a few such pages still held every worker (#452); the web app
# never asks for more than 2,000 a request, so that is the default. Both are
# positive integers and the cap is at least the default page; a bad value
# refuses to start rather than quietly serving something else.
#
# A request asking for more than API_LARGE_PAGE_THRESHOLD rows (1,000, the
# most the web app asks for) is a large page; one token or user may have
# API_LARGE_PAGE_CONCURRENCY of them in flight, and the next answers 429 with
# Retry-After until one finishes (#452, core/middleware.py).
def api_paging(env) -> tuple[int, int, int, int]:
    """``(API_PAGE_SIZE, API_MAX_PAGE_SIZE, API_LARGE_PAGE_THRESHOLD,
    API_LARGE_PAGE_CONCURRENCY)`` from an environment mapping. An unset cap is
    2,000, or the default page when a deployment set that higher; an unset
    threshold is 1,000 kept between the two. A cap below the default page, or
    a threshold outside default page..cap, is refused."""
    from django.core.exceptions import ImproperlyConfigured

    def positive(name: str, default: int) -> int:
        raw = str(env.get(name) or "").strip()
        if not raw:
            return default
        try:
            value = int(raw)
        except ValueError:
            value = 0
        if value < 1:
            raise ImproperlyConfigured(f"{name} must be a positive whole number, not {raw!r}.")
        return value

    page = positive("API_PAGE_SIZE", 100)
    cap = positive("API_MAX_PAGE_SIZE", max(2000, page))
    if cap < page:
        raise ImproperlyConfigured(
            f"API_MAX_PAGE_SIZE ({cap}) must be at least API_PAGE_SIZE ({page})."
        )
    threshold = positive("API_LARGE_PAGE_THRESHOLD", min(max(1000, page), cap))
    if not page <= threshold <= cap:
        raise ImproperlyConfigured(
            f"API_LARGE_PAGE_THRESHOLD ({threshold}) must be between API_PAGE_SIZE "
            f"({page}) and API_MAX_PAGE_SIZE ({cap})."
        )
    return page, cap, threshold, positive("API_LARGE_PAGE_CONCURRENCY", 2)


(
    API_PAGE_SIZE, API_MAX_PAGE_SIZE, API_LARGE_PAGE_THRESHOLD, API_LARGE_PAGE_CONCURRENCY,
) = api_paging(os.environ)


# The most unexpired API tokens one user may hold (#457). Large-page slots are
# per user whatever token a request carries; this bounds the rest. A positive
# whole number; a bad value refuses to start.
def api_max_tokens_per_user(env) -> int:
    from django.core.exceptions import ImproperlyConfigured

    raw = str(env.get("API_MAX_TOKENS_PER_USER") or "").strip()
    try:
        value = int(raw) if raw else 25
    except ValueError:
        value = 0
    if value < 1:
        raise ImproperlyConfigured(
            f"API_MAX_TOKENS_PER_USER must be a positive whole number, not {raw!r}."
        )
    return value


API_MAX_TOKENS_PER_USER = api_max_tokens_per_user(os.environ)

# A list endpoint names the query parameters it ignored in an
# X-Danbyte-Unknown-Params header (core/query_params.py). With this on (the
# default since 0.20), an unknown parameter is a 400 instead, unless the
# request sends ?strict=0. API_STRICT_QUERY_PARAMS=0 turns it off for the
# whole install (only the headers then).
def api_strict_query_params(env) -> bool:
    """``API_STRICT_QUERY_PARAMS`` from an environment mapping: on unless
    set to 0/false/no/off."""
    raw = str(env.get("API_STRICT_QUERY_PARAMS") or "").strip().lower()
    return raw not in ("0", "false", "no", "off")


API_STRICT_QUERY_PARAMS = api_strict_query_params(os.environ)


# Application flow requirements (api.flow_requirements): the preview warns
# above FLOW_REQUIREMENT_WARN_PAIRS generated flows for one requirement, and a
# requirement over FLOW_REQUIREMENT_MAX_PAIRS is refused (Unresolved) until it
# is narrowed or this is raised. Positive integers, the cap at least the
# warning; a bad value refuses to start.
def flow_requirement_limits(env) -> tuple[int, int]:
    """``(FLOW_REQUIREMENT_WARN_PAIRS, FLOW_REQUIREMENT_MAX_PAIRS)`` from an
    environment mapping."""
    from django.core.exceptions import ImproperlyConfigured

    out = []
    for name, default in (("FLOW_REQUIREMENT_WARN_PAIRS", 500),
                          ("FLOW_REQUIREMENT_MAX_PAIRS", 5000)):
        raw = str(env.get(name) or "").strip()
        try:
            value = int(raw) if raw else default
        except ValueError:
            value = 0
        if value < 1:
            raise ImproperlyConfigured(f"{name} must be a positive whole number, not {raw!r}.")
        out.append(value)
    if out[1] < out[0]:
        raise ImproperlyConfigured(
            f"FLOW_REQUIREMENT_MAX_PAIRS ({out[1]}) must be at least "
            f"FLOW_REQUIREMENT_WARN_PAIRS ({out[0]})."
        )
    return out[0], out[1]


FLOW_REQUIREMENT_WARN_PAIRS, FLOW_REQUIREMENT_MAX_PAIRS = flow_requirement_limits(os.environ)

REST_FRAMEWORK = {
    # Converts an uncaught IntegrityError (a duplicate/constraint hit a
    # serializer didn't validate) into a 409 instead of a raw 500.
    "EXCEPTION_HANDLER": "api.exception_handler.exception_handler",
    # Errors for a nested list are a dict keyed by the failing items' index
    # ({"steps": {"1": {...}}}), DRF's default since 3.18 and its only form
    # from 3.20. Before 0.20 they were a list with {} for each valid item.
    "LIST_SERIALIZER_ERRORS_AS_DICT": True,
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "auth_api.token_auth.ApiTokenAuthentication",
        "rest_framework.authentication.SessionAuthentication",
        # (No JWT: there's no obtain/refresh endpoint and no SIMPLE_JWT config,
        # so the class was dead surface with weak defaults - removed.)
    ],
    # Default-closed: a DRF view with no explicit permission_classes requires
    # auth, so the next forgotten one isn't world-open. Intentionally-public
    # endpoints (the share-link resolve) set AllowAny explicitly; the login/MFA
    # flow is plain Django (not DRF), so it's unaffected.
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    # A list without ?page_size= answers one small page (API_PAGE_SIZE) with a
    # `next` link; ?page_size= up to API_MAX_PAGE_SIZE is the caller's opt-in.
    # The SPA asks for what it needs (lib/api.ts apiAll walks `next`) (#447).
    "DEFAULT_PAGINATION_CLASS": "api.pagination.StandardResultsSetPagination",
    "PAGE_SIZE": API_PAGE_SIZE,
    # JSON bodies must be objects: a string or list reached views reading
    # request.data.get(...) and crashed (#373). See api/parsers.py.
    # JSON through orjson when it is installed, else DRF's renderer: the same
    # bytes either way (api/renderers.py, #488). orjson is not a requirement.
    "DEFAULT_RENDERER_CLASSES": [
        "api.renderers.FastJSONRenderer",
        "rest_framework.renderers.BrowsableAPIRenderer",
    ],
    "DEFAULT_PARSER_CLASSES": [
        "api.parsers.ObjectJSONParser",
        "rest_framework.parsers.FormParser",
        "rest_framework.parsers.MultiPartParser",
    ],
    "DEFAULT_FILTER_BACKENDS": [
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.SearchFilter",
    ],
    # OpenAPI 3 schema generation (drf-spectacular) - powers /api/schema/ and the
    # interactive reference at /api/docs/.
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
}

# ── OpenAPI / API reference (drf-spectacular) ────────────────────────────────
# Assets are served from drf-spectacular-sidecar (bundled locally), so the
# interactive docs work on airgapped installs with no CDN access.
from danbyte import __version__  # noqa: E402 - version string for the schema

SPECTACULAR_SETTINGS = {
    "TITLE": "Danbyte API",
    "DESCRIPTION": (
        "REST API for Danbyte - IPAM / DCIM and network operations. "
        "Authenticate with a scoped **API token** (`Authorization: Token <key>`) "
        "or, from a browser session, the logged-in session cookie. Every request "
        "is scoped to your active tenant and enforced by RBAC."
    ),
    "VERSION": __version__,
    "SERVE_INCLUDE_SCHEMA": False,  # don't advertise the raw schema endpoint in itself
    # Default-closed, like the rest of the API: you must be logged in (or hold a
    # token) to read the schema / open the docs.
    "SERVE_PERMISSIONS": ["rest_framework.permissions.IsAuthenticated"],
    "SWAGGER_UI_DIST": "SIDECAR",
    "SWAGGER_UI_FAVICON_HREF": "SIDECAR",
    "REDOC_DIST": "SIDECAR",
    # Group operations by domain object; endpoints are auto-tagged by their first
    # path segment, and this orders/labels the common top-level groups.
    "TAGS": [
        {"name": "prefixes", "description": "IP prefixes and the subnet tree."},
        {"name": "ips", "description": "Individual IP addresses and assignments."},
        {"name": "ip-ranges", "description": "Contiguous IP ranges."},
        {"name": "aggregates", "description": "RIR aggregates."},
        {"name": "vrfs", "description": "VRFs and route targets."},
        {"name": "vlans", "description": "VLANs and VLAN groups."},
        {"name": "devices", "description": "Devices, roles, and types."},
        {"name": "interfaces", "description": "Device interfaces and cabling."},
        {"name": "racks", "description": "Racks and rack roles."},
        {"name": "sites", "description": "Sites, regions, and locations."},
        {"name": "circuits", "description": "Circuits, providers, and terminations."},
        {"name": "tunnels", "description": "Tunnels, IPSec, and L2VPNs."},
        {"name": "routing", "description": "Static routes, routing policies, prefix lists, communities, keychains."},
        {"name": "virtual-machines", "description": "VMs, clusters, and VM interfaces."},
        {"name": "power-panels", "description": "Power panels and feeds."},
        {"name": "cooling-sources", "description": "Cooling sources and feeds."},
        {"name": "monitoring", "description": "Checks, status, alerts, and SNMP."},
        {"name": "tenants", "description": "Tenants and tenant groups."},
    ],
    # Keep operationIds and component names stable/readable.
    "COMPONENT_SPLIT_REQUEST": True,
    "SORT_OPERATIONS": True,
    # A floor plan tile's mount must not rename the rack-rail one clients use.
    "ENUM_NAME_OVERRIDES": {"MountEnum": "api.models.Device.MOUNT_CHOICES"},
}

CORS_ALLOWED_ORIGINS = os.getenv(
    "CORS_ALLOWED_ORIGINS", "http://localhost:3000"
).split(",")
# Readable by a cross-origin client: the unknown-parameter notice on lists.
CORS_EXPOSE_HEADERS = ["X-Danbyte-Unknown-Params", "X-Danbyte-Unknown-Fields", "Warning"]
# CSRF trusted origins. In DEBUG, allow any RFC1918 host on port 3000
# (matches the Vite dev server reachable from phones / other LAN boxes).
# Django's CSRF_TRUSTED_ORIGINS doesn't support wildcards on the host
# portion, so we enumerate explicit /24s up to the host the user is on,
# plus accept whatever is passed via env.
CSRF_TRUSTED_ORIGINS = [
    o.strip() for o in os.getenv(
        "CSRF_TRUSTED_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000"
    ).split(",") if o.strip()
]
if DEBUG:
    import ipaddress as _ip
    import socket as _s
    _addrs = {"127.0.0.1"}
    # Trick: open a UDP socket "towards" a public IP - Linux fills in the
    # outbound source IP without sending a packet. Catches the LAN
    # interface(s) instead of the loopback-only hostname mapping.
    try:
        _sock = _s.socket(_s.AF_INET, _s.SOCK_DGRAM)
        _sock.connect(("8.8.8.8", 1))
        _addrs.add(_sock.getsockname()[0])
        _sock.close()
    except Exception:
        pass
    try:
        _hostname = _s.gethostname()
        _addrs.update(a[4][0] for a in _s.getaddrinfo(_hostname, None) if a[0] == _s.AF_INET)
    except Exception:
        pass
    for _addr in _addrs:
        try:
            _ip.ip_address(_addr)
        except ValueError:
            continue
        CSRF_TRUSTED_ORIGINS.append(f"http://{_addr}:3000")
        CSRF_TRUSTED_ORIGINS.append(f"http://{_addr}:8000")
        # Behind the nginx reverse proxy the app is same-origin on 443, so the
        # browser sends Origin: https://<addr> (no port) on writes.
        CSRF_TRUSTED_ORIGINS.append(f"https://{_addr}")
        CSRF_TRUSTED_ORIGINS.append(f"http://{_addr}")
    # CORS in DEBUG: same scope so the React dev server can call the API.
    CORS_ALLOWED_ORIGIN_REGEXES = [
        r"^https?://localhost(:\d+)?$",
        r"^https?://127\.0\.0\.1(:\d+)?$",
        r"^https?://10\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(:\d+)?$",
        r"^https?://192\.168\.(\d{1,3})\.(\d{1,3})(:\d+)?$",
        r"^https?://172\.(1[6-9]|2\d|3[01])\.(\d{1,3})\.(\d{1,3})(:\d+)?$",
    ]

# Trust the reverse proxy's scheme header so request.is_secure() (and thus the
# CSRF https/Origin handling) reflects the original HTTPS request. The nginx
# site sets X-Forwarded-Proto and overwrites any client-supplied value.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# The session cookie IS the auth mechanism, so keep it off JavaScript always.
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"

# Referrer + clickjacking defaults apply in every mode (defense-in-depth for a
# direct hit on /api that doesn't pass through nginx). Framing is same-origin
# only, not DENY: the topology report draws each saved view in a hidden
# same-origin frame of the map page.
# The shipped nginx configs set these at the edge and drop Django's copies, so
# each is sent once (#490); keep the values the same in both places.
SECURE_REFERRER_POLICY = "same-origin"
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "SAMEORIGIN"

# ─── Transport hardening ────────────────────────────────────────────────────
# Is this deployment served over TLS? That is a DIFFERENT question from DEBUG,
# and must be configured on its own.
#
# These settings used to hang off `if not DEBUG`. That coupling is a footgun: it
# means changing the DEBUG default silently changes transport requirements for
# every install that never set DEBUG. When it flipped, those installs started
# 301-redirecting every request to https and marking the session cookie
# `Secure` - so on a plain-http server the browser silently DROPS the session
# cookie and login just bounces back to the form with no error.
#
# So: explicit opt-in, default off. Turning it on when you are NOT behind TLS
# locks you out; leaving it off when you ARE behind TLS only forgoes the
# app-level backstop (nginx already sets HSTS + the redirect at the edge, and
# scripts/install.sh - which configures nginx+TLS - writes DANBYTE_HTTPS=True).
HTTPS_DEPLOYMENT = os.getenv("DANBYTE_HTTPS", "False") == "True"
# Paths a plain-HTTP request may reach even when everything else is sent to
# HTTPS. ACME HTTP-01 for the site's own certificate is fetched over plain
# HTTP on purpose; a CA that follows the redirect would then meet the very
# certificate it is about to replace, and nginx hands the path straight here.
# The upgrader's readiness probe hits the app port from the box itself;
# answering it with a redirect to HTTPS made every upgrade look failed.
SECURE_REDIRECT_EXEMPT = [r"^\.well-known/acme-challenge/", r"^api/health/$"]
if HTTPS_DEPLOYMENT:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_SSL_REDIRECT = True
    # The same HSTS value as the production nginx template, which owns the
    # header behind it and drops this copy (#490); this one serves installs
    # that terminate TLS somewhere else. No `preload`: asking browsers to
    # hard-code a customer's domain is that customer's call, and hard to undo.
    SECURE_HSTS_SECONDS = 31536000  # 1 year
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = False

EMAIL_BACKEND = os.getenv(
    "EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend"
)
EMAIL_HOST = os.getenv("EMAIL_HOST", "smtp.gmail.com")
EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587"))
EMAIL_USE_TLS = os.getenv("EMAIL_USE_TLS", "True") == "True"
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "noreply@danbyte.com")

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Self-service "Forgot password?" by email (#492). Off by default; offered only
# when it is on and the deployment can send mail and has a public URL
# (auth_api.password_api.reset_available). The link expires after
# PASSWORD_RESET_LINK_TIMEOUT seconds; invite links keep PASSWORD_RESET_TIMEOUT.
PASSWORD_RESET_ENABLED = os.getenv("PASSWORD_RESET_ENABLED", "").strip().lower() in (
    "1", "true", "yes", "on",
)
PASSWORD_RESET_LINK_TIMEOUT = int(os.getenv("PASSWORD_RESET_LINK_TIMEOUT", "3600"))

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "{asctime} {levelname} {name}: {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
        },
    },
    # propagate=False on every logger so a record is emitted once per logger
    # (no bubbling to a parent that also has a handler - otherwise the file
    # handler injected below would double every line).
    "loggers": {
        "django": {"handlers": ["console"], "level": "INFO", "propagate": False},
        "rq.worker": {
            "handlers": ["console"], "level": "INFO", "propagate": False,
        },
        # The app's own namespaces - parents so monitoring.* / danbyte.* land
        # here (and, in production, in the file below).
        "monitoring": {
            "handlers": ["console"], "level": "INFO", "propagate": False,
        },
        "danbyte": {
            "handlers": ["console"], "level": "INFO", "propagate": False,
        },
        # LDAP failures must be visible - a directory login that dies inside
        # django-auth-ldap otherwise surfaces only as a generic "Invalid
        # username or password" with nothing logged (issue #152).
        "danbyte.ldap": {
            "handlers": ["console"], "level": "INFO", "propagate": False,
        },
        "django_auth_ldap": {
            "handlers": ["console"],
            "level": os.getenv("LDAP_LOG_LEVEL", "WARNING"),
            "propagate": False,
        },
    },
}

# Production file logging: when DANBYTE_LOG_DIR is set and writable (the
# installer points it at /var/log/danbyte), mirror every logger to
# danbyte.log there - in addition to the console, which systemd still captures
# in the journal. Silently skipped in dev, where the directory doesn't exist.
#
# Every gunicorn worker, RQ worker and daphne writes this one file, and
# RotatingFileHandler is not safe across processes: one rotates, the rest keep
# writing into the renamed file, and their lines end up in a backup that is
# later deleted (#231). With the shipped logrotate config (copytruncate)
# every process just appends and rotation happens outside them. Without it,
# keep the old handler so the file cannot grow without bound.
_log_dir = os.getenv("DANBYTE_LOG_DIR", "").strip()
if _log_dir and os.path.isdir(_log_dir) and os.access(_log_dir, os.W_OK):
    if os.path.exists("/etc/logrotate.d/danbyte"):
        LOGGING["handlers"]["file"] = {
            "class": "logging.handlers.WatchedFileHandler",
            "filename": os.path.join(_log_dir, "danbyte.log"),
            "formatter": "verbose",
        }
    else:
        LOGGING["handlers"]["file"] = {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": os.path.join(_log_dir, "danbyte.log"),
            "maxBytes": 10 * 1024 * 1024,
            "backupCount": 5,
            "formatter": "verbose",
        }
    for _logger in LOGGING["loggers"].values():
        _logger["handlers"].append("file")

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

# Auth flow targets the Django admin login (the templates for the legacy
# auth_api login page are archived in reference/). The React SPA is the
# only user-facing surface - admin login → cookie set on the shared host
# → React proxies /api calls and uses that cookie.
LOGIN_URL = "/admin/login/"
LOGIN_REDIRECT_URL = "/prefixes"   # the React route - Vite serves it after admin login
LOGOUT_REDIRECT_URL = "/admin/login/"

# Auth backends: try the (optional, DB-driven) LDAP façade first - it returns
# None when ldap_enabled is off or the directory doesn't know the user, so local
# accounts fall through to ModelBackend. Configuration lives on
# DeploymentSettings, not here; see auth_api/ldap.py.
AUTHENTICATION_BACKENDS = [
    "auth_api.ldap.DanbyteLDAPBackend",
    "django.contrib.auth.backends.ModelBackend",
]

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
# The repo-root design/ mockups moved into docs/reference/design/, so there is
# no extra static dir to collect - Django's app static/ + collectstatic cover
# admin + DRF. (An entry pointing at a missing dir raises staticfiles.W004.)
STATICFILES_DIRS: list = []

# A request body Django will read into memory. The 2.5 MB default refused a
# large topology view before it reached validation; a saved view is bounded
# at 8 MB by its serializer, and file uploads stream to disk regardless.
DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024

# Bounds on one render of a user-written template (export, config, label;
# api.export_templates): wall-clock seconds, characters of output (any one
# string the template builds counts too), and loop iterations. A render past
# one is stopped with a field error, so no template holds or bloats a worker.
TEMPLATE_RENDER_SECONDS = float(os.getenv("DANBYTE_TEMPLATE_RENDER_SECONDS", "30"))
TEMPLATE_RENDER_MAX_CHARS = int(os.getenv("DANBYTE_TEMPLATE_RENDER_MAX_CHARS", str(32 * 1024 * 1024)))
TEMPLATE_RENDER_MAX_ITERATIONS = int(os.getenv("DANBYTE_TEMPLATE_RENDER_MAX_ITERATIONS", "10000000"))
# How many requests that render a template or a PDF one person, and one tenant,
# may have in progress; the next answers 429 with Retry-After (#608,
# core/render_slots.py). Never as many as there are web workers.
RENDER_CONCURRENCY = max(1, int(os.getenv("DANBYTE_RENDER_CONCURRENCY", "2")))
RENDER_TENANT_CONCURRENCY = max(1, int(os.getenv("DANBYTE_RENDER_TENANT_CONCURRENCY", "3")))

# The largest 3D model (binary glTF) a device type or device takes, in bytes
# (api.model_3d). 25 MB by default.
DEVICE_MODEL_MAX_BYTES = int(os.getenv("DEVICE_MODEL_MAX_BYTES", str(25 * 1024 * 1024)))
# 3D model packs installed in the app (api.model_pack_install,
# docs/dcim/model-packs.md). The largest .zip an upload or download may be
# (keep it at or under nginx client_max_body_size: 512m, 100m on Docker), and
# where a download may come from: a URL under MODEL_PACK_SOURCE_URL, or any
# https URL on a host in MODEL_PACK_ALLOWED_HOSTS (comma-separated; the public
# device library's two hosts by default). A download may redirect only to those, or
# to a host in MODEL_PACK_REDIRECT_HOSTS (GitHub's release-asset hosts by
# default).
MODEL_PACK_MAX_BYTES = int(os.getenv("MODEL_PACK_MAX_BYTES", str(512 * 1024 * 1024)))
MODEL_PACK_SOURCE_URL = os.getenv(
    "MODEL_PACK_SOURCE_URL", "https://github.com/danbyte-net/device-models/releases/download/")
MODEL_PACK_ALLOWED_HOSTS = [
    h.strip().lower() for h in os.getenv(
        "MODEL_PACK_ALLOWED_HOSTS", "library.danbyte.net,danbyte-net.github.io",
    ).split(",") if h.strip()]
MODEL_PACK_REDIRECT_HOSTS = [
    h.strip().lower() for h in os.getenv(
        "MODEL_PACK_REDIRECT_HOSTS",
        "objects.githubusercontent.com,release-assets.githubusercontent.com",
    ).split(",") if h.strip()]
# The pack catalog (the library's packs.json): Settings -> Device library ->
# Browse library lists it (with its sibling catalog.json), and a required pack
# it lists can be installed with the pack that needs it. Under
# MODEL_PACK_SOURCE_URL or on an allowed host, like a pack URL. Empty: no
# catalog and nothing to browse.
_PUBLIC_LIBRARY = "https://library.danbyte.net/packs.json"
MODEL_PACK_CATALOG_URL = os.getenv("MODEL_PACK_CATALOG_URL", _PUBLIC_LIBRARY)
# A second address with the same files, for when the first doesn't answer. The
# public library has one. A library of your own has none unless you name it.
MODEL_PACK_BACKUP_URL = os.getenv(
    "MODEL_PACK_BACKUP_URL",
    "https://danbyte-net.github.io/device-library/packs.json"
    if MODEL_PACK_CATALOG_URL == _PUBLIC_LIBRARY else "")
# Largest vulnerability data file an admin may upload (#451): NVD feeds, OSV
# zips, KEV, EPSS. Keep it at or under nginx client_max_body_size (512m).
VULN_IMPORT_MAX_BYTES = int(
    os.getenv("DANBYTE_VULN_IMPORT_MAX_BYTES", str(512 * 1024 * 1024)))
# How many months of Microsoft's security update documents the server fetch
# reads (#451): each costs 4 to 30 MB per refresh. 1 to 36, default 12.
try:
    VULN_MSRC_MONTHS = max(1, min(36, int(os.getenv("DANBYTE_VULN_MSRC_MONTHS", "12"))))
except ValueError:
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured("DANBYTE_VULN_MSRC_MONTHS must be a number.") from None

# Uploaded media (device-type rack images, …). Served through
# api.media_views, never straight from disk: a new upload and the folders
# made for it are closed to other users, so a web server reading the folder
# directly cannot serve a private file even from an old config (#227).
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"
FILE_UPLOAD_PERMISSIONS = 0o640
FILE_UPLOAD_DIRECTORY_PERMISSIONS = 0o750
# Static files are public and nginx reads them from disk as another user, so
# collectstatic must not inherit the private media modes above.
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
        "OPTIONS": {"file_permissions_mode": 0o644, "directory_permissions_mode": 0o755},
    },
}
# Where the default backup target writes - the same sibling directory the
# upgrade scripts used for their pre-upgrade dumps (#27).
DANBYTE_BACKUP_DIR = Path(os.getenv("DANBYTE_BACKUP_DIR", str(BASE_DIR.parent / "danbyte-backups")))

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ─── Monitoring / check engine ─────────────────────────────────────────────
# Encryption key for check credentials at rest (SNMP/SSH/Telnet). When unset,
# a key is derived from SECRET_KEY so dev works out of the box; production
# should set a dedicated key so rotating SECRET_KEY doesn't invalidate stored
# secrets. Point MONITORING_SECRETS_BACKEND at a dotted factory path to swap in
# an external store (OpenBao/Vault) later.
MONITORING_SECRET_KEY = os.getenv("MONITORING_SECRET_KEY", "")
if not MONITORING_SECRET_KEY and TESTING:
    # Deterministic key for the test DB (DEBUG is off under the test runner, so
    # the fail-closed derivation guard would otherwise abort migrations).
    MONITORING_SECRET_KEY = "test-monitoring-secret-key-not-for-production"
# A comma-separated list rotates the key (#493): newest first, the first key
# encrypts, every key decrypts. A malformed list stops the service here.
try:
    from danbyte.secret_keys import parse_monitoring_keys

    parse_monitoring_keys(MONITORING_SECRET_KEY)
except ValueError as _exc:
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured(str(_exc)) from None
MONITORING_SECRETS_BACKEND = os.getenv("MONITORING_SECRETS_BACKEND", "")

# SSRF policy for the CENTRAL check runner. When True, a check target that
# resolves to loopback / RFC1918 / reserved is refused (a tenant-defined target
# would otherwise probe the server's own internal services - set this on a
# cloud, multi-tenant deployment). Default False keeps self-hosted deployments
# that monitor their own LAN from the central box working. The cloud-metadata
# endpoint is refused regardless. DANBYTE_SSRF_ALLOWLIST (shared with the
# outbound guard in core/ssrf.py) lists CIDRs permitted even when this is on.
CHECK_BLOCK_INTERNAL = os.getenv("DANBYTE_CHECK_BLOCK_INTERNAL", "False") == "True"

# Built-in discovery (#451): package inventory over SSH with the tenants' own
# device credentials. Off unless this deployment switch AND a tenant's
# Discovery integration are both on; nothing is contacted otherwise. The
# check runner's target policy above (block_internal, SSRF allow-list)
# applies to every host discovery logs in to from the server.
#
# Three states. Unset (or empty): the switch is a stored setting, off by
# default, that deployment admins change on the Discovery card
# (DeploymentSettings.discovery_enabled). "True" (true/1/yes/on): locked on.
# Anything else, "False" included: locked off - nothing can enable it.
_discovery_env = os.getenv("DANBYTE_DISCOVERY_ENABLED", "").strip()
DISCOVERY_ENABLED = (
    None if not _discovery_env
    else _discovery_env.lower() in ("true", "1", "yes", "on"))
# WinRM over HTTPS (client certificate, verified server certificate) is the
# third discovery transport, off per tenant by default. False forbids it for
# every tenant. The CA bundle server certificates are checked against
# defaults to the system bundle; point it at your internal CA's bundle.
DISCOVERY_WINRM_ALLOWED = (
    os.getenv("DANBYTE_DISCOVERY_WINRM_ALLOWED", "True").strip().lower()
    not in ("false", "0", "no", "off"))
DISCOVERY_WINRM_CA_BUNDLE = os.getenv("DANBYTE_DISCOVERY_WINRM_CA_BUNDLE", "").strip()
# Whether Run now may offer "Accept new host keys" (trust a host's key the
# first time it is seen, for hosts with no accepted key). False hides the
# option everywhere and the API refuses it.
DISCOVERY_ALLOW_FIRST_USE_KEYS = (
    os.getenv("DANBYTE_DISCOVERY_ALLOW_FIRST_USE_KEYS", "True").strip().lower()
    not in ("false", "0", "no", "off"))
# The service scan's hard cap: new TCP connections per second one run may
# open, whatever a profile asks (profiles default to 20). At most 2000.
try:
    DISCOVERY_SCAN_MAX_RATE = max(1, min(2000, int(
        os.getenv("DANBYTE_DISCOVERY_SCAN_MAX_RATE", "200"))))
except ValueError:
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured("DANBYTE_DISCOVERY_SCAN_MAX_RATE must be a number.") from None
# The SSH terminal in the browser (monitoring.ssh_terminal_consumer). It is a
# stored setting, off by default. False here forbids it for everybody, whatever
# is stored; so does a value that is neither yes nor no (logged at start).
from danbyte.env_switch import allowed as _allowed  # noqa: E402

TERMINAL_ALLOWED, TERMINAL_ALLOWED_UNDERSTOOD = _allowed(
    os.environ.get("DANBYTE_TERMINAL_ALLOWED"))
# nmap for service scans (#451 B4): never installed or bundled by Danbyte.
# NMAP_BINARY is the absolute path of one the admin installed; unset, `nmap`
# is looked up on the service user's PATH. DANBYTE_DISCOVERY_NMAP_ALLOWED=
# False forbids it for every tenant.
NMAP_BINARY = os.getenv("NMAP_BINARY", "").strip()
DISCOVERY_NMAP_ALLOWED = (
    os.getenv("DANBYTE_DISCOVERY_NMAP_ALLOWED", "True").strip().lower()
    not in ("false", "0", "no", "off"))
SSRF_ALLOWLIST = [
    p.strip() for p in os.getenv("DANBYTE_SSRF_ALLOWLIST", "").split(",") if p.strip()
]

# Max concurrent check attempts inside a single worker job's asyncio loop.
# Mirrors a common ping-monitor default; raising it needs a matching LimitNOFILE bump
# on the worker systemd unit (see services/danbyte-workers.service).
MONITORING_CONCURRENCY = int(os.getenv("MONITORING_CONCURRENCY", "100"))

# Sharding: a due check set is split into shards, one RQ job each, so fan-out
# parallelises across worker processes. ICMP shards are large (one multiping
# call each); generic (TCP/HTTP/…) shards are smaller since each target is its
# own connection.
MONITORING_SHARD_SIZE = int(os.getenv("MONITORING_SHARD_SIZE", "2000"))
MONITORING_GENERIC_SHARD_SIZE = int(os.getenv("MONITORING_GENERIC_SHARD_SIZE", "200"))
# ICMP sweeps fire cheap echo probes, so they run at much higher concurrency
# than the generic-check limit (MONITORING_CONCURRENCY=100, which protects
# heavier TCP/HTTP/SSH connections). At 2000 a full 2000-host shard pings in
# ~1s instead of ~20s - a /16 sweep drops from ~11min to ~35s.
MONITORING_SWEEP_CONCURRENCY = int(os.getenv("MONITORING_SWEEP_CONCURRENCY", "2000"))
# Manual "Discover now": prefixes with at most this many host addresses sweep
# synchronously (instant summary, ~2-3s at the sweep concurrency above); larger
# ones are enqueued onto a worker so the request returns immediately instead of
# timing out behind the proxy.
MONITORING_DISCOVER_SYNC_LIMIT = int(os.getenv("MONITORING_DISCOVER_SYNC_LIMIT", "4096"))

# Global default schedule (seconds) for assignments in follow_global mode.
MONITORING_GLOBAL_INTERVAL_SECONDS = int(
    os.getenv("MONITORING_GLOBAL_INTERVAL_SECONDS", "300")
)
# Whether the global schedule runs checks at all (the global on/off switch
# that follow_global assignments obey).
MONITORING_GLOBAL_ENABLED = os.getenv("MONITORING_GLOBAL_ENABLED", "True") == "True"

# Notifications: per-channel webhook POST timeout (seconds).
MONITORING_WEBHOOK_TIMEOUT = int(os.getenv("MONITORING_WEBHOOK_TIMEOUT", "5"))

# Retention: the pruning job deletes CheckResult rows older than this many days
# (time-series, high volume) and StateTransition rows older than the second
# value (kept longer - they're the audit timeline). Run by danbyte-prune.timer.
# Default 30d: raw results run ~600k rows/day in production (issue #155); the
# rolled-up CheckState + StateTransition carry the long-term story.
MONITORING_RESULT_RETENTION_DAYS = int(
    os.getenv("MONITORING_RESULT_RETENTION_DAYS", "30")
)
MONITORING_TRANSITION_RETENTION_DAYS = int(
    os.getenv("MONITORING_TRANSITION_RETENTION_DAYS", "365")
)
# SNMP interface counter samples (the utilisation sparklines) are kept this
# long; one row per interface per poll grew without bound before.
MONITORING_SNMP_SAMPLE_RETENTION_DAYS = int(
    os.getenv("MONITORING_SNMP_SAMPLE_RETENTION_DAYS", "3")
)
# Hourly check rollups (monitoring/rollups.py) are kept this long; daily
# rollups are kept for good - they are what an SLA period is read from.
MONITORING_ROLLUP_HOURLY_RETENTION_DAYS = int(
    os.getenv("MONITORING_ROLLUP_HOURLY_RETENTION_DAYS", "30")
)
# Change-log (audit) retention - kept long by default; 0 disables pruning.
CHANGELOG_RETENTION_DAYS = int(os.getenv("CHANGELOG_RETENTION_DAYS", "730"))

# Prefix-utilization alerts: warn (via notification channels) when a prefix
# reaches THRESHOLD% full; re-arm once it drops back below CLEAR% (hysteresis).
MONITORING_UTIL_ALERT_THRESHOLD = int(os.getenv("MONITORING_UTIL_ALERT_THRESHOLD", "90"))
MONITORING_UTIL_ALERT_CLEAR = int(os.getenv("MONITORING_UTIL_ALERT_CLEAR", "80"))

# Script / exec checks (Nagios-plugin style). These run a local command on the
# worker host, so they are a privileged capability - DISABLED by default. To use
# them, set MONITORING_EXEC_ENABLED=True *and* point MONITORING_PLUGIN_DIR at a
# directory of trusted plugins. Only plugins inside that dir can be run (by bare
# name, no path traversal), and arguments are passed without a shell - so the
# web UI can pick a plugin + args but can't execute arbitrary system commands.
MONITORING_EXEC_ENABLED = os.getenv("MONITORING_EXEC_ENABLED", "False") == "True"
MONITORING_PLUGIN_DIR = os.getenv("MONITORING_PLUGIN_DIR", "")

# Floor-plan CAD drawings: DXF is read natively; DWG needs a converter binary
# on the worker host. Absolute path to LibreDWG's `dwg2dxf` or the ODA File
# Converter (`ODAFileConverter`). Only those two programs are run, without a
# shell, in a temp dir with a scrubbed environment and a timeout - see
# api/cad_render.py. Set by the operator, never from the UI.
# Unset or empty: the static dwg2dxf the release bundle (or `make cad-tools`)
# puts in vendor/cad, when it is there and executable; otherwise DWG uploads
# are refused. `off` refuses them even with the bundled one present.
CAD_CONVERTER_BUNDLED = BASE_DIR / "vendor" / "cad" / "bin" / "dwg2dxf"


def resolve_cad_converter(value: str | None, bundled: Path) -> str:
    """DANBYTE_CAD_CONVERTER: an explicit setting wins, then ``bundled``
    when it is an executable file, else empty (DWG refused)."""
    value = (value or "").strip()
    if value.lower() == "off":
        return ""
    if value:
        return value
    if bundled.is_file() and os.access(bundled, os.X_OK):
        return str(bundled)
    return ""


DANBYTE_CAD_CONVERTER = resolve_cad_converter(
    os.getenv("DANBYTE_CAD_CONVERTER"), CAD_CONVERTER_BUNDLED
)
# The converter parses untrusted files, so it runs in a bubblewrap sandbox
# (#424): no network, no Danbyte directory, only its own temp dirs. A host
# where bwrap cannot build one refuses DWG. `off` runs the converter without
# it (limits only) - an explicit, documented risk, never the default.
CAD_SANDBOX = os.getenv("DANBYTE_CAD_SANDBOX", "bwrap")

# Object PDF reports too large to render inside a request (api/object_report.py)
# render as an RQ job on the low queue with this deadline in seconds, and the
# finished PDF is kept this many seconds for the user who asked for it.
REPORT_JOB_TIMEOUT = int(os.getenv("DANBYTE_REPORT_JOB_TIMEOUT", "300"))
REPORT_JOB_KEEP = int(os.getenv("DANBYTE_REPORT_JOB_KEEP", "3600"))
