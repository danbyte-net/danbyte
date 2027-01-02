"""Nothing that is worked out while looking at a change set reaches anybody
else (core.looking)."""
from __future__ import annotations

import ast
import re
import uuid
from pathlib import Path

from django.conf import settings
from django.core.cache import cache, caches
from django.test import SimpleTestCase

from . import looking

#: What a module may keep between requests, and why no change set can be in it.
CODE = "worked out from the code or its files, never from records"
WIRED = "filled when the code is loaded"
REVISED = "keyed by a revision out of the shared cache, which is private while looking"
WRITES = "marks of a write under way; there is none while looking"
REQUEST = "of one request or task; planning.looking starts its own"

KEPT = {
    "auth_api/last_seen.py": "when a person was last written down, by account id",
    "agents/dispatch.py": CODE, "agents/settings_catalog.py": CODE, "api/local_use.py": CODE,
    "api/cable_ways.py": WRITES, "api/community_library.py":
        "keyed by the file it was read from; records are compared per request",
    "api/drawing_pdf.py": CODE, "api/edit_version.py": CODE,
    "api/export_templates.py": CODE, "api/flow_requirements.py": WRITES, "api/io.py": CODE,
    "api/list_summaries.py": WRITES, "api/model_generated.py": REVISED,
    "api/model_projection.py": CODE, "api/object_writes.py": CODE, "api/port_parts.py": REVISED,
    "api/port_state.py": CODE, "api/report_background.py": CODE, "api/reports/cover.py": CODE,
    "api/reports/registry.py": WIRED, "api/search_index.py": CODE, "api/serializers.py": CODE,
    "api/revision_scope.py": REQUEST, "auth_api/people_scope.py": REQUEST,
    "core/json_fields.py": CODE,
    "core/render_slots.py": REQUEST, "danbyte/settings.py": "the settings", "integrations/script_targets.py": REQUEST,
    "integrations/servicenow_runs.py": REQUEST, "routing/models.py": WRITES,
    "api/stack_cables.py": WRITES, "api/summary_hooks.py": CODE,
    "api/templatetags/api_extras.py": CODE, "api/visible_counts.py": CODE,
    "audit/access.py": REQUEST, "audit/context.py": REQUEST, "audit/registry.py": WIRED,
    "audit/upgrades.py": "an upgrade",
    "auth_api/object_types.py": CODE, "auth_api/rbac.py": REQUEST,
    "auth_api/limits.py": "whether the database takes a pattern, by its text",
    "auth_api/saml.py": "the identity provider's own document",
    "auth_api/sso.py": "the identity provider's own document",
    "backups/storage.py": WIRED, "blueprints/versions.py": REQUEST,
    "compliance/eol.py": CODE, "compliance/eol_sources.py": WIRED, "core/batch_memo.py": REQUEST,
    "core/email.py": CODE, "core/looking.py": REQUEST, "core/numbers.py": REQUEST,
    "core/reserved_ids.py": REQUEST, "core/stored_files.py": CODE,
    "core/tenant_delete.py": "set only while a tenant is deleted",
    "core/row_journal.py": CODE, "core/safe_yaml.py": REQUEST,
    "core/ssrf.py": "the server's settings",
    "core/timezones.py": CODE, "core/trial.py": REQUEST, "core/upgrade_migrate.py": "an upgrade",
    "core/version.py": "the release and its migrations", "core/whats_new/__init__.py": CODE,
    "customization/object_registry.py": CODE, "danbyte_checks/base.py": WIRED,
    "danbyte_checks/fingerprints.py": CODE,
    "danbyte_checks/patterns.py": "how often a pattern ran too long, by its text",
    "danbyte_checks/netguard.py": "the server's settings",
    "deliveries/services.py": WRITES, "discovery/nmap.py": "the program on this server",
    "integrations/providers.py": WIRED, "integrations/vcloud_client.py": CODE,
    "integrations/sync_changes.py":
        "what one run of a sync said, dropped when it ends; a change set runs no sync",
    "jobs/followups.py": "how many workers there are",
    "jobs/runs.py": WIRED, "monitoring/acme_trust.py": "a folder on this server",
    "monitoring/engine_drivers.py": WIRED, "monitoring/external/beat.py": WIRED,
    "monitoring/external/hooks.py": WIRED, "monitoring/observations.py": WIRED,
    "monitoring/secret_store.py": WIRED,
    "assistant/providers.py": "which models take tools without reasoning only",
    "compliance/config_commands.py": "a fixed list of commands",
    "core/config_secrets.py": "whether a word names an algorithm",
    "core/entra.py": "a sign-in at Azure, which is not asked while looking",
    "core/scheduler_watch.py": "when this process next looks after the scheduler",
    "monitoring/secrets.py": "the server's settings",
    "monitoring/terminal_list.py": "whether the list was written the last time",
    "oncall/schedule.py": "a local time as UTC, by day, minute and zone",
    "oncall/steps.py": "a flag while the channels of one batch of alerts are told",
    "planning/approval_rules.py": CODE, "planning/change_set_writes.py": CODE, "planning/change_sets.py": CODE,
    "planning/hanging.py": CODE, "planning/looking.py": "the tables' columns and the views",
    "planning/undo.py": CODE, "plugins/ui_registry.py": WIRED,
    "scripting/sandbox.py": "what this server supports",
    "vulnerabilities/evaluate.py": "a version number read as one, by its text",
    "vulnerabilities/products.py": WIRED, "vulnerabilities/signals.py": WRITES,
    "vulnerabilities/store.py": WIRED, "vulnerabilities/vex.py": WIRED,
}

