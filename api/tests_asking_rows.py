"""What works row by row - an import, here or in the background - asks who is there once, before the first row, and is
never a way past the question (``core.secret_routes``)."""
from __future__ import annotations

from importlib import import_module

from django.apps import apps
from django.test import SimpleTestCase

from api import io_views
from auth_api import prove
from auth_api.models import ApiToken, generate_api_key, hash_api_key
from auth_api.proof_testing import proved
from core.secret_routes import ASKING_TYPES, ROUTES
from jobs import runs
from jobs.models import BackgroundRun, RunIssue
from monitoring.models import DeviceCredential

from .models import Device
from .tests_import_runs import RunCase


class _Rows(RunCase):
    def setUp(self):
        super().setUp()
        Device.objects.create(tenant=self.t1, name="sw")

    def rows(self, n, **over):
        return [{"device": "sw", "name": f"l{i}", "kind": "ssh_password", "username": "ops",
                 "secret_managed": "False", "secret_provider": "vault",
                 "secret_path": f"secret/data/l{i}", **over} for i in range(n)]

    def file(self, rows, client=None, slug="devicecredential", **kw):
        return (client or self.client).post(
            f"/api/io/{slug}/import/", {"rows": rows, **kw}, format="json")

    def asked(self, r):
        self.assertEqual((r.status_code, r.json().get("code")), (403, "proof_required"), r.content)
        self.assertTrue(r.json()["to"])

    def token(self, **over):
        from rest_framework.test import APIClient

        key = generate_api_key()
        ApiToken.objects.create(user=self.root, tenant=self.t1, name="ci", prefix=key[:11],
                                key_hash=hash_api_key(key), **over)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Token {key}")
        return client


class ImportTests(_Rows):
    def test_it_asks_before_anything_is_saved(self):
        """The row that needs it is the last one."""
        rows = [*self.rows(3, secret_managed="True", secret_path=""), *self.rows(4)[3:]]
        for kw in ({}, {"dry_run": True}, {"only_if_valid": True}):
            self.asked(self.file(rows, **kw))
            self.assertFalse(DeviceCredential.objects.exists(), kw)
        proved(self.client)
        self.assertEqual(len(self.file(rows, dry_run=True).json()["preview"]), 4)
        r = self.file(rows).json()
        self.assertEqual((r["created"], r["errors"]), (4, []))

    def test_a_file_that_sends_nothing_anywhere_asks_nothing(self):
        r = self.file(self.rows(2, secret_managed="True", secret_path="")).json()
        self.assertEqual((r["created"], r["errors"]), (2, []))

    def test_the_proof_holds_to_the_end_of_the_file(self):
        """It runs out while the rows are being saved."""
        proved(self.client)
        real, n = io_views.RowImporter._row, []

        def row(importer, *args):
            if not importer.dry_run:
                n.append(1)
                importer.request._request.session.pop(prove.KEY, None)
            return real(importer, *args)

        from unittest import mock

        with mock.patch.object(io_views.RowImporter, "_row", row):
            r = self.file(self.rows(3)).json()
        self.assertEqual((r["created"], r["errors"], len(n)), (3, [], 3))

    def test_a_token_gets_an_error_by_row_in_plain_words(self):
        r = self.file(self.rows(1), client=self.token()).json()
        self.assertEqual(r["created"], 0)
        self.assertIn("may not read saved passwords", r["errors"][0]["error"])
        self.assertNotIn("token_no_secrets", r["errors"][0]["error"])
        r = self.file(self.rows(1), client=self.token(reads_secrets=True)).json()
        self.assertEqual((r["created"], r["errors"]), (1, []))


