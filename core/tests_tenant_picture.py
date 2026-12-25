"""A tenant's picture: how it is fitted, who sets it, who gets the file."""
from __future__ import annotations

import io
import os
import shutil
import tempfile

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import SimpleTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from PIL import Image, ImageDraw
from rest_framework.test import APITestCase

from audit.models import ChangeLogEntry
from auth_api.models import (
    ApiToken,
    ObjectPermission,
    UserProfile,
    generate_api_key,
    hash_api_key,
)
from core import pictures
from core.models import Organization, Tenant

MEDIA = tempfile.mkdtemp(prefix="danbyte-tenant-picture-test-")
CLEAR, WHITE, BLACK = (0, 0, 0, 0), (255, 255, 255, 255), (0, 0, 0, 255)


def picture(w=400, h=200, ground=CLEAR, ink=BLACK, fmt="PNG"):
    """A bar of ``ink`` in the middle of ``ground``."""
    img = Image.new("RGBA", (w, h), ground)
    ImageDraw.Draw(img).rectangle((w // 8, h // 4, w - w // 8, h - h // 4), fill=ink)
    out = io.BytesIO()
    (img if fmt == "PNG" else img.convert("RGB")).save(out, format=fmt)
    return SimpleUploadedFile("logo.png", out.getvalue(), content_type="image/png")


class FittedTests(SimpleTestCase):
    def fitted(self, *args, **kwargs):
        content, ground = pictures.fitted(picture(*args, **kwargs))
        img = Image.open(io.BytesIO(content.read()))
        self.assertEqual((img.format, img.size), ("WEBP", (256, 256)))
        return img.convert("RGBA"), ground

    def test_wide_and_tall_are_whole_with_clear_edges(self):
        for w, h in ((800, 100), (100, 800)):
            img, _ = self.fitted(w, h, ground=(200, 30, 30, 255), ink=(30, 30, 200, 255))
            box = img.getchannel("A").getbbox()
            self.assertEqual(max(box[2] - box[0], box[3] - box[1]), 256)
            self.assertAlmostEqual(min(box[2] - box[0], box[3] - box[1]), 32, delta=2)
            self.assertEqual(img.getpixel((0, 0))[3], 0)
            # Both ends of it are there.
            for at in ((box[0] + 3, box[1] + 3), (box[2] - 4, box[3] - 4)):
                self.assertGreater(img.getpixel(at)[0], 150)

    def test_empty_edges_of_a_logo_go_and_the_corners_stay_free(self):
        img, _ = self.fitted(400, 400)
        box = img.getchannel("A").getbbox()
        self.assertAlmostEqual(box[2] - box[0], 224, delta=2)

    def test_the_ground_a_logo_reads_on(self):
        for ink, ground in ((WHITE, "dark"), (BLACK, "light"), ((0, 90, 160, 255), "light"),
                            ((240, 240, 120, 255), "dark"), ((40, 40, 60, 255), "light")):
            self.assertEqual(self.fitted(ink=ink)[1], ground, ink)

    def test_a_picture_with_its_own_ground_goes_on_with_it(self):
        self.assertEqual(self.fitted(ground=WHITE, ink=BLACK, fmt="JPEG")[1], "light")
        self.assertEqual(self.fitted(ground=BLACK, ink=WHITE, fmt="JPEG")[1], "dark")

    def test_one_that_shows_nothing(self):
        with self.assertRaisesMessage(Exception, "all of it is see-through"):
            pictures.fitted(picture(ink=CLEAR))

    def test_a_line_of_one_pixel(self):
        self.fitted(3000, 1, ground=BLACK)


@override_settings(MEDIA_ROOT=MEDIA)
class TenantPictureTests(APITestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    @classmethod
    def setUpTestData(cls):
        cls.org = Organization.objects.create(name="O", slug="o")
        cls.a = Tenant.objects.create(org=cls.org, name="A", slug="a")
        cls.b = Tenant.objects.create(org=cls.org, name="B", slug="b")
        cls.boss = User.objects.create_superuser("boss", "b@example.com", "x")
        cls.ann = cls.member("ann", cls.a)
        cls.ben = cls.member("ben", cls.b)

    @classmethod
    def member(cls, name, tenant, **profile):
        user = User.objects.create_user(name, f"{name}@example.com", "x")
        UserProfile.objects.create(user=user, **profile).tenants.add(tenant)
        return user

    def as_(self, user, tenant=None):
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str((tenant or self.a).id)
        s.save()

    def send(self, tenant, **kwargs):
        return self.client.post(f"/api/tenants/{tenant.pk}/picture/",
                                {"file": picture(**kwargs)}, format="multipart")

    def set_(self, tenant=None, **kwargs):
        self.as_(self.boss)
        r = self.send(tenant or self.a, **kwargs)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()["picture"]["url"]

    def on_disk(self, url):
        return os.path.exists(os.path.join(MEDIA, url.removeprefix("/media/")))

    def test_set_replace_and_remove(self):
        first = self.set_()
        self.assertRegex(first, r"^/media/tenant-pictures/[0-9a-f]{32}\.webp$")
        second = self.set_(ink=WHITE)
        self.assertEqual([self.on_disk(first), self.on_disk(second)], [False, True])
        self.as_(self.ann)
        want = {"url": second, "ground": "dark"}
        self.assertEqual(self.client.get("/api/tenants/active/").json()["picture"], want)
        for at in ("?picker=1", ""):
            [row] = self.client.get(f"/api/tenants/{at}").json()["results"]
            self.assertEqual(row["picture"], want)
        self.as_(self.boss)
        r = self.client.delete(f"/api/tenants/{self.a.pk}/picture/")
        self.assertIsNone(r.json()["picture"])
        self.assertFalse(self.on_disk(second))
        self.assertEqual(self.client.delete(f"/api/tenants/{self.a.pk}/picture/").status_code, 200)

    def test_only_a_superuser_sets_it(self):
        url = self.set_()
        perm = ObjectPermission.objects.create(
            name="t", object_types=["tenant"], actions=["view", "add", "change", "delete"])
        chief = self.member("chief", self.a, role="admin")
        perm.users.add(chief, self.ann)
        for user in (self.ann, chief):
            self.as_(user)
            for tenant in (self.a, self.b):
                self.assertEqual(self.send(tenant).status_code, 403)
                self.assertEqual(
                    self.client.delete(f"/api/tenants/{tenant.pk}/picture/").status_code, 403)
        # Nor beside the other fields.
        r = self.client.patch(f"/api/tenants/{self.a.pk}/",
                              {"picture": None, "picture_ground": "x"}, format="json")
        self.assertIn(r.status_code, (200, 400))
        self.a.refresh_from_db()
        self.assertEqual((self.a.picture.url, self.a.picture_ground), (url, "light"))
        self.client.logout()
        self.assertIn(self.send(self.a).status_code, (401, 403))

    def test_a_token_has_the_rights_of_its_owner(self):
        for user, mode, want in ((self.boss, "full", 200), (self.boss, "read", 403),
                                 (self.boss, "propose", 409), (self.ann, "full", 403)):
            raw = generate_api_key()
            ApiToken.objects.create(user=user, tenant=self.a, name=f"{user}-{mode}", scope=mode,
                                    key_hash=hash_api_key(raw), prefix=raw[:12])
            r = self.client.post(f"/api/tenants/{self.a.pk}/picture/", {"file": picture()},
                                 format="multipart", HTTP_AUTHORIZATION=f"Token {raw}")
            self.assertEqual(r.status_code, want, (user, mode, r.content))

    def test_the_file_is_for_those_who_may_use_the_tenant(self):
        url = self.set_(self.b)
        gone = "/media/tenant-pictures/" + "0" * 32 + ".webp"
        self.as_(self.ben, self.b)
        r = self.client.get(url)
        self.assertEqual((r.status_code, r["Content-Type"]), (200, "image/webp"))
        self.assertIn("private", r["Cache-Control"])
        # The switcher shows the tenants one is not in at the moment, too.
        self.as_(self.boss, self.a)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.as_(self.ann)
        no, never = self.client.get(url), self.client.get(gone)
        self.assertEqual((no.status_code, never.status_code), (404, 404))
        self.assertEqual(no.content, never.content)
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 404)
        # An inactive tenant is hidden, but not from who manages it.
        Tenant.objects.filter(pk=self.b.pk).update(is_active=False)
        self.as_(self.ben, self.b)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.as_(self.boss)
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_what_is_no_picture(self):
        self.as_(self.boss)
        for data in (b"<svg xmlns='http://www.w3.org/2000/svg'/>", b"hello"):
            r = self.client.post(
                f"/api/tenants/{self.a.pk}/picture/",
                {"file": SimpleUploadedFile("x.png", data)}, format="multipart")
            self.assertEqual(r.status_code, 400)
            self.assertIn("file", r.json())
        r = self.client.post(f"/api/tenants/{self.a.pk}/picture/", {}, format="multipart")
        self.assertEqual(r.status_code, 400)

    def test_the_change_log_has_it(self):
        self.set_()
        [entry] = ChangeLogEntry.objects.filter(object_id=str(self.a.pk), action="update")
        self.assertEqual(set(entry.changes), {"picture"})
        self.assertEqual(entry.user_name, "boss")

    def test_the_file_goes_with_the_tenant(self):
        for many in (False, True):
            t = Tenant.objects.create(org=self.org, name=f"C{many}", slug=f"c{many}".lower())
            url, other = self.set_(t), self.set_(self.a)
            with self.captureOnCommitCallbacks(execute=True):
                r = self.client.post("/api/tenants/bulk-delete/", {"ids": [str(t.pk)]},
                                     format="json") if many else \
                    self.client.delete(f"/api/tenants/{t.pk}/")
            self.assertIn(r.status_code, (200, 204))
            self.assertEqual([self.on_disk(url), self.on_disk(other)], [False, True])

    def test_a_change_set_refuses_it(self):
        self.as_(self.boss)
        r = self.client.post(f"/api/tenants/{self.a.pk}/picture/", {"file": picture()},
                             format="multipart", HTTP_X_DANBYTE_CHANGE_SET=str(self.a.pk))
        self.assertEqual(r.status_code, 409)
        self.a.refresh_from_db()
        self.assertFalse(self.a.picture)

    def test_no_query_more(self):
        self.as_(self.boss)
        paths = ("/api/tenants/", "/api/tenants/?picker=1", "/api/tenants/active/", "/api/me/")

        def asked():
            out = []
            for path in paths:
                self.client.get(path)
                with CaptureQueriesContext(connection) as seen:
                    self.client.get(path)
                out.append(len(seen))
            return out

        before = asked()
        for tenant in (self.a, self.b, *(
                Tenant.objects.create(org=self.org, name=f"T{i}", slug=f"t{i}")
                for i in range(6))):
            self.set_(tenant)
        self.assertEqual(asked(), before)
