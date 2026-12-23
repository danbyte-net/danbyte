"""People's avatars: the derived colour, the picture upload pipeline, who may
change a picture, and who may fetch the file."""
from __future__ import annotations

import io
import shutil
import tempfile

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings
from PIL import Image
from rest_framework.test import APITestCase

from auth_api import avatars
from auth_api.models import ObjectPermission, UserProfile
from core.models import Organization, Tenant

MEDIA = tempfile.mkdtemp(prefix="danbyte-avatar-test-")


def _png(w=400, h=200, color=(200, 30, 30), fmt="PNG", **save) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, format=fmt, **save)
    return buf.getvalue()


def _upload(data: bytes, name="me.png", ctype="image/png"):
    return SimpleUploadedFile(name, data, content_type=ctype)


class DefaultColorTests(SimpleTestCase):
    def test_same_id_same_colour(self):
        for uid in (1, 2, 17, 4096, 999_999):
            self.assertEqual(avatars.default_color(uid), avatars.default_color(uid))
            self.assertIn(avatars.default_color(uid), avatars.PALETTE)

    def test_pinned_values(self):
        # The frontend (lib/avatar.ts) derives the same keys; pinned on both sides.
        self.assertEqual(
            [avatars.default_color(i) for i in (1, 2, 3, 4, 5)],
            ["sky", "amber", "indigo", "green", "pink"],
        )

    def test_spreads_over_palette(self):
        seen = {avatars.default_color(i) for i in range(1, 13)}
        self.assertEqual(len(seen), len(avatars.PALETTE))


class ProcessPictureTests(SimpleTestCase):
    def _decode(self, content):
        img = Image.open(io.BytesIO(content.read()))
        img.load()
        return img

    def test_square_256_webp(self):
        img = self._decode(avatars.process_picture(_upload(_png(400, 200))))
        self.assertEqual(img.format, "WEBP")
        self.assertEqual(img.size, (256, 256))

    def test_exif_dropped(self):
        exif = Image.Exif()
        exif[0x010F] = "SecretCam"  # Make
        exif[0x8825] = {2: (55.0, 40.0, 0.0)}  # GPSInfo
        data = _png(300, 300, fmt="JPEG", exif=exif.tobytes())
        self.assertIn(b"SecretCam", data)
        out = avatars.process_picture(_upload(data, "me.jpg", "image/jpeg")).read()
        self.assertNotIn(b"SecretCam", out)
        img = Image.open(io.BytesIO(out))
        self.assertFalse(img.getexif())
        self.assertNotIn("exif", img.info)

    def test_not_an_image(self):
        with self.assertRaisesMessage(Exception, "Not a PNG"):
            avatars.process_picture(_upload(b"<svg onload=alert(1)>", "x.png"))

    def test_other_format_refused(self):
        buf = io.BytesIO()
        Image.new("RGB", (10, 10)).save(buf, format="TIFF")
        with self.assertRaisesMessage(Exception, "Not a PNG"):
            avatars.process_picture(_upload(buf.getvalue(), "x.tif"))

    def test_too_big(self):
        data = _png(10, 10) + b"\0" * (avatars.MAX_BYTES + 1)
        with self.assertRaisesMessage(Exception, "larger than 5 MB"):
            avatars.process_picture(_upload(data))

    def test_decompression_bomb(self):
        # A tiny file that declares 20000x20000 pixels.
        data = _png(20000, 20000, color=(0, 0, 0))
        self.assertLess(len(data), avatars.MAX_BYTES)
        with self.assertRaisesMessage(Exception, "too many pixels"):
            avatars.process_picture(_upload(data))

    def test_truncated(self):
        with self.assertRaisesMessage(Exception, "Not a PNG"):
            avatars.process_picture(_upload(_png(300, 300)[:200]))


