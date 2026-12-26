"""A saved page shows in every tenant, one of an object only in its own."""
import importlib

from django.apps import apps
from django.contrib.auth.models import User
from django.test import TestCase

from api.models import Site
from core.bookmarks import for_every_tenant
from core.models import Bookmark, BookmarkFolder, Organization, Tenant

ID = "3f2a1b4c-0000-4000-8000-000000000001"


class BookmarkTenantTests(TestCase):
    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.a = Tenant.objects.create(org=org, name="A", slug="a")
        self.b = Tenant.objects.create(org=org, name="B", slug="b")
        self.user = User.objects.create_superuser("bm", password="x")
        self.client.force_login(self.user)
        self.into(self.a)

    def into(self, tenant):
        s = self.client.session
        s["current_tenant_id"] = str(tenant.pk)
        s.save()

    def save(self, url, **more):
        r = self.client.post("/api/bookmarks/", {"label": url[:50], "url": url, **more},
                             content_type="application/json")
        self.assertIn(r.status_code, (200, 201), r.content)
        return r.json()["id"]

    def seen(self, what="bookmarks", key="url"):
        return {r[key] for r in self.client.get(f"/api/{what}/").json()["results"]}

    def test_which_pages_every_tenant_has(self):
        for url in ("/", "/prefixes", "/planning/calendar", "/compliance?tab=results",
                    "/settings/security#sessions", "https://example.com/x?y=1"):
            self.assertTrue(for_every_tenant(url), url)
        for url in (f"/devices/{ID}", f"/devices/{ID}?tab=power", "/prefixes?status=active",
                    "/programs/nginx", "/macs/aa:bb:cc:dd:ee:ff", "/planning/board/7",
                    f"/devices?tab={ID}"):
            self.assertFalse(for_every_tenant(url), url)

    def test_an_object_and_a_filtered_list_stay_in_their_tenant(self):
        for url in ("/prefixes", f"/devices/{ID}", "/prefixes?status=active"):
            self.save(url)
        self.into(self.b)
        self.assertEqual(self.seen(), {"/prefixes"})
        self.save("/prefixes?status=active")
        self.save("/prefixes")
        self.assertEqual(Bookmark.objects.count(), 4)
        self.into(self.a)
        self.assertEqual(len(self.seen()), 3)

    def test_one_of_another_tenant_cannot_be_reached(self):
        pk = self.save(f"/devices/{ID}")
        self.into(self.b)
        self.assertEqual(self.client.get(f"/api/bookmarks/{pk}/").status_code, 404)
        self.assertEqual(self.client.delete(f"/api/bookmarks/{pk}/").status_code, 404)

    def test_another_address_moves_it(self):
        pk = self.save("/prefixes")
        r = self.client.patch(f"/api/bookmarks/{pk}/", {"url": f"/prefixes/{ID}"},
                              content_type="application/json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Bookmark.objects.get().tenant, self.a)
        self.save("/vlans")
        r = self.client.patch(f"/api/bookmarks/{pk}/", {"url": "/vlans"},
                              content_type="application/json")
        self.assertEqual(r.status_code, 400)

    def test_folders(self):
        top = BookmarkFolder.objects.create(user=self.user, name="Customer")
        sub = BookmarkFolder.objects.create(user=self.user, name="Core", parent=top)
        BookmarkFolder.objects.create(user=self.user, name="Empty")
        self.save(f"/devices/{ID}", folder=str(sub.pk))
        self.assertEqual(self.seen("bookmark-folders", "name"), {"Customer", "Core", "Empty"})
        self.into(self.b)
        self.assertEqual(self.seen("bookmark-folders", "name"), {"Empty"})
        self.save("/vlans", folder=str(top.pk))
        self.assertEqual(self.seen("bookmark-folders", "name"), {"Customer", "Empty"})
        # Deleted here: the device of the other tenant and its folders are kept.
        self.assertEqual(
            self.client.delete(f"/api/bookmark-folders/{top.pk}/").status_code, 204)
        self.assertEqual(self.seen("bookmark-folders", "name"), {"Empty"})
        self.assertEqual([b.url for b in Bookmark.objects.all()], [f"/devices/{ID}"])
        self.into(self.a)
        self.assertEqual(
            self.client.delete(f"/api/bookmark-folders/{top.pk}/").status_code, 204)
        self.assertFalse(Bookmark.objects.exists())

    def test_the_old_ones_get_the_tenant_of_their_object(self):
        site = Site.objects.create(tenant=self.b, name="S")
        for url in (f"/sites/{site.pk}?tab=racks", f"/sites/{ID}", "/sites?q=x", "/sites"):
            Bookmark.objects.create(user=self.user, label="x", url=url)
        importlib.import_module("core.migrations.0100_bookmarks_to_tenants").to_tenants(apps, None)
        self.assertEqual([b.url for b in Bookmark.objects.filter(tenant=self.b)],
                         [f"/sites/{site.pk}?tab=racks"])
        self.assertEqual(Bookmark.objects.filter(tenant=None).count(), 3)
