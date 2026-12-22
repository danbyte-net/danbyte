"""Looking at Danbyte with a change set in it (planning.looking): right,
private, and without a trace."""
from __future__ import annotations

from unittest import mock

from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext

from api.models import Cable, Device, Interface, IPAddress, Prefix, Rack, Site
from core import looking as private

from .change_set_access import SLUG
from .looking import looking
from .models import AfterRow, ChangeSet
from .tests_change_sets import _Sets


class _Look(_Sets):
    def look(self, path, cs=None, status=200, shows="now"):
        cs = cs or self.set
        r = self.client.get(path, HTTP_X_DANBYTE_VIEW=str(cs.pk))
        self.assertEqual(r.status_code, status, (path, r.content[:300]))
        if shows == "live":
            self.assertEqual(r["X-Danbyte-View"], "live", path)
        elif status == 200:
            self.assertEqual(r["X-Danbyte-View"], f"{cs.pk}; {shows}", path)
        return r.json()


class PictureTests(_Look):
    def test_the_pages_show_live_plus_the_set(self):
        live = Site.objects.create(tenant=self.tenant, name="Amsterdam")
        old = Site.objects.create(tenant=self.tenant, name="Old")
        self.patch(f"/api/sites/{live.pk}/", {"description": "moves"})
        self.delete(f"/api/sites/{old.pk}/")
        site, rack, switches, _cable = self.office()
        self.post("/api/prefixes/", {"cidr": "10.20.0.0/24", "site_id": site["id"]})
        got = self.look("/api/sites/")
        self.assertEqual([(s["name"], s["description"]) for s in got["results"]],
                         [("Amsterdam", "moves"), ("Utrecht", "")])
        self.assertEqual(got["count"], 2)
        rack = self.look(f"/api/racks/{rack['id']}/")
        self.assertEqual(rack["name"], "R1")
        got = self.look(f"/api/devices/?rack={rack['id']}")
        self.assertEqual([d["name"] for d in got["results"]], ["utr-sw1", "utr-sw2"])
        ports = self.look(f"/api/devices/{switches[0]['id']}/interfaces/")
        self.assertEqual(len(ports if isinstance(ports, list) else ports["results"]), 4)
        self.assertEqual(self.look("/api/cables/")["count"], 1)
        self.assertEqual(self.look("/api/prefixes/?search=10.20")["count"], 1)
        self.assertEqual(len(self.look(f"/api/topology/?site={site['id']}")["nodes"]), 2)
        self.look(f"/api/sites/{old.pk}/", status=404)
        # And nobody else sees any of it.
        self.assertEqual(self.client.get("/api/sites/").json()["count"], 2)
        for model in (Rack, Device, Cable, Interface, Prefix, IPAddress):
            self.assertEqual(model.objects.count(), 0)

    def test_the_picture_follows_the_set_and_the_live_data(self):
        site = Site.objects.create(tenant=self.tenant, name="A", description="d")
        self.patch(f"/api/sites/{site.pk}/", {"description": "mine"})
        self.assertEqual(self.look(f"/api/sites/{site.pk}/")["description"], "mine")
        # Somebody edits another field live: both show.
        Site.objects.filter(pk=site.pk).update(name="B")
        got = self.look(f"/api/sites/{site.pk}/")
        self.assertEqual((got["name"], got["description"]), ("B", "mine"))
        self.patch(f"/api/sites/{site.pk}/", {"description": "mine too"})
        self.assertEqual(self.look(f"/api/sites/{site.pk}/")["description"], "mine too")
        with mock.patch("planning.viewing.SMALL", 0):
            self.patch(f"/api/sites/{site.pk}/", {"description": "later"})
            got = self.look(f"/api/sites/{site.pk}/", shows="reviewed")
            self.assertEqual(got["description"], "mine too")

    def test_looking_writes_locks_and_leaves_nothing(self):
        self.office()
        self.review()
        rows = AfterRow.objects.count()
        with CaptureQueriesContext(connection, ) as ran:
            self.look("/api/devices/")
        verbs = {q["sql"].split()[0].upper() for q in ran}
        self.assertLessEqual(verbs, {"SELECT", "WITH", "SAVEPOINT", "RELEASE", "ROLLBACK", "SET"})
        self.assertFalse([q for q in ran if "FOR UPDATE" in q["sql"]])
        self.assertEqual(AfterRow.objects.count(), rows)
        with looking(self.set):
            self.assertRaises(private.NotHere, Site.objects.create,
                              tenant=self.tenant, name="x")
