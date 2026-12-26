"""The report on how evenly CI's shards were filled (scripts/test_timings.py)."""
from __future__ import annotations

import importlib.util
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace

from django.conf import settings
from django.test import SimpleTestCase

from danbyte import test_runner

spec = importlib.util.spec_from_file_location(
    "test_timings_script", Path(settings.BASE_DIR) / "scripts" / "test_timings.py")
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)


class ReportTests(SimpleTestCase):
    def test_an_uneven_run_and_what_the_file_does_not_know(self):
        shards = {1: {"a.new": 900.0, "a.small": 5.0}, 2: {"b.known": 100.0},
                  3: {"c.grown": 130.0, "c.short": 50.0}}
        lines, warnings = script.report(
            shards, {"b.known": 90, "c.grown": 20, "a.small": 1})
        self.assertIn("Slowest: shard 1", lines[-1])
        self.assertEqual([w.split(" took")[0] for w in warnings], ["Shard 1", "a.new", "c.grown"])

    def test_an_even_run_warns_of_nothing(self):
        mods = {"a": 100.0}
        self.assertEqual(script.report({1: mods, 2: mods}, {"a": 95})[1], [])

    def test_reads_the_artifacts_as_they_are_downloaded(self):
        with tempfile.TemporaryDirectory() as folder:
            for k in (2, 11):
                (sub := Path(folder) / f"test-timings-{k}").mkdir()
                (sub / f"timings-{k}.json").write_text(json.dumps({f"m{k}": k}))
            self.assertEqual(script.read(folder), {2: {"m2": 2}, 11: {"m11": 11}})


class ShardCheckTests(SimpleTestCase):
    def test_a_large_module_nobody_measured_is_said(self):
        def tests(name, n):
            made = type("T", (SimpleNamespace,), {"__module__": name})
            return [made() for _ in range(n)]

        said = test_runner._unmeasured(
            tests("a.large", 60) + tests("a.few", 3) + tests("a.known", 90), {"a.known": 5})
        self.assertEqual(len(said), 1)
        self.assertIn("a.large (60 tests)", said[0])