class RunTests(_Rows):
    def later(self):
        """The proof is long gone when the worker gets to it."""
        proved(self.client, ago=3600)

    def test_the_person_is_asked_when_it_starts_and_it_goes_on_by_itself(self):
        self.asked(self.file(self.rows(5), background=True))
        self.assertFalse(BackgroundRun.objects.exists())
        proved(self.client)
        run = self.file(self.rows(5), background=True).json()["run"]["id"]
        self.later()
        self.assertEqual(runs.work(run), "done")
        self.assertEqual(DeviceCredential.objects.count(), 5)

    def test_a_token_is_looked_at_again(self):
        client = self.token(reads_secrets=True)
        run = self.file(self.rows(5), client=client, background=True).json()["run"]["id"]
        ApiToken.objects.update(reads_secrets=False)
        runs.work(run)
        self.assertFalse(DeviceCredential.objects.exists())
        self.assertEqual(RunIssue.objects.count(), 5)
        ApiToken.objects.update(reads_secrets=True)
        run = self.file(self.rows(5), client=client, background=True).json()["run"]["id"]
        runs.work(run)
        self.assertEqual(DeviceCredential.objects.count(), 5)

    def test_going_on_with_a_cancelled_one_asks_again(self):
        proved(self.client)
        run = self.file(self.rows(5), background=True).json()["run"]["id"]
        url = f"/api/background-runs/{run}/continue/"
        BackgroundRun.objects.filter(pk=run).update(state="cancelled")
        self.later()
        self.asked(self.client.post(url))
        r = self.token().post(url)
        self.assertEqual((r.status_code, r.json()["code"]), (403, "token_no_secrets"))
        self.assertEqual(BackgroundRun.objects.get(pk=run).state, "cancelled")
        proved(self.client)
        self.assertEqual(self.client.post(url).status_code, 200)
        self.assertEqual(runs.work(run), "done")
        self.assertEqual(DeviceCredential.objects.count(), 5)

    def test_going_on_with_any_other_asks_nothing(self):
        run = self.file(self.names(5), slug="site", background=True).json()["run"]["id"]
        BackgroundRun.objects.filter(pk=run).update(state="cancelled")
        r = self.client.post(f"/api/background-runs/{run}/continue/")
        self.assertEqual(r.status_code, 200, r.content)

    def test_a_run_nobody_answered_for_never_gets_past(self):
        """As one that was queued before this rule."""
        proved(self.client)
        run = self.file(self.rows(5), background=True).json()["run"]["id"]
        row = BackgroundRun.objects.get(pk=run)
        row.params = {k: v for k, v in row.params.items() if k != "allowed"}
        row.save()
        runs.work(run)
        self.assertFalse(DeviceCredential.objects.exists())

    def test_other_types_ask_nothing(self):
        self.assertEqual(self.file(self.names(5), slug="site", background=True).status_code, 202)


class AskingTypesTests(SimpleTestCase):
    def test_every_type_whose_save_asks_is_known(self):
        """Read from the routed viewsets and the places that ask."""
        from .io import _routed_viewsets

        saves = {}
        for route in ROUTES.values():
            for where in route.asks:
                module, _, name = where.partition(":")
                cls, _, method = name.partition(".")
                if method and (method.startswith(("perform_", "_ask", "_validate"))):
                    saves[getattr(import_module(module), cls)] = method
        found = {model._meta.label_lower for model, viewsets in _routed_viewsets().items()
                 for viewset in viewsets if any(issubclass(viewset, c) for c in saves)}
        self.assertEqual(found, set(ASKING_TYPES))

    def test_no_planned_change_or_merge_writes_one(self):
        """Both write through ``api.object_writes``, on a schedule too: they
        refuse these types and so never come to the question."""
        from planning.change_set_types import TAKEN

        from .object_writes import viewset_for

        for label in ASKING_TYPES:
            self.assertIsNone(viewset_for(apps.get_model(label)), label)
            self.assertNotIn(label, {x.lower() for x in TAKEN})

    def test_no_bulk_call_asks(self):
        """One in the background is made by nobody. A bulk edit that comes to
        ask has to ask before it is handed over, as an import does."""
        for route in ROUTES.values():
            for where in route.asks:
                self.assertNotIn("bulk", where)
