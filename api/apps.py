from django.apps import AppConfig


class ApiConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "api"

    def ready(self):
        # OpClass is the outermost part of an indexed expression, as
        # django.contrib.postgres (not installed) registers it: otherwise the
        # opclass lands inside the expression's parentheses - ``((cidr)::inet
        # inet_ops)`` - and the prefix GiST index (#484) is a syntax error.
        from django.contrib.postgres.indexes import OpClass
        from django.db.models import OrderBy
        from django.db.models.functions import Collate
        from django.db.models.indexes import IndexExpression

        IndexExpression.register_wrappers(OrderBy, OpClass, Collate)

        # Register built-in round-trip import/export handlers, then let any app
        # (in-tree or a 3rd-party package in INSTALLED_APPS) contribute its own
        # by shipping an ``io.py`` that calls ``api.io.register_io``.
        from django.utils.module_loading import autodiscover_modules

        # Signals register on import.
        from . import applications, dependencies, io, signals  # noqa: F401

        applications.connect_signals()
        # The stored list summaries follow their sources (#527, #535).
        from . import summary_hooks

        summary_hooks.connect()
        from . import software_services

        software_services.connect_signals()
        from . import flow_requirements

        flow_requirements.connect_signals()
        from . import floor_plan_snapshots

        # A live view following an area keeps its crop when the area goes.
        floor_plan_snapshots.connect_signals()
        io.register_builtins()
        from . import bulk_runs, io_runs, renumber_runs  # noqa: F401 - register their runs

        renumber_runs.connect_signals()

        # A contact linked to an account follows its name and email.
        from . import contact_people

        contact_people.connect_signals()
        autodiscover_modules("io")
        # The global search index follows every indexed model's saves/deletes.
        from .search_index import connect_signals

        connect_signals()
        # A generated 3D model's layout follows its type's templates (#544).
        from . import model_generated

        model_generated.connect_signals()
        # ... and its tenant's port parts.
        from . import port_parts

        port_parts.connect_signals()
        # The devices on a deleted tray stay up, under the ceiling.
        from . import mounting

        mounting.connect_signals()
        # Stored cable routes go out of date when their tiles or trays move.
        from . import cable_routing

        cable_routing.connect_signals()
        # A cable's automatic ways through racks follow its ends.
        from . import cable_ways

        cable_ways.connect_signals()
        # Lanes whose last tray goes count as unused from then.
        from . import tray_lanes

        tray_lanes.connect_signals()
        # A site's default tray type isn't every site's when the site goes.
        from . import tray_types

        tray_types.connect_signals()
        # A stack's auto-connect cables follow its members (api.stack_cables).
        from . import stack_cables

        stack_cables.connect_signals()
        # A station and an I/O system are where their controller is.
        from . import controller_site

        controller_site.connect_signals()
        # The `tunnels` block of a device or VM render: each tunnel end with
        # its far end(s) resolved, WireGuard keys and ports included.
        from .export_templates import register_context_provider
        from .wireguard import tunnels_by_interface_context, tunnels_context

        register_context_provider("tunnels", tunnels_context)
        register_context_provider("tunnels_by_interface", tunnels_by_interface_context)
