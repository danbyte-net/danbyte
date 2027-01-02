"""A limit on a permission that can't be read matches no row (#643)."""
from django.contrib.auth import get_user_model
from django.test import TestCase

from api.models import Manufacturer
from auth_api import rbac
from auth_api.models import ObjectPermission
from core.models import Organization, Tenant


class UnreadableLimitTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        org = Organization.objects.create(name="Limits", slug="limits")
        cls.tenant = Tenant.objects.create(org=org, name="Limits", slug="limits")
        cls.a = Manufacturer.objects.create(tenant=cls.tenant, name="A", slug="a")
        cls.b = Manufacturer.objects.create(tenant=cls.tenant, name="B", slug="b")

    def seen(self, *limits):
        """What a reader sees whose permissions have these limits, asked in each way."""
        n = get_user_model().objects.count()
        user = get_user_model().objects.create_user(f"reader{n}")
        for i, limit in enumerate(limits):
            perm = ObjectPermission.objects.create(
                name=f"{n}-{i}", object_types=["manufacturer"], actions=["view"])
            perm.users.add(user)
            ObjectPermission.objects.filter(pk=perm.pk).update(constraints=limit)
        rows = Manufacturer.objects.filter(tenant=self.tenant)
        listed = set(rbac.restrict_queryset(rows, user, self.tenant, "manufacturer", "view")
                     .values_list("name", flat=True))
        one = {m.name for m in rows
               if rbac.can_act_on(user, self.tenant, "manufacturer", "view", m)}
        self.assertEqual(listed, one)
        return listed, rbac.constraints_for(user, self.tenant, "manufacturer", "view")

    def test_an_unreadable_limit_matches_nothing(self):
        for wrong in ("abc", 5, True, 0, False, ["abc"], [1, None], [[]]):
            with self.subTest(wrong=wrong):
                self.assertEqual(self.seen(wrong), (set(), None))

    def test_the_readable_part_of_a_list_still_counts(self):
        self.assertEqual(self.seen(["abc", {"name": "A"}]), ({"A"}, [{"name": "A"}]))

    def test_another_permission_still_gives_its_rows(self):
        self.assertEqual(self.seen("abc", {"name": "B"})[0], {"B"})
        self.assertEqual(self.seen("abc", {})[0], {"A", "B"})

    def test_no_limit_is_every_row(self):
        for none in ({}, []):
            with self.subTest(none=none):
                self.assertEqual(self.seen(none), ({"A", "B"}, []))

    def test_a_pattern_the_database_refuses_matches_nothing(self):
        """(#665)"""
        for wrong in ({"name__regex": "("}, {"name__iregex": "a["}, {"id": "x"},
                      {"name": "A", "slug__regex": "[z-a]"}):
            with self.subTest(wrong=wrong):
                self.assertEqual(self.seen(wrong)[0], set())
                self.assertEqual(self.seen(wrong, {"name": "B"})[0], {"B"})
                self.assertEqual(self.seen(wrong, {})[0], {"A", "B"})
        self.assertEqual(self.seen({"name__regex": "^A"})[0], {"A"})


class SavedLimitTests(TestCase):
    """A limit with a mistake isn't saved (#665)."""

    def setUp(self):
        self.client.force_login(get_user_model().objects.create_superuser("limit-admin"))

    def save(self, limit, types=("device",)):
        r = self.client.post("/api/object-permissions/", {
            "name": "p", "object_types": list(types), "actions": ["view"],
            "constraints": limit}, content_type="application/json")
        if r.status_code == 201:
            ObjectPermission.objects.filter(name="p").delete()
            return None
        self.assertEqual(r.status_code, 400, r.content)
        return " ".join(r.json()["constraints"])

    def test_what_is_wrong_is_said(self):
        for limit, text in (
            ({"nonsense": "x"}, "nonsense: not a field of a device"),
            ({"name__nonsense": "x"}, "name__nonsense"),
            ({"name__regex": "("}, "name__regex: this pattern isn't valid."),
            ([{"name": "a"}, {"name__iregex": "["}], "name__iregex"),
            ({"id": "x"}, "id: this value doesn't fit."),
        ):
            for types in (("device",), ("device", "site"), ("*",)):
                with self.subTest(limit=limit, types=types):
                    self.assertIn(text.split(":")[0] if "*" in types else text,
                                  self.save(limit, types) or "")

    def test_what_is_right_is_saved(self):
        for limit, types in (
            (None, ["device"]), ({}, ["device"]), ([], ["device"]),
            ({"status__slug": "active", "name__regex": "^sw[0-9]+"}, ["device"]),
            ([{"site__name": "AMS"}, {"name__in": ["a", "b"]}], ["device"]),
            # Meant for one of its types: nothing on the other (#125).
            ({"site__name": "AMS"}, ["site", "device"]),
            ({"name": "a"}, ["*"]),
        ):
            with self.subTest(limit=limit, types=types):
                self.assertIsNone(self.save(limit, types))

    def test_another_field_of_an_older_one_can_be_saved(self):
        perm = ObjectPermission.objects.create(
            name="old", object_types=["device"], actions=["view"], constraints={"nonsense": 1})
        url = f"/api/object-permissions/{perm.pk}/"
        for body, status in (({"enabled": False}, 200), ({"object_types": ["site"]}, 400),
                             ({"constraints": None}, 200)):
            r = self.client.patch(url, body, content_type="application/json")
            self.assertEqual(r.status_code, status, r.content)
