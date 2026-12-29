"""User + tenant preferences - the cascading-default registry.

Every settable preference goes through here so the same lookup rule applies
everywhere:

    user.profile.prefs[key]  →  tenant.prefs[key]  →  the install's (three keys,
    :data:`INSTALL`)  →  DEFAULTS[key]

The first non-missing wins. Booleans are honored when explicitly set (so
turning a default off doesn't fall through to the tenant default). Keys
that aren't in :data:`DEFAULTS` are unknown - fail loudly when read.

Adding a new preference:

  1. Add an entry to :data:`DEFAULTS` with its baseline value.
  2. Add a form field on ``UserSettingsForm`` and/or
     ``AdminTenantSettingsForm`` in ``auth_api/settings_forms.py``.
  3. Read it via ``user_prefs.get(request.user, "key")`` wherever it's
     needed (pagination, density, theme, etc.).
"""
from __future__ import annotations

from typing import Any

# The canonical preference registry. Keep this list short and well-named;
# every key here is a contract with the UI. Comments describe the role.
DEFAULTS: dict[str, Any] = {
    # ─── Tables ──────────────────────────────────────────────────────────
    "page_size":      25,          # Pagination default across list pages.
    "table_density":  "comfortable",  # comfortable | compact
    "table_stripes":  True,        # Striped rows on by default.
    "show_filters":   True,        # Lists open with their filter panel; the
                                   # Filters button overrides it per browser tab.
    "float_filters":  False,       # The button opens the filters over the table
                                   # instead of beside it.

    # ─── Visual ──────────────────────────────────────────────────────────
    "theme":          "system",    # system | light | dark - initial render.
    "time_format":    "relative",  # relative | absolute - how timestamps show.

    # ─── Date & time display ─────────────────────────────────────────────
    # "auto" = inherit the tenant default (TenantSettings.override_datetime
    # or the deployment default - core.effective_settings.effective_datetime).
    # Anything else is a personal override; resolution in datetime_prefs().
    "date_format":    "auto",      # auto | a DeploymentSettings.DATE_FORMAT_CHOICES key
    "time_style":     "auto",      # auto | 24h | 12h
    "timezone":       "auto",      # auto | IANA tz name (e.g. Europe/Copenhagen)

    # ─── Space map ───────────────────────────────────────────────────────
    # Deepest prefix length the subnet map draws, per family. Defaults = the
    # family's natural floor (no extra restriction); a user can make it
    # shallower (e.g. v4 stop at /29) so the map stays scannable.
    "space_map_v4_max": 31,
    "space_map_v6_max": 128,
    # grid = up to 8 cells a line, every cell labelled; aligned = one line
    # per row, each cell under the block it splits.
    "space_map_layout": "grid",
    # The aligned map names the main roles over its rows; on = the smaller
    # prefixes and those without a role too.
    "space_map_names": False,

    # ─── Monitoring ──────────────────────────────────────────────────────
    # A square per address over the table on a prefix's Monitoring tab.
    "monitoring_board": True,

    # ─── On-call ─────────────────────────────────────────────────────────
    # "On call now" as cards or as rows: grid | list. None = by how many
    # teams there are.
    "on_call_view": None,
    # The address you sign in to Microsoft with, for a mention in Teams. None =
    # your email address.
    "teams_address": None,

    # ─── Prefix list ─────────────────────────────────────────────────────
    # What the list is grouped by while it shows all sites: vrf | site.
    "prefix_group": "vrf",

    # ─── Site map ────────────────────────────────────────────────────────
    # Label language of the vector basemap (#467). "auto" = the deployment
    # default (DeploymentSettings.map_label_language); else one of its keys.
    "map_label_language": "auto",

    # ─── Navigation ──────────────────────────────────────────────────────
    "landing_page":   "/",         # Page to open on first load after login.
    "nav_one_open":   False,       # Sidebar: opening a category closes the
                                   # others (the menu's original behaviour,
                                   # #166); off = groups stay as you left them.
    "menu_style":     "standard",  # standard | side - one list, or the sections
                                   # and the pages of one side by side.
    "menu_spacing":   "comfortable",  # comfortable | compact - the sidebar's rows.
    "sidebar":        None,        # Personal menu layout (#285): hidden ids,
                                   # section/entry order and the bottom, validated by
                                   # auth_api.sidebar_prefs. None = the menu as
                                   # shipped.
    "tab_pins":       None,        # Tabs kept on the bar of a detail page (#586):
                                   # page pattern -> tab ids, validated by
                                   # auth_api.tab_pins.

    # ─── Safety / confirmations ──────────────────────────────────────────
    "confirm_destructive": True,   # Two-step Confirm button on bulk delete.

    # ─── Personal task emails (planning.notifications) ───────────────────
    # Each is one mail kind a user can switch off; all default on.
    "notify_task_assigned": True,  # You were put on a task.
    "notify_task_queue":    True,  # A task landed in one of your teams' queues.
    "notify_task_comments": True,  # Comment on a task you're involved in.
    "notify_task_mentions": True,  # You were @named in a comment.
    "notify_task_due":      True,  # The daily "your work" reminder.
    "notify_change_sets":   True,  # A change set waits for you, or was answered.
    "notify_site_changes":  None,  # A change at a site is approved, moved, live or
                                   # called off. None = for the sites you look
                                   # after, not for who looks after all of them.
    "notify_deliveries":    True,  # Deliveries to your sites, and the ones you sent.
    "notify_problems":      True,  # What became of a problem you reported.

    # ─── IPAM defaults (set by admin, used as initial values on create) ──
    "default_ip_status_id": None,   # Status.id or None - picks tenant's is_default
    "default_ip_role_id":   None,   # IPRole.id or None - no role on create
    "gateway_role_id":      None,   # IPRole.id flagged is_gateway - auto-fill on
                                    # site creation. None = use the role with
                                    # is_gateway=True in the tenant catalog.

    # ─── Tenant access ───────────────────────────────────────────────────
    "default_tenant_id":    None,   # Tenant.id to land on at login. None =
                                    # the user's first allowed tenant.
}


