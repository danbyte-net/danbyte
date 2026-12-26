"""Service control - restart Danbyte's systemd **user** units from the UI, and
apply plugin changes (migrate + restart).

The web process can't restart itself synchronously, so a restart launches a
detached transient unit (``systemd-run --user``) that waits briefly - letting
the triggering HTTP response flush - then ``systemctl --user restart`` the
requested units. This is the same mechanism the in-app upgrade uses
(``core/upgrade.py``); we reuse its ``_systemd_env`` so the web (service) context
can reach the user systemd bus.

Superuser-only at the API layer - restarting production services is high-stakes.
Never manages the database. The set of manageable units is configurable via
``settings.MANAGEABLE_SERVICES`` and filtered to units that actually exist.
"""
from __future__ import annotations

import os
import re
import subprocess
import uuid
from pathlib import Path

from django.conf import settings

from .upgrade import _systemd_env, _upgrade_running

RESTART_SCRIPT = settings.BASE_DIR / "scripts" / "danbyte-restart.sh"
APPLY_SCRIPT = settings.BASE_DIR / "scripts" / "danbyte-apply-plugins.sh"

WORKERS_UNIT = "danbyte-workers"
WORKER_MIN, WORKER_MAX = 1, 64

# key → {unit, label, core}. `core` units are what "Restart Danbyte" cycles.
# Overridable via settings.MANAGEABLE_SERVICES; only units that exist on the box
# are surfaced. Deliberately no database entry - never restart Postgres from here.
DEFAULT_MANAGEABLE_SERVICES: dict[str, dict] = {
    "web": {"unit": "danbyte-web", "label": "Web server", "core": True},
    "backend": {"unit": "danbyte-backend", "label": "Backend (dev runserver)", "core": True},
    "workers": {"unit": "danbyte-workers", "label": "Workers", "core": True},
    "fastlane": {"unit": "danbyte-fastlane", "label": "Checks under a minute", "core": False},
    "scheduler": {"unit": "danbyte-scheduler", "label": "Scheduler", "core": True},
    "ws": {"unit": "danbyte-ws", "label": "WebSocket", "core": True},
    "frontend": {"unit": "danbyte-frontend-prod", "label": "Web pages", "core": False},
    "frontend-dev": {"unit": "danbyte-frontend", "label": "Frontend (dev server)", "core": False},
    "docs": {"unit": "danbyte-docs", "label": "Docs", "core": False},
}


def _service_defs() -> dict[str, dict]:
    return getattr(settings, "MANAGEABLE_SERVICES", None) or DEFAULT_MANAGEABLE_SERVICES


def _unit_state(unit: str) -> tuple[str, bool]:
    """``(state, enabled)`` for a user unit: state is active | inactive |
    failed | missing | unknown (when systemd can't be reached); enabled says
    whether the unit is meant to run on this install - a dev box links the
    gunicorn and SSR units too but never enables them, and an inactive unit
    that is not enabled is not a fault."""
    try:
        result = subprocess.run(
            ["systemctl", "--user", "show", f"{unit}.service",
             "-p", "LoadState", "-p", "ActiveState", "-p", "UnitFileState"],
            capture_output=True, text=True, timeout=5, env=_systemd_env(),
        )
    except Exception:  # noqa: BLE001
        return "unknown", False
    props = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
    if result.returncode != 0 or not props:
        return "unknown", False
    if props.get("LoadState") == "not-found":
        return "missing", False
    enabled = props.get("UnitFileState", "") in {"enabled", "enabled-runtime", "static"}
    state = props.get("ActiveState", "").lower()
    if state in {"active", "activating", "reloading"}:
        return "active", enabled
    if state == "failed":
        return "failed", enabled
    if state in {"inactive", "deactivating"}:
        return "inactive", enabled
    return "unknown", enabled


def list_services() -> list[dict]:
    """The manageable units that exist on this box, with live state. A unit
    that is neither running nor enabled is listed as not in use rather than
    as a fault, and the UI offers no restart for it - starting gunicorn
    beside the dev runserver would have both bind :8000."""
    out: list[dict] = []
    for key, spec in _service_defs().items():
        state, enabled = _unit_state(spec["unit"])
        if state == "missing":
            continue  # not installed in this environment (dev vs prod differ)
        out.append(
            {
                "key": key,
                "unit": spec["unit"],
                "label": spec["label"],
                "core": bool(spec.get("core")),
                "state": state,
                "enabled": enabled,
                "in_use": state == "active" or enabled,
            }
        )
    return out


def _resolve_units(keys: list[str]) -> list[str]:
    defs = _service_defs()
    existing = {s["key"] for s in list_services()}
    return [defs[k]["unit"] for k in keys if k in defs and k in existing]


def _launch_detached(script, unit_args: list[str], *, extra_setenv: dict | None = None) -> bool:
    """Run ``script unit_args…`` in a detached transient user unit so it outlives
    the web restart. Returns True if systemd-run accepted the launch."""
    name = f"danbyte-svc-{uuid.uuid4().hex[:8]}"
    cmd = [
        "systemd-run", "--user", "--collect", "--unit", name,
        f"--setenv=DANBYTE_DIR={settings.BASE_DIR}",
    ]
    for k, v in (extra_setenv or {}).items():
        cmd.append(f"--setenv={k}={v}")
    cmd += ["bash", str(script), *unit_args]
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=15, env=_systemd_env()
        )
    except Exception:  # noqa: BLE001
        return False
    return result.returncode == 0


