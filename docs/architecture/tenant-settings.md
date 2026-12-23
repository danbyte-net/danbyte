# Tenant settings - global defaults, per-tenant overrides

How settings split between the **deployment** (one install, all tenants) and a
**tenant** (its own slice), and how per-tenant LDAP login works.

## The model

Two settings stores:

| Store | Scope | Holds |
|---|---|---|
| `DeploymentSettings` (`core/models.py`, singleton `pk=1`) | whole install | SMTP defaults ([Settings → Email → Delivery → Mail server](../reference/app-settings.md#email-server)) and Danbyte's own address `public_base_url` ([Settings → Network → Address of Danbyte](../reference/app-settings.md#network-address)), deployment LDAP ([Settings → Sign-in → LDAP → LDAP server](../reference/app-settings.md#sign-in-ldap)), updates/release repo, proxy/timeouts ([Settings → Network → Notification channels](../reference/app-settings.md#network-proxy)), drift scheduler, retention, deployment name, branding (`favicon`, `login_logo`), faceplate knobs and `port_count_virtual` ([Settings → Devices & maps → Devices → Port counting](../reference/app-settings.md#devices-port-counting)) - plus the **defaults** for every overridable group |
| `TenantSettings` (`core/models.py`, OneToOne per tenant) | one tenant | overrides for **Email/SMTP**, **LDAP/AD**, **device fields**, **object numbers** (human-IDs), **Delegation** (site-editor delegation), **Site separation** (`enhanced_site_separation`, `allow_site_settings`, `people_visibility`: `tenant` or `site`, [whose names people see](../access/site-separation.md#names-of-colleagues); `people_pages`: whether names lead to [people's pages](../features/people-pages.md) - its own `override_separation` toggle, like the floor-plan popover group), **Date & time** (`date_format`, `time_style`, `display_timezone` - its own `override_datetime` toggle), **Topology card lines** (`topology_card_fields`, `topology_card_role_overrides` - its own `override_topology_card` toggle; [Settings → Devices & maps → Topology → Card lines](../reference/app-settings.md#devices-card-lines)) - plus tenant-only fields with no deployment default, such as `default_topology_view` (the saved view a bare `/topology/map` opens; `SET_NULL` when the view is deleted; written through `/api/topology-views/default/`) and the rack capacity levels `capacity_warn_pct` / `capacity_critical_pct` (80 / 95; [Settings → Devices & maps → Devices → Rack capacity](../reference/app-settings.md#devices-rack-capacity)), and `sites_may_send` (on; [Settings → Sites & people → Deliveries](../reference/app-settings.md#people-deliveries): whether sending a [delivery](../features/deliveries.md#rights) needs rights at the destination), and `change_sets_need_approval` (off; [Settings → Changes → Approval rules](../reference/app-settings.md#changes-approval-rules): whether a second person must [approve](../features/change-sets.md#approval) a change set before it is merged), and `max_token_mode`, `max_script_mode`, `max_agent_mode` (`full`; [Settings → Changes → Changes by tokens, scripts and assistants](../reference/app-settings.md#changes-write-mode): the most each may do, `full`, `propose` or `read`, over its own [mode](../features/change-sets.md#propose-only)) |
| `SiteSettings` (`core/models.py`, OneToOne per site) | one site | **Email/SMTP only (v1)** - site-local relay + From address, for orgs whose sites run their own IT. Gated by `allow_site_settings` + site-admin qualification (`core/site_settings.py`) |

Each group on `TenantSettings` carries an `override_*` toggle. **Off (and no
row at all) = inherit the deployment default.** Field names mirror
`DeploymentSettings` exactly, so consumers (`build_email_connection`, the LDAP
backend builder, the sharing gates) accept either object unchanged.

Resolution lives in `core/effective_settings.py`:
`effective_email(tenant, site=None)` / `effective_sharing(tenant)` /
`effective_separation(tenant)` / `effective_datetime(tenant)` return the most specific row whose toggle is on,
else `DeploymentSettings.load()`.
`human_ids_enabled(tenant)` and `effective_device_fields(tenant)` return the
value itself; each has its own toggle (`override_human_ids`,
`override_device_fields`). Until 0.22 they shared `override_ui`: a write to
it still sets both, and it reads as on when both are.
(`separation_enabled(tenant)` is the bool shortcut the RBAC fencing reads -
see [Enhanced site separation](../access/site-separation.md). Within one HTTP
request it is read once and kept in the per-request RBAC memo; saving either
settings row drops it, so a change made mid-request is seen by the next check.)
`port_count_virtual(tenant)` - whether
[port utilization](../dcim/devices.md#what-counts-as-a-port) counts virtual
interfaces - returns the deployment value: it has no tenant override yet, but
every consumer (the device and stack cards, the roll-up, spec sheets, the
alert sweep) asks through it with the tenant in hand, so one can be added
without touching them.
`capacity_thresholds(tenant)` returns the rack capacity levels as
`{"warn", "critical"}` percentages, 80 / 95 without a row. `/api/me/` serves
them as `capacity_thresholds`; the SPA hands them to
`lib/rack-capacity.ts` as it loads, so the racks table, the rack page, floor
plans, the 3D room and the site Capacity tab all colour at the same levels.
`coverage_warning_days(tenant)` returns the support-coverage warning window
(`coverage_warning_days`, 90 without a row): coverage ending within it reads
as Expiring ([support coverage](../features/support-coverage.md)).
`cable_length_rules(tenant)` returns how a floor-plan route becomes a cable
length - `{"slack_pct", "service_loop_mm", "step_mm",
"standalone_height_mm"}` from `cable_slack_pct`, `cable_service_loop_mm`,
`cable_length_step_mm` and `cable_standalone_height_mm` (10 / 0 / 500 / 0
without a row; [Settings → Devices & maps → Floor plans → Cable lengths](../reference/app-settings.md#devices-cable-lengths);
[stored routes and lengths](../features/floor-plans/cables.md#lengths)).
`cable_ways_mode(tenant)` returns `"propose"` (the default, no row) or
`"record"` from `cable_ways_mode`: whether a cable's
[way through a rack](../dcim/racks/cables.md#cable-ways) waits to be accepted or
is recorded when the cable's ends are set ([Settings → Devices & maps → Floor plans → Cable routes](../reference/app-settings.md#devices-cable-routes)).
`document_extra_extensions` is the tenant's own list of
[document file types](../features/documents.md#file-types) on top of the
built-in ones (tenant only, empty without a row; [Settings → General → Document file types](../reference/app-settings.md#general-file-types)). `api.document_files.allowed_extensions(tenant)` reads it
and drops any refused type, so a row written past the serializer's validation
still never lets an executable or script in. The GET payload carries the
built-in list as `document_builtin_extensions`.
`config_retention_days` and `config_retention_versions` (tenant only, both
null without a row or when cleared - keep everything; [Settings → Devices & maps → Devices → Saved device configs](../reference/app-settings.md#devices-saved-configs)) bound the
[stored device config](../features/stored-configs.md#retention) versions:
older than N days, beyond N per device, or either. `prune_stored_configs`
(in the nightly `danbyte-prune` unit) reads them per tenant through
`integrations.stored_configs.prune`, and never deletes a device's newest
version.
The PDF report cover's look is per tenant only (no deployment layer):
`report_cover_style` (`waves`/`plain`/`upload`/`none`; `upload` needs an
image), the colours `report_cover_horizon`, `report_cover_wave` and
`report_cover_crest` (`#rrggbb`, default `#063d66`/`#0b6fb0`/`#ffffff`), and
the image itself in `report_cover_image` (bytes, with
`report_cover_image_type`) - kept in the row rather than under `/media/`,
which is served without a session. `api/report_cover.py` reads them
(`look_for`) and lays out the cover; `api/report_background.py` colours the
greyscale wave still (`api/report_assets/`) with a gradient map and caches
the page JPEG under `MEDIA_ROOT/cache/report-covers/`; see
[PDF reports](../features/reports.md#cover-page). The change log records the
image as its size and a short SHA-256, never the bytes.

**Topology card lines have two more layers below the tenant.** What a device
card on the topology Diagram shows under its name is an ordered list of keys
from `core.deployment.TOPOLOGY_CARD_FIELDS` (`status`, `monitor`,
`primary_ip`, `secondary_ip`, `oob_ip`, `loopback`, `serial`, `asset_tag`,
`device_type`, `manufacturer`, `platform`, `software_version`,
`warranty_end`, `role`, `description`, `cluster`, `virtual_chassis`,
`region`, `site`, `location`, `room`, `rack`, `cabinet`, `tags`, plus
`cf_<key>` for device custom fields), at most 8. `status` and
`monitor` draw the pill in the card's corner rather than a line.
The global and per-role lists are edited under [**Settings → Devices & maps → Topology →
Card lines**](../reference/app-settings.md#devices-card-lines) (both tiers, the tenant one inheriting until its switch is on).
`effective_topology_card(tenant)` returns `{fields, role_overrides, source}`
from the tenant row when `override_topology_card` is on, else the deployment
row; a tenant override replaces the global and per-role lists wholesale.
`resolve_card_fields(device, eff, view_fields=None)` then picks, first hit
wins:

1. the device's own `Device.topology_card` (the device form's **Topology
   card** section, or **Card lines…** on a Diagram card);
2. the saved view's list, `state.filters.diagram.fields` (the Diagram's
   **Display** popover), sent to `/api/topology/` as `card_fields`;
3. the device role's list, keyed `role:<slug>` in `role_overrides`;
4. the effective global list (`source` `tenant` or `deployment`);
5. the built-in default: monitoring pill, IP, Loopback, Serial (`source`
   `default`).

Null (or an absent role key) inherits the next level; `[]` means **name
only** and is allowed at every level. Writes refuse unknown keys and lists
over 8 with a field error; reads drop keys the vocabulary no longer knows,
and a list that loses every key inherits rather than turning into name only.
That holds on every endpoint that carries the lists, the generic
`/api/tenant-settings/` included, so a payload read and written straight
back is never refused.

**Date & time has a third, per-user layer.** `auth_api.user_prefs` carries
`date_format` / `time_style` / `timezone` prefs whose default is `"auto"` =
inherit the tenant-effective value; `datetime_prefs(user, tenant)` resolves
the full cascade (user → tenant → deployment; a blank stored timezone falls
back to the server's `TIME_ZONE`). For the timezone, the browser's comes
between: `useMe()` sends it as `X-Danbyte-Timezone` with `/api/me/`, which
keeps the last one in `UserProfile.browser_timezone` (session requests only)
for mails and exports. `one_timezone` on the tenant or deployment row skips
it: one zone for everybody. `effective_datetime_values(tenant)` never asks a
person and is for reports, digests and channel messages. `/api/me/` exposes the **resolved** values
as `datetime` - the SPA's single read point for date/time formatting
(`frontend/src/lib/datetime.ts`, `useDateFormat()`).

A time somebody acts on goes through `formatSpan()` (or `zoneSaid()`), which
adds *Kyiv time* when the zone shown isn't the computer's, and nothing when it
is. In messages, `auth_api.user_prefs.Clock` names the zone every time.

**Nothing formats a date on its own.** `new Date(x).toLocaleString()` renders
in the *browser's* timezone, which is a different instant from every other
screen. Reach for `TimeCell`, the `useDateFormat()` hook, or the plain
helpers; `formatCustom(value, opts)` takes Intl options of your own (a chart
axis wants `14:00`, not a full timestamp) and still applies the effective
timezone. A test (`frontend/src/lib/-raw-dates.test.ts`) fails the build if a
raw call comes back.

**What site email affects (v1)** - only sends that are about a single
site-bound object resolve the site layer: per-object monitoring alerts and
prefix-utilization warnings (`notify_event(..., site_id=…)`), plus the
per-site test-email endpoint. Batched change digests, sign-in/MFA codes, and
invites stay on the tenant/deployment relay - a digest mixes sites and login
happens before any site is known. Site SMTP hosts are SSRF-guarded like
tenant ones (`build_email_connection`).

**Who is a site admin** - tenant admins always; otherwise `allow_site_settings`
must be on and the user either holds a `sitesettings` change grant scoped to
the site (grantable to users or groups - build a "Site X admins" group) or is
a site editor there. Holding only the `sitesettings` grant does NOT make
someone an infrastructure editor (it's excluded from `editable_sites`).
Deployment-only groups (updates, public URL, proxy, drift, retention) have no
tenant counterpart by design - updates patch the shared process.

## Branding

`deployment_name` (blank = `"Danbyte"`) drives the sidebar header, the browser
tab **title**, and the login page. The tab **icon** is the `favicon` image:
blank = the shipped default (the blue Danbyte "D", `frontend/public/favicon.*`),
else the uploaded file served from media. Both live on `DeploymentSettings` and
are set from [Settings → General](../reference/app-settings.md#general) → **Identity** (`users.manage`). The favicon
uploads via `POST /api/deployment/favicon/` (multipart; `DELETE` clears it) -
only Pillow-decodable raster images are accepted, which rules out SVG so no
active content lands on the media origin. `me_json` returns `favicon_url`
(null = default) and the SPA swaps the `<link rel="icon">` href at runtime
(`__root.tsx`), the same pattern that brands the tab title from
`deployment_name`.

The **login-page logo** works the same way: `login_logo` on
`DeploymentSettings`, uploaded via `POST /api/deployment/logo/` (multipart
`logo`; `DELETE` clears; raster only, max 2 MB / 2400px), shown above the
sign-in form. Blank = the bundled Danbyte wordmark
(`frontend/public/branding/logo-full*.png`, one variant per theme). Branding -
name, favicon and logo - also rides the **anonymous** `me_json` answer, since
the login page shows it before anyone signs in.

## Sessions

Two deployment-wide session controls live on `DeploymentSettings` and are set
from [**Settings → Security → Sessions**](../reference/app-settings.md#security-sessions) (`users.manage`):

- **Idle timeout** (`session_idle_timeout_minutes`, `0` = off). A rolling
  inactivity timeout: `core.middleware.SessionIdleTimeoutMiddleware` moves each
  authenticated session's expiry to "now + timeout", so a session untouched for
  the configured span is signed out. The expiry is only rewritten once it has
  drifted by a minute, so a page load's burst of API calls writes the session
  row once rather than once per call; a session can end up to a minute early,
  and a lowered timeout shortens a longer expiry on the next request. Signing
  in sets the first expiry (`core.middleware.start_idle_window`, on
  `user_logged_in`), so a session's first request writes nothing either. The value is cached for ~60s (cleared on
  save) to keep it off the hot path; API-token requests carry no session and are
  unaffected.
- **Sign everyone out** (`POST /api/deployment/end-all-sessions/`). Deletes every
  `django_session` row - an emergency "log everyone out" switch after a
  suspected compromise or a permissions overhaul. It signs the caller out too;
  API tokens keep working.

## Plugins & service control

Plugins follow the same tiering. A plugin is **installed** deployment-wide (a
package in `PLUGINS`, applied on restart), then **enabled/disabled** per scope:
`plugins.PluginConfig` holds a row per `(tenant, plugin)` - a NULL-tenant row is
the deployment default - and `plugins.resolve.plugin_enabled()` resolves the
cascade (tenant row → deployment default → the plugin's `default_enabled`).
Tenant admins toggle their tenant (`PATCH /api/plugins/<slug>/config/` scope
`tenant`, `can_manage_admin`); the deployment default is `can_manage_deployment`.
**Service control** (restart units, apply plugin migrations) is stricter still -
**superuser only**, since it restarts production processes. See
[Plugins](plugins.md).

## Two admin tiers

| Tier | Gate | Surfaces |
|---|---|---|
| **Tenant admin** | `can_manage_admin(user, tenant)` - a `users.manage`/user-change grant *narrowed to the tenant* suffices | the settings of the tenant, on every card that has them. API: `/api/tenant-settings/*` |
| **Deployment admin** | `can_manage_deployment(user)` - superuser, global `users.manage`, or a user-change grant with **no** tenant narrowing | the settings for all tenants. API: `/api/deployment/*`, `/api/system/*`, `/api/identity-providers/` |

`me_json` exposes both flags (`can_manage_users`, `can_manage_deployment`);
the SPA shows a card to whoever holds one of its levels
(`lib/settings-catalog.json`). For an administrator it also says `one_tenant`:
with a single tenant the cards leave out whom they are for.

## Per-tenant LDAP (the interesting part)

Login happens **before** a tenant is selected, so the backend resolves an
ordered **directory chain** (`ldap_directory_chain(username)`):

1. `user@corp.com` whose domain matches a tenant's **login domains** → only
   that tenant's directory, searched as `user`. The Django username keeps the
   full `user@domain` form - collision-proof against bare local names. A login
   domain may be claimed by **at most one tenant** deployment-wide (enforced in
   `TenantLDAPSettingsSerializer.validate`); otherwise routing would be
   ambiguous and a tenant could siphon another's `@domain` logins.
2. Otherwise: deployment directory first, then each overriding tenant
   directory ordered by tenant slug. First successful bind wins; local
   accounts still fall through to `ModelBackend`.

### Security invariants (`auth_api/ldap.py`)

- **Ownership anchor:** `UserProfile.ldap_source_tenant` records which tenant's
  directory owns an LDAP account (NULL = deployment directory / local).
- **Pre-bind guard** (before any directory I/O): a tenant directory may only
  match a username it owns or one that doesn't exist. It can never
  authenticate as a local user, a deployment-LDAP user, or another tenant's
  user - so a tenant admin pointing at a malicious directory can't impersonate
  anyone outside their tenant. The deployment directory keeps its historical
  "adopt a local account" semantics but refuses tenant-owned accounts.
- **Collision policy:** a new tenant-directory user whose bare username already
  exists elsewhere is rejected (logged to `danbyte.ldap`). Use login domains to
  avoid collisions entirely.
- **Membership:** a successful tenant-directory login grants
  `UserProfile.tenants` membership to **that tenant only**.
- **Group-mapping escalation guard:** `LDAPGroupMapping` now carries a nullable
  `tenant` FK (NULL = deployment mapping). A tenant-scoped mapping may only
  target an `auth.Group` whose enabled `ObjectPermission`s are all narrowed to
  exactly that tenant - enforced at mapping creation **and** re-checked at
  every group sync, so widening a group's permissions later can't be laundered
  through an old mapping into deployment-wide access.

## API summary

- `GET/PUT /api/tenant-settings/` - overrides + non-secret
  `deployment_defaults` for the UI's inherit summaries (tenant admin).
- `POST /api/tenant-settings/email/test/` - test through the *effective* SMTP.
- `GET/POST/DELETE /api/tenant-settings/report-cover/` - the report cover
  image (tenant admin): `POST` multipart `image` (PNG, JPEG or SVG, at most
  2 MB; an SVG is sanitised), `DELETE` removes it, `GET` serves it back
  sandboxed for the Settings preview. Both writes answer the tenant settings.
- `GET /api/device-fields/` - effective device-field visibility (any member).
- `GET /api/deployment/own-values/` - which tenants override each group, by name
- `GET/PUT /api/deployment/topology-card/` - deployment card lines
  (`can_manage_deployment`); `GET/PUT /api/tenant-settings/topology-card/` -
  this tenant's, with `override` and `deployment_defaults` (tenant admin);
  `GET /api/topology-card/` - the effective config (any member). Payload keys:
  `card_fields` (null on PUT resets to the built-in default), `is_default`,
  `role_overrides`, and the vocabulary `available`, `pills`, `defaults`,
  `max_fields`. The per-device list is `topology_card` on
  `PATCH /api/devices/<id>/` (`device.change`); a device clone carries it.
- `GET/PUT /api/tenant-settings/ldap/` + `test/`, `test-login/`, `groups/`,
  and `/api/tenant-ldap-group-mappings/` (tenant admin).
- Deployment endpoints unchanged in shape but now require
  `can_manage_deployment`.

## What emails use which relay

Alert/notification channels resolve via `channel.tenant`; MFA codes via the
user's `current_tenant` (best-effort - a user with no tenant yet gets the
deployment relay); invites and reset links via the inviting admin's active
tenant. Deep-link URLs always use the deployment `public_base_url`.

A tenant admin runs the tenant's relay and can read what passes through it,
so an MFA code, invite or reset link takes the tenant relay only when the
account works in that tenant alone and is no deployment admin
(`login_api.mail_tenant_for`). A superuser, a deployment admin, a
`grant_superuser` holder or anyone who also works in another tenant gets
them through the deployment relay - otherwise that tenant's admin could take
the account over from the relay's log.

That needs a deployment relay: a deployment SMTP host, or an `EMAIL_BACKEND`
that delivers (not console, locmem, dummy or file). Without one they fall
back to the tenant relay above, so an install that only set up tenant mail
keeps delivering them.