@override_settings(MEDIA_ROOT=MEDIA)
class AvatarApiTests(APITestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    @classmethod
    def setUpTestData(cls):
        org = Organization.objects.create(name="O", slug="o")
        cls.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        cls.alice = cls._member("alice")
        cls.bob = cls._member("bob")
        cls.admin = cls._member("useradmin")
        perm = ObjectPermission.objects.create(
            name="users", object_types=["user"], actions=["view", "change"],
        )
        perm.users.add(cls.admin)

    @classmethod
    def _member(cls, name):
        user = User.objects.create_user(name, f"{name}@example.com", "x")
        UserProfile.objects.create(user=user).tenants.add(cls.tenant)
        return user

    def _as(self, user):
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.id)
        s.save()

    def _upload_own(self, user):
        self._as(user)
        return self.client.post(
            "/api/me/avatar/", {"file": _upload(_png())}, format="multipart"
        )

    def test_me_carries_avatar(self):
        self._as(self.alice)
        body = self.client.get("/api/me/").json()
        self.assertEqual(body["id"], self.alice.pk)
        self.assertEqual(
            body["avatar"],
            {"id": self.alice.pk, "color": avatars.default_color(self.alice.pk), "url": None}
        )

    def test_upload_and_remove_own(self):
        r = self._upload_own(self.alice)
        self.assertEqual(r.status_code, 200, r.content)
        url = r.json()["url"]
        self.assertRegex(url, r"^/media/avatars/[0-9a-f]{32}\.webp$")
        old = UserProfile.objects.get(user=self.alice).avatar.name

        # Replacing deletes the old file.
        r = self._upload_own(self.alice)
        storage = UserProfile.objects.get(user=self.alice).avatar.storage
        self.assertFalse(storage.exists(old))

        r = self.client.delete("/api/me/avatar/")
        self.assertEqual(r.status_code, 200)
        self.assertIsNone(r.json()["url"])
        self.assertEqual(UserProfile.objects.get(user=self.alice).avatar, "")

    def test_upload_rejects_non_image(self):
        self._as(self.alice)
        r = self.client.post(
            "/api/me/avatar/", {"file": _upload(b"hello", "x.png")}, format="multipart"
        )
        self.assertEqual(r.status_code, 400)
        self.assertIn("file", r.json())

    def test_colour(self):
        self._as(self.alice)
        r = self.client.patch("/api/me/avatar/", {"color": "violet"}, format="json")
        self.assertEqual(r.json()["color"], "violet")
        r = self.client.patch("/api/me/avatar/", {"color": "#ff0000"}, format="json")
        self.assertEqual(r.status_code, 400)
        r = self.client.patch("/api/me/avatar/", {"color": ""}, format="json")
        self.assertEqual(r.json()["color"], avatars.default_color(self.alice.pk))

    def test_anonymous_refused(self):
        r = self.client.post(
            "/api/me/avatar/", {"file": _upload(_png())}, format="multipart"
        )
        self.assertIn(r.status_code, (401, 403))

    def test_file_needs_sign_in(self):
        url = self._upload_own(self.alice).json()["url"]
        self._as(self.bob)
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "image/webp")
        self.assertIn("private", r["Cache-Control"])
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_admin_removes_someone_elses_picture(self):
        self._upload_own(self.alice)
        self._as(self.admin)
        r = self.client.delete(f"/api/users/{self.alice.pk}/avatar/")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNone(r.json()["url"])
        self.assertEqual(UserProfile.objects.get(user=self.alice).avatar, "")

    def test_other_user_may_not_remove(self):
        self._upload_own(self.alice)
        self._as(self.bob)
        r = self.client.delete(f"/api/users/{self.alice.pk}/avatar/")
        self.assertIn(r.status_code, (403, 404))
        self.assertNotEqual(UserProfile.objects.get(user=self.alice).avatar, "")

    def test_no_route_to_set_someone_elses_picture(self):
        self._as(self.admin)
        r = self.client.post(
            f"/api/users/{self.alice.pk}/avatar/", {"file": _upload(_png())},
            format="multipart",
        )
        self.assertEqual(r.status_code, 405)
        self.assertEqual(UserProfile.objects.get(user=self.alice).avatar, "")

    def test_people_list_carries_avatar(self):
        self._upload_own(self.alice)
        self._as(self.admin)
        rows = self.client.get("/api/people/").json()["results"]
        alice = next(r for r in rows if r["id"] == self.alice.pk)
        self.assertTrue(alice["avatar"]["url"].startswith("/media/avatars/"))
        bob = next(r for r in rows if r["id"] == self.bob.pk)
        self.assertEqual(bob["avatar"]["url"], None)
