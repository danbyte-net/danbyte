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
