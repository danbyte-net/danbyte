"""Which tenants, grants and groups a person reaches (#613): what the rows say,
read one by one, and no slower with more colleagues. The query of before, which
joined every member to every grant, gave the same but for one thing: it asked for
*an* enabled grant on the tenant and *a* grant that reaches the person, not that
they are one. A grant that was switched off went on opening its tenant."""
from __future__ import annotations

import json
import random

from django.contrib.auth.models import Group, User
from django.db import connection
from django.db.models import Q
from django.test import TestCase

from core.models import Organization, Tenant

from .models import ObjectPermission, UserProfile
from .people_api import tenant_groups, tenant_members
from .permissions import adopt_granted_tenants, user_can_access_tenant, user_tenants
from .rbac import held_by


def tenants_before(user):
    """``user_tenants`` as it was in 0.21, for who is no administrator."""
    granted = Tenant.objects.filter(
        is_active=True, object_permissions__enabled=True).filter(
        Q(object_permissions__users=user)
        | Q(object_permissions__groups__in=user.groups.all()))
    return (user.profile.tenants.filter(is_active=True) | granted).distinct()


def reaches(user, tenant) -> bool:
    """The rule of ``user_tenants``, read row by row."""
    groups = {g.pk for g in user.groups.all()}
    return tenant.is_active and (tenant in user.profile.tenants.all() or any(
        p.enabled and tenant in p.tenants.all()
        and (user in p.users.all() or groups & {g.pk for g in p.groups.all()})
        for p in ObjectPermission.objects.all()))


def grants_before(user):
    return ObjectPermission.objects.filter(enabled=True).filter(
        Q(users=user) | Q(groups__in=user.groups.all())).distinct()


def groups_before(tenant, user):
    return Group.objects.filter(
        Q(user__in=tenant_members(tenant).values("pk"))
        | Q(object_permissions__enabled=True, object_permissions__tenants=tenant)
        | Q(pk__in=user.groups.values("pk"))).distinct()