#: Who talks to Redis without going through Django's cache, and when.
RAW = {
    "core/sync_lanes.py": "whether a sync waits or runs, always live",
    "core/job_switch.py": "what the scheduler says of itself",
    "jobs/periodic_api.py": "asks the scheduler for a run",
    "core/management/commands/run_scheduler.py": "a service", "core/presence.py":
        "through the cache's client: refused", "monitoring/fastlane.py":
        "through the cache's client: refused", "monitoring/live.py":
        "through the cache's client: refused", "core/version.py": "the release",
    "api/list_summaries.py": "queues work after a write; a look skips it",
    "danbyte/redis_conf.py": "the settings", "jobs/rq_introspect.py": "the Jobs page, always live",
    "jobs/followups.py": "after a write",
    "jobs/runs.py": "after a write", "monitoring/discovery.py": "the scan's own lock",
    "monitoring/mac_jobs.py": "a job", "monitoring/snmp_bulk.py": "a job",
    "monitoring/snmp_schedule.py": "a job", "monitoring/views.py": "a run of checks, by its id",
    "oxidized/schedule.py": "a job", "prtg/reader.py": "a job", "prtg/writer.py": "a job",
    "scripting/runner.py": "a job", "vulnerabilities/jobs.py": "a job",
    "vulnerabilities/record_ids.py": "a job",
}

_MUTABLE = re.compile(r"^(dict|set|list|OrderedDict|defaultdict|deque|WeakKeyDictionary|"
                      r"WeakValueDictionary|TTLCache|LRUCache|ContextVar|local|Counter)$")
_RAW = re.compile(r"django_rq\.get_connection|get_redis_connection|\bRedis\(|from_url\(")


def source_files():
    base = Path(settings.BASE_DIR)
    for path in sorted(base.glob("*/**/*.py")):
        top, *rest = path.relative_to(base).parts
        if (top in ("scripts", "node_modules", "frontend", "docs") or top[0] == "."
                or "migrations" in rest or path.name.startswith("tests")
                or path.name.startswith("test_") or "tests" in rest):
            continue
        yield str(path.relative_to(base)), path


def _name(node) -> str:
    while isinstance(node, ast.Call):
        node = node.func
    return getattr(node, "attr", None) or getattr(node, "id", "")


def keeps_something(tree) -> bool:
    """A cache decorator, an empty container in a module or a class, or a
    ``global``: the ways to remember something past a request."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Global):
            return True
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(
                _name(d) in ("lru_cache", "cache", "cached") for d in node.decorator_list):
            return True
        if isinstance(node, (ast.Module, ast.ClassDef)):
            for stmt in node.body:
                value = getattr(stmt, "value", None)
                if not isinstance(stmt, (ast.Assign, ast.AnnAssign)) or value is None:
                    continue
                empty = isinstance(value, ast.Dict) and not value.keys or (
                    isinstance(value, ast.List) and not value.elts)
                if isinstance(node, ast.ClassDef):
                    # An empty default on a class is one of the class's own.
                    empty = False
                if empty or isinstance(value, ast.Call) and _MUTABLE.match(_name(value)) and (
                        not value.args or _name(value) in ("ContextVar", "local")):
                    return True
    return False


class EveryCacheTests(SimpleTestCase):
    def test_every_module_that_remembers_is_known(self):
        """A new one: is a change set's data in what it keeps? If it could be,
        key it by something out of ``django.core.cache`` or use that instead.
        Then add it here with the reason."""
        found = {name for name, path in source_files()
                 if keeps_something(ast.parse(path.read_text()))}
        self.assertEqual(sorted(found - KEPT.keys()), [])

    def test_every_raw_redis_is_known(self):
        found = {name for name, path in source_files() if _RAW.search(path.read_text())}
        self.assertEqual(sorted(found - RAW.keys()), [])

    def test_there_is_one_cache_and_it_is_ours(self):
        self.assertEqual(set(settings.CACHES), {"default"})
        self.assertIsInstance(caches["default"], looking.SharedCache)


class PrivateCacheTests(SimpleTestCase):
    KEY = "tests-looking"

    def setUp(self):
        cache.delete(self.KEY)
        self.addCleanup(cache.delete, self.KEY)

    def test_what_is_kept_stays_inside(self):
        cache.set(self.KEY, "live")
        with looking.private():
            self.assertIsNone(cache.get(self.KEY))
            cache.set(self.KEY, "set", 60)
            self.assertEqual(cache.get(self.KEY), "set")
            self.assertFalse(cache.add(self.KEY, "again"))
            self.assertEqual(cache.get_or_set("n", 1), 1)
            self.assertEqual(cache.incr("n"), 2)
            self.assertEqual(cache.get_many([self.KEY, "n", "x"]), {self.KEY: "set", "n": 2})
            cache.delete_many(["n"])
            self.assertNotIn("n", cache)
            cache.clear()
        self.assertEqual(cache.get(self.KEY), "live")
        with looking.private():
            self.assertIsNone(cache.get(self.KEY))

    def test_clearing_the_cache_leaves_the_queues_alone(self):
        redis = cache.client.get_client(write=True)
        theirs = f"rq:test:{uuid.uuid4().hex}"
        redis.set(theirs, "1", ex=60)
        cache.set("mine", 1)
        cache.clear()
        self.assertIsNone(cache.get("mine"))
        self.assertTrue(redis.exists(theirs))
        redis.delete(theirs)

    def test_a_refusal_ends_it_whoever_caught_it(self):
        with self.assertRaises(looking.NotHere), looking.private():
            try:
                cache.client.get_client()
            except looking.NotHere:
                pass
