---
icon: lucide/puzzle
---

# Plugins: how to write one

A plugin is a Python package that runs inside Danbyte. It can add models, API, checks, pages and more without a change in Danbyte and without building the frontend. To install one, see [Plugins](../getting-started/plugins.md).

It has full access to Django. The loader checks its version, and leaves out one that is broken, so it can't stop Danbyte from starting. An uploaded archive is unpacked into `DANBYTE_PLUGIN_DIR`, with limits for paths, size and number of files, and its module is written to `installed.json`.

## Anatomy of a plugin

!!! tip "Start from the template"
    Don't build this layout by hand - clone
    [danbyte-net/danbyte-plugin-template](https://github.com/danbyte-net/danbyte-plugin-template),
    a working starter with a model, API, monitoring check, automation hook,
    and server-driven UI already wired. Rename the package and go.

A plugin package looks like a small Django app plus one registration module:

```
danbyte_acme_plugin/
├── __init__.py
├── apps.py            # DanbytePluginConfig subclass (metadata)
├── danbyte_plugin.py  # THE registration entry point (autodiscovered)
├── models.py          # your domain models (optional)
├── migrations/
├── serializers.py     # DRF serializers (optional)
├── viewsets.py        # DRF viewsets (optional)
├── api_urls.py        # mounted at /api/plugins/<slug>/ (optional)
└── checks.py          # monitoring check kinds (optional)
```

### `apps.py` - metadata

Subclass `plugins.base.DanbytePluginConfig` instead of `AppConfig`. The extra
attributes are read by the loader **at settings-import time**, so `apps.py` and
the package `__init__` must be *import-safe* - no model imports at module top
level (the same rule Django already imposes on `apps.py`).

```python
from plugins.base import DanbytePluginConfig

class AcmePluginConfig(DanbytePluginConfig):
    name = "danbyte_acme_plugin"       # the Django app path
    verbose_name = "Acme Plugin"
    slug = "acme"                       # /api/plugins/acme/ + /p/acme/… + nav
    version = "1.0.0"
    author = "Acme Corp"
    description = "Adds Acme widgets."
    min_version = "0.8.0"              # Danbyte version window (inclusive)
    max_version = None
    default_enabled = True             # active unless a tenant/deployment turns it off
```

### `danbyte_plugin.py` - the registration entry point

`plugins.apps.PluginsConfig.ready()` autodiscovers this module in every
installed plugin (the same idiom as `api/apps.py`'s `autodiscover_modules`). It
runs after all core apps are ready, so calling the core registration hooks is
safe. Do **all** your registrations here (or in modules it imports).

## What a plugin can register

| Capability | Hook | Result |
|---|---|---|
| Domain model | `auth_api.object_types.register_object_type("app.Model", "Label", "Group")` | RBAC (default-closed) + import/export + webhook/automation eventing |
| Custom fields | mix `core.models.CustomFieldsMixin` into the model | auto-appears in `/api/customization/meta/` |
| Tags | mix `core.models.TaggableMixin` into the model | tag support, no extra call |
| Object-reference target | `customization.object_registry.register_reference_model(ReferenceModel(...))` | custom fields can point at your model |
| Audit / change log | `audit.register_audited_model("app.Model", bookkeeping=("last_sync_at",))` | create/update/delete recorded; `bookkeeping` names the columns the plugin writes for itself, which are [no change](../features/change-log.md#syncs-and-polls) |
| REST API | ship `api_urls.py` | mounted at `/api/plugins/<slug>/` |
| Automation runner | `integrations.providers.register_automation_provider(kind, runner)` | new deploy target kind |
| Import source | `integrations.providers.register_import_source(kind, handler)` | new importer |
| Notification channel | `integrations.providers.register_notification_channel(kind, sender)` | new alert transport |
| Monitoring check kind | `@danbyte_checks.base.register` on a `Checker` | validates + runs via core & Outposts |
| Secret store | `monitoring.secret_store.register_secret_store(kind, label, factory, fields=…)` | selectable under [**Settings → Security → Secret store**](../reference/app-settings.md#security-secrets) with its own fields |
| Nav item | `plugins.ui_registry.register_nav_item(NavItemSpec(...))` | sidebar entry (RBAC-gated) |
| Menu section | `plugins.ui_registry.register_nav_section(NavSectionSpec(...))` | optional: where a section of your nav items sits |
| Page (list/detail) | `plugins.ui_registry.register_page(PageSpec(...))` | server-driven page at `/p/<slug>/…` |
| Dashboard panel | `plugins.ui_registry.register_dashboard_panel(PanelSpec(...))` | dashboard tile |

### Models, API, RBAC

Registering the object type is what makes your model **default-closed** - every
action then demands a `<model_name>.*` grant. Reuse
`api.viewsets.TenantScopedViewSet` for a tenant-scoped, RBAC-enforced CRUD
viewset, and `plugins.viewsets.PluginEnabledMixin` (set `plugin_slug`) so the
viewset 404s when the plugin is disabled for the active tenant.

```python
# viewsets.py
from api.viewsets import TenantScopedViewSet
from plugins.viewsets import PluginEnabledMixin
from .models import Widget
from .serializers import WidgetSerializer

class WidgetViewSet(PluginEnabledMixin, TenantScopedViewSet):
    plugin_slug = "acme"
    queryset = Widget.objects.all()
    serializer_class = WidgetSerializer
```

Every routed list viewset also gets **table columns for free**: the list
page's Columns menu offers each field its list serializer returns (see
`GET /api/list-fields/` in the [API reference](../reference/api.md)). Two
serializer knobs keep that honest:

- `@detail_only(default)` from `api.serializers` on a `get_*` method that only
  the detail page needs - on a list it returns `default` without running, and
  the field is not offered as a column (it would read 0 on every row).
  Branching on `view.action == "list"` by hand is rejected by a test. Off the
  list, a `<field>_annotated` value on the row wins over the getter, so a
  detail viewset can annotate the figure (as `api.detail_counts` does for
  the device and VM tab counts) and the getter's own query runs only for a
  row read without it.
- `list_columns_exclude = ("field", …)` on the serializer for real fields that
  are render settings, flags or sets of figures rather than something to read
  in a table - and for a getter that answers only for a single object
  (`isinstance(self.instance, …)`, kept where the serializer is also nested
  `many=True`), which reads 0 on a list. A test rejects such a getter that is
  in neither place.

A nested list of records none of which has a name (a circuit's terminations)
is not offered either, and the table drops a column whose values render no
text on the rows it has seen.

To add a column, add the field to the list serializer (with the joins that
keep the list at a fixed number of queries) - the table picks it up.

!!! warning "Tenant isolation is a hard boundary"
    Scope every queryset to the active tenant (the base does this) and never
    trust a client-supplied id to belong to the current tenant. New endpoints
    are default-closed; only use `AllowAny` for an explicitly public flow.

### Server-driven UI (no plugin JavaScript)

The frontend renders plugin UI from metadata - you ship **no** React. Register
a `NavItemSpec`, `PageSpec` (list or detail, with `columns`/`fields`/`tabs`),
and optional `PanelSpec`; the generic renderer builds the standard
`DataTable` / `DetailShell` from them, served under the reserved `/p/<slug>/…`
route. Nav items carry an `object_type`/`perm` so they're hidden from users who
can't view the target, exactly like core nav.

#### Where a menu entry sits

Nav items are grouped by their `section`. The standard menu is one list and shows
them in order. The [side panel menu](../features/preferences.md#side-panel)
has a bottom part, and what is set up once and rarely opened can ask to start
there, with Governance and Admin:

```python
from plugins.ui_registry import (
    NavItemSpec, NavSectionSpec, register_nav_item, register_nav_section,
)

# A single page, as a row of its own at the bottom.
register_nav_item(NavItemSpec(
    plugin="acme", title="On call", url="/p/acme/on-call", icon="phone",
    section="Acme", object_type="oncall", bottom=True,
))

# Or the whole section, named as your items name it.
register_nav_section(NavSectionSpec(plugin="acme", title="Acme", bottom=True))
```

`bottom` is `False` unless you set it, and takes only `True` or `False`:
anything else stops the plugin from loading, with its name in the error. It is
where the entry starts out - people [arrange their own
menu](../features/preferences.md#sidebar), and that wins. The bottom
is short: use it for one entry, not for a plugin's main pages.
`GET /api/plugins/ui/` returns it as `bottom` on each `nav` item and, for
sections, in `sections`.

See the bundled reference plugin `danbyte_example_plugin/` - it exercises every
capability above and is the recommended starting point.

## How it fits together

- **Discovery** - `danbyte/plugin_loader.py` runs at settings-import time,
  reads each plugin's metadata, version-gates against `danbyte.__version__`
  (`packaging`), and appends the compatible ones to `INSTALLED_APPS`. The
  framework app (`plugins`) is appended last so its `ready()` autodiscovers
  every plugin's `danbyte_plugin` module after all apps have loaded.
- **Inventory** - `GET /api/plugins/` lists installed plugins, their state, and
  unapplied migrations. `GET /api/plugins/ui/` returns the nav/pages/panels for
  the plugins enabled in the caller's tenant.
- **Enablement** - `plugins.PluginConfig` stores per-tenant/deployment
  enable state; `plugins.resolve.plugin_enabled()` resolves the cascade
  (tenant → deployment default → `default_enabled`). See
  [Tenant settings](tenant-settings.md).
- **Service control** - applying a plugin (migrate + restart) and restarting
  services reuse the upgrade flow's detached `systemd-run --user` mechanism;
  these actions are **superuser only**.