#: The keys an administrator of all tenants sets for everybody, and where
#: ``DeploymentSettings`` keeps them.
INSTALL = {
    "theme": "default_theme",
    "menu_style": "default_menu_style",
    "menu_spacing": "default_menu_spacing",
}


#: Page-size options the user picker offers. Centralised so the admin
#: page can show the same list (and so we never accept a smuggled value
#: outside this set).
PAGE_SIZE_CHOICES = (10, 25, 50, 100, 250, 500, 1000, 2000)


def _user_blob(user) -> dict:
    """The user's prefs dict, or {} if the user is anonymous / lacks a profile."""
    if user is None or not getattr(user, "is_authenticated", False):
        return {}
    prof = getattr(user, "profile", None)
    return prof.prefs if prof else {}


def _tenant_blob(tenant) -> dict:
    """Tenant prefs blob, or {} if no tenant."""
    if tenant is None:
        return {}
    return getattr(tenant, "prefs", {}) or {}


def defaults() -> dict[str, Any]:
    """:data:`DEFAULTS` with what this install sets for everybody."""
    from core.models import DeploymentSettings

    ds = DeploymentSettings.load()
    return {**DEFAULTS, **{key: getattr(ds, field) for key, field in INSTALL.items()}}


def get(user, key: str, *, tenant=None) -> Any:
    """Return the effective value for ``key`` for this user + tenant.

    Lookup order: user blob → tenant blob → the install's → :data:`DEFAULTS`. The user
    overrides the tenant default for them specifically; the tenant default
    overrides the global baseline for users who haven't customised.
    """
    if key not in DEFAULTS:
        raise KeyError(f"unknown preference key: {key!r}")
    ub = _user_blob(user)
    if key in ub:
        return ub[key]
    tb = _tenant_blob(tenant)
    if key in tb:
        return tb[key]
    return defaults()[key] if key in INSTALL else DEFAULTS[key]


def get_page_size(user, tenant=None) -> int:
    """Convenience for paginator views: clamp to PAGE_SIZE_CHOICES."""
    value = get(user, "page_size", tenant=tenant)
    try:
        value = int(value)
    except (TypeError, ValueError):
        return DEFAULTS["page_size"]
    return value if value in PAGE_SIZE_CHOICES else DEFAULTS["page_size"]


#: The strftime pattern of each ``DeploymentSettings.DATE_FORMAT_CHOICES``
#: key - the server's twin of ``frontend/src/lib/datetime.ts``.
DATE_STRFTIME = {
    "YYYY-MM-DD": "%Y-%m-%d",
    "DD.MM.YYYY": "%d.%m.%Y",
    "DD/MM/YYYY": "%d/%m/%Y",
    "MM/DD/YYYY": "%m/%d/%Y",
    "DD MMM YYYY": "%d %b %Y",
}


def format_day(day, prefs) -> str:
    """A calendar date in ``prefs["date_format"]`` (``datetime_prefs``), ISO
    for an unknown one. A date has no instant, so no timezone applies."""
    return day.strftime(DATE_STRFTIME.get((prefs or {}).get("date_format"), "%Y-%m-%d"))


def datetime_prefs(user, tenant=None) -> dict:
    """The EFFECTIVE date/time display settings for this user + tenant:
    ``{"date_format", "time_style", "timezone"}``.

    Resolution per key: the user's pref when it is a *valid* explicit value -
    "auto" (the default), an unknown format, or a bogus timezone all fall
    through to the tenant-effective value
    (:func:`core.effective_settings.effective_datetime_values`, i.e. the
    tenant's override group or the deployment default). Invalid stored values
    degrade instead of erroring, matching :func:`get_page_size`.

    Without a timezone of their own choosing, a person has the one their
    browser had last, unless the tenant or install shows one to everybody.
    """
    from zoneinfo import ZoneInfo

    from core.effective_settings import effective_datetime_values, one_timezone
    from core.models import DeploymentSettings

    out = effective_datetime_values(tenant)
    date_formats = {key for key, _ in DeploymentSettings.DATE_FORMAT_CHOICES}
    df = get(user, "date_format", tenant=tenant)
    if df in date_formats:
        out["date_format"] = df
    style = get(user, "time_style", tenant=tenant)
    if style in {"24h", "12h"}:
        out["time_style"] = style
    tz = get(user, "timezone", tenant=tenant)
    if tz in (None, "", "auto") and not one_timezone(tenant):
        tz = getattr(getattr(user, "profile", None), "browser_timezone", "")
    if isinstance(tz, str) and tz and tz != "auto":
        # resolve_timezone accepts legacy names (Europe/Kiev → Europe/Kyiv),
        # so a pref stored before a zone was renamed still applies.
        from core.timezones import resolve_timezone

        canonical = resolve_timezone(tz)
        if canonical:
            out["timezone"] = canonical
    return out