class _Base(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(name="O", slug="o")

    def tenant(self, name, **kw):
        return Tenant.objects.create(org=self.org, name=name, slug=name.lower(), **kw)

    def person(self, name, *tenants, groups=(), role="custom", **kw):
        user = User.objects.create_user(name, password="x", **kw)
        profile = UserProfile.objects.get_or_create(user=user)[0]
        profile.role = role
        profile.save()
        profile.tenants.set(tenants)
        user.groups.set(groups)
        return user

    def grant(self, *tenants, users=(), groups=(), enabled=True):
        p = ObjectPermission.objects.create(name=f"g{ObjectPermission.objects.count()}",
                                            enabled=enabled, object_types=["site"],
                                            actions=["view"])
        p.tenants.set(tenants)
        p.users.set(users)
        p.groups.set(groups)
        return p


class ReachTests(_Base):
    def reach(self, user):
        return [t.name for t in user_tenants(User.objects.get(pk=user.pk))]

    def test_every_way_in(self):
        a, b, c, off = (self.tenant(n) for n in ("A", "B", "C", "Off"))
        off.is_active = False
        off.save()
        crew, others = Group.objects.create(name="crew"), Group.objects.create(name="others")
        self.assertEqual(self.reach(self.person("nobody")), [])
        self.assertEqual(self.reach(self.person("member", a, off)), ["A"])
        direct = self.person("direct")
        self.grant(b, off, users=[direct])
        self.assertEqual(self.reach(direct), ["B"])
        grouped = self.person("grouped", groups=[crew])
        self.grant(b, c, groups=[crew, others])
        self.assertEqual(self.reach(grouped), ["B", "C"])
        # A grant that is off, one of a group they aren't in, one for no tenant
        # in particular: none of them opens one.
        out = self.person("out", a)
        self.grant(b, users=[out], enabled=False)
        self.grant(c, groups=[others])
        self.grant(users=[out])
        self.assertEqual(self.reach(out), ["A"])
        self.assertFalse(user_can_access_tenant(out, b))
        # The same one several times is one.
        for _ in range(3):
            self.grant(a, users=[out], groups=[crew])
        out.groups.add(crew)
        self.assertEqual(self.reach(out), ["A", "B", "C"])
        self.assertEqual(user_tenants(out).count(), 3)
        # Everybody's, and no one's.
        self.assertEqual(self.reach(self.person("root", is_superuser=True)), ["A", "B", "C"])
        self.assertEqual(self.reach(self.person("old", role="admin")), ["A", "B", "C"])
        bare = User.objects.create_user("bare")
        UserProfile.objects.filter(user=bare).delete()
        self.grant(a, users=[bare])
        self.assertEqual(self.reach(bare), [])

    def test_a_grant_that_is_off_opens_nothing_beside_one_that_is_on(self):
        a = self.tenant("A")
        out, colleague = self.person("out"), self.person("colleague")
        self.grant(a, users=[out], enabled=False)
        self.grant(a, users=[colleague])
        self.assertEqual(self.reach(out), [])
        self.assertEqual(self.reach(colleague), ["A"])
        adopt_granted_tenants(out)
        self.assertFalse(out.profile.tenants.exists())

    def test_what_the_rows_say_on_any_data(self):
        for seed in range(12):
            rnd = random.Random(seed)
            with self.subTest(seed=seed):
                for model in (ObjectPermission, User, Group, Tenant):
                    model.objects.all().delete()

                def some(rows, most, rnd=rnd):
                    return rnd.sample(rows, rnd.randint(0, min(most, len(rows))))

                tenants = [self.tenant(f"T{n}", is_active=rnd.random() > 0.2) for n in range(7)]
                groups = [Group.objects.create(name=f"G{n}") for n in range(6)]
                people = [self.person(f"u{n}", *some(tenants, 3), groups=some(groups, 3),
                                      is_active=rnd.random() > 0.2) for n in range(12)]
                for _ in range(rnd.randint(0, 14)):
                    self.grant(*some(tenants, 3), users=some(people, 4), groups=some(groups, 3),
                               enabled=rnd.random() > 0.25)
                for user in people:
                    now, before = list(user_tenants(user)), list(tenants_before(user))
                    self.assertEqual(now, [t for t in tenants if reaches(user, t)])
                    self.assertEqual([t for t in before if t in now], now)
                    for t in set(before) - set(now):  # only by one that is off
                        self.assertTrue(t.object_permissions.filter(enabled=False).exists())
                    self.assertEqual(list(held_by(user)), list(grants_before(user)))
                    for tenant in tenants:
                        self.assertEqual(
                            sorted(tenant_groups(tenant, user).values_list("pk", flat=True)),
                            sorted(groups_before(tenant, user).values_list("pk", flat=True)))
                        self.assertEqual(user_can_access_tenant(user, tenant),
                                         reaches(user, tenant))


class SizeTests(_Base):
    def rows(self, qs) -> int:
        """The most rows any step of the query handles."""
        sql, params = qs.query.sql_with_params()
        with connection.cursor() as c:
            c.execute(f"EXPLAIN (ANALYZE, FORMAT JSON) {sql}", params)
            plan = c.fetchone()[0]
        plan = json.loads(plan) if isinstance(plan, str) else plan
        most, stack = 0, [plan[0]["Plan"]]
        while stack:
            node = stack.pop()
            most = max(most, node["Actual Rows"] * node["Actual Loops"])
            stack += node.get("Plans", [])
        return most

    def test_colleagues_do_not_multiply(self):
        tenant = self.tenant("A")
        crews = [Group.objects.create(name=f"G{n}") for n in range(10)]
        people = User.objects.bulk_create([User(username=f"u{n}") for n in range(300)])
        profiles = [UserProfile.objects.get_or_create(user=u, defaults={"role": "custom"})[0]
                    for u in people]
        UserProfile.tenants.through.objects.bulk_create([
            UserProfile.tenants.through(userprofile=p, tenant=tenant) for p in profiles])
        User.groups.through.objects.bulk_create([
            User.groups.through(user=u, group=crews[n % 10]) for n, u in enumerate(people)])
        for n in range(20):
            self.grant(tenant, users=people[n * 10:n * 10 + 10], groups=crews)
        with connection.cursor() as c:
            c.execute("ANALYZE")
        me = people[0]
        # 300 members, 200 links to people, 200 to groups: read, not multiplied.
        for qs in (user_tenants(me), held_by(me), tenant_groups(tenant, me)):
            self.assertLessEqual(self.rows(qs), 400)
        self.assertGreater(self.rows(tenants_before(me)), 10_000)