#: What a service action answers while an upgrade holds the units: the
#: upgrade stops and starts them itself, and a restart or a migrate in the
#: middle of it would run half-swapped code.
UPGRADE_BUSY = "An upgrade is running. It restarts the services when it is done."


def _upgrade_busy() -> dict | None:
    try:
        running = _upgrade_running()
    except Exception:  # noqa: BLE001 - an unreadable lock is not proof of idleness
        running = True
    if running:
        return {"ok": False, "busy": True, "detail": UPGRADE_BUSY, "units": []}
    return None


def restart_services(keys: list[str]) -> dict:
    """Restart the named service keys (detached). Returns what was launched."""
    if (busy := _upgrade_busy()) is not None:
        return busy
    units = _resolve_units(keys)
    if not units:
        return {"ok": False, "detail": "This service is not installed.", "units": []}
    ok = _launch_detached(RESTART_SCRIPT, units)
    return {"ok": ok, "units": units,
            "detail": "Restart scheduled." if ok else "Could not restart the service (no connection to systemd)."}


def restart_danbyte() -> dict:
    """Restart the core Danbyte units that are in use together - never
    starting the one this install does not run (gunicorn beside the dev
    runserver would have both bind :8000)."""
    core_keys = [s["key"] for s in list_services() if s["core"] and s["in_use"]]
    return restart_services(core_keys)


# ── Worker pool size ─────────────────────────────────────────────────────────
# The worker count is RQ_WORKERS in the danbyte-workers unit. We persist the
# desired value on DeploymentSettings and apply it by writing a systemd drop-in
# (RQ_WORKERS=N), reloading systemd, and restarting *only* the workers unit -
# which, unlike the web unit, can be restarted straight from the web process.

def _worker_dropin_path() -> Path:
    base = Path(os.path.expanduser("~/.config/systemd/user")) / f"{WORKERS_UNIT}.service.d"
    return base / "override.conf"


def _unit_worker_count() -> int | None:
    """The number the unit starts, whichever file sets it: the unit itself or
    a drop-in, also one made by hand. None when systemd can't tell."""
    try:
        out = subprocess.run(
            ["systemctl", "--user", "show", f"{WORKERS_UNIT}.service", "-p", "Environment",
             "--value"],
            capture_output=True, text=True, timeout=5, env=_systemd_env(),
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    found = re.findall(r"(?:^|\s)\"?RQ_WORKERS=(\d+)", out)
    return int(found[-1]) if found else None


def worker_config() -> dict:
    """The worker count in use + bounds + whether this environment manages it."""
    from core.models import DeploymentSettings

    managed = "workers" in {s["key"] for s in list_services()}
    return {
        "rq_workers": (managed and _unit_worker_count()) or DeploymentSettings.load().rq_workers,
        "min": WORKER_MIN,
        "max": WORKER_MAX,
        "managed": managed,
    }


def set_worker_count(n: int) -> dict:
    """Persist + apply the RQ worker-pool size. Saves the setting always; only
    writes the drop-in / restarts when the workers unit is managed here."""
    from core.models import DeploymentSettings

    try:
        n = int(n)
    except (TypeError, ValueError):
        return {"ok": False, "detail": "Enter a whole number of workers."}
    if n < WORKER_MIN or n > WORKER_MAX:
        return {"ok": False, "detail": f"Enter {WORKER_MIN} to {WORKER_MAX} workers."}

    ds = DeploymentSettings.load()
    ds.rq_workers = n
    ds.save(update_fields=["rq_workers", "updated_at"])

    if "workers" not in {s["key"] for s in list_services()}:
        return {"ok": False, "saved": True, "rq_workers": n,
                "detail": "Saved, but Danbyte does not manage the workers on this server."}

    try:
        path = _worker_dropin_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"[Service]\nEnvironment=RQ_WORKERS={n}\n")
    except Exception as exc:  # noqa: BLE001
        from .errors import public_error

        reason = public_error(exc, "see the server log", expected=OSError)
        return {"ok": False, "saved": True, "rq_workers": n,
                "detail": f"Saved, but could not write the systemd drop-in: {reason}"}

    # Re-read units so the new RQ_WORKERS is picked up, then restart the pool.
    try:
        subprocess.run(
            ["systemctl", "--user", "daemon-reload"],
            capture_output=True, text=True, timeout=15, env=_systemd_env(),
        )
    except Exception:  # noqa: BLE001 - restart below still applies on next boot
        pass
    result = restart_services(["workers"])
    result["saved"] = True
    result["rq_workers"] = n
    return result


# ── plugin apply (migrate + restart) ─────────────────────────────────────────
def pending_migrations_by_app() -> dict[str, list[str]]:
    """Unapplied migrations keyed by app_label (used to flag plugins needing an
    apply). Safe to call per request - reads the migration graph, no writes."""
    from django.db import connections
    from django.db.migrations.executor import MigrationExecutor

    executor = MigrationExecutor(connections["default"])
    targets = executor.loader.graph.leaf_nodes()
    out: dict[str, list[str]] = {}
    for migration, _backwards in executor.migration_plan(targets):
        out.setdefault(migration.app_label, []).append(migration.name)
    return out


def apply_plugins() -> dict:
    """Run ``migrate --noinput`` then restart the core units - detached, so a
    long migration + the restart survive independent of this request."""
    if (busy := _upgrade_busy()) is not None:
        return busy
    ok = _launch_detached(
        APPLY_SCRIPT,
        [s["unit"] for s in list_services() if s["core"]],
    )
    return {"ok": ok,
            "detail": "Apply (migrate + restart) scheduled." if ok
            else "Could not reach user systemd."}