class Clock:
    """Days and times the way one reader sees them on the pages: their date
    format, clock and timezone (:func:`datetime_prefs`). Without a user, the
    tenant's. A moment names its zone: what is written here is read away from
    the pages, and passed on to people elsewhere."""

    def __init__(self, user=None, tenant=None):
        import datetime as dt
        from zoneinfo import ZoneInfo

        from core.effective_settings import effective_datetime_values

        self.prefs = (effective_datetime_values(tenant) if user is None
                      else datetime_prefs(user, tenant))
        try:
            self.zone = ZoneInfo(self.prefs.get("timezone") or "UTC")
        except Exception:  # noqa: BLE001 - a broken setting prints UTC
            self.zone = dt.UTC

    @property
    def zone_name(self) -> str:
        return str(self.zone).replace("_", " ")

    def day(self, value) -> str:
        """A date, or the day a moment falls on for the reader."""
        if value is None:
            return ""
        if hasattr(value, "astimezone"):
            value = value.astimezone(self.zone)
        return format_day(value, self.prefs)

    def _time(self, when, seconds=False) -> str:
        if self.prefs.get("time_style") == "12h":
            return when.strftime("%-I:%M:%S %p" if seconds else "%-I:%M %p")
        return when.strftime("%H:%M:%S" if seconds else "%H:%M")

    def _named(self, said: str, when) -> str:
        zone = when.strftime("%Z")
        # A zone without letters of its own says its offset: "UTC+0545".
        return f"{said} {zone if zone[:1].isalpha() else f'UTC{zone}'}"

    def time(self, when, *, seconds=False) -> str:
        """The time of day alone, without a zone: for lists of moments."""
        return self._time(when.astimezone(self.zone), seconds)

    def at(self, when) -> str:
        """"2026-12-23 23:00 CET"."""
        if when is None:
            return ""
        when = when.astimezone(self.zone)
        return self._named(f"{format_day(when, self.prefs)} {self._time(when)}", when)

    def span(self, start, end=None) -> str:
        """"2026-12-23 23:00 to 00:00 CET": the day of the end only when it is a
        day or more later."""
        if start is None or end is None:
            return self.at(start or end)
        a, b = start.astimezone(self.zone), end.astimezone(self.zone)
        first = f"{format_day(a, self.prefs)} {self._time(a)}"
        far = (end - start).total_seconds() >= 86400
        last = f"{format_day(b, self.prefs)} {self._time(b)}" if far else self._time(b)
        return self._named(f"{first} to {last}", b)


#: What the pages say their computer's timezone is, with ``/api/me/``.
TIMEZONE_HEADER = "HTTP_X_DANBYTE_TIMEZONE"


def note_browser_timezone(request) -> None:
    """Keep the timezone the signed-in person's browser says it has. A script
    with a token has no computer of theirs."""
    from core.timezones import resolve_timezone

    from .last_seen import _session_user
    from .models import UserProfile

    said = request.META.get(TIMEZONE_HEADER, "")
    if not said or len(said) > 64 or "HTTP_AUTHORIZATION" in request.META:
        return
    profile = getattr(request.user, "profile", None)
    zone = resolve_timezone(said)
    if profile is None or not zone or zone == profile.browser_timezone:
        return
    if _session_user(request) is None:
        return
    UserProfile.objects.filter(pk=profile.pk).update(browser_timezone=zone)
    profile.browser_timezone = zone


def set_user(user, key: str, value: Any) -> None:
    """Write ``key`` on the user's profile prefs blob and save it."""
    if key not in DEFAULTS:
        raise KeyError(f"unknown preference key: {key!r}")
    prof = user.profile
    blob = dict(prof.prefs or {})
    if value is None:
        blob.pop(key, None)
    else:
        blob[key] = value
    prof.prefs = blob
    prof.save(update_fields=["prefs"])


def set_tenant(tenant, key: str, value: Any) -> None:
    """Admin write: ``key`` on the tenant's prefs blob."""
    if key not in DEFAULTS:
        raise KeyError(f"unknown preference key: {key!r}")
    blob = dict(tenant.prefs or {})
    if value is None:
        blob.pop(key, None)
    else:
        blob[key] = value
    tenant.prefs = blob
    tenant.save(update_fields=["prefs"])
