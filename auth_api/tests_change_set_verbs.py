"""Who may merge and approve change sets after the upgrade (migration 0074), and
that merging without approval is never handed out by "all types"."""
from __future__ import annotations

import importlib

from django.apps import apps as django_apps
from django.contrib.auth.models import Group, User
from django.test import TestCase

from auth_api import rbac
from auth_api.builtin_groups import (
    APPROVE_VERBS,
    BUILTINS,
    MERGE_VERBS,
    ensure_builtin_groups,
    grant_names,
)
from auth_api.models import ObjectPermission, UserProfile
from auth_api.object_types import ACTIONS
from core.models import Organization, Tenant

MIGRATION = importlib.import_module("auth_api.migrations.0074_change_set_verbs")


class ChangeSetVerbTests(TestCase):
    def setUp(self):
        ensure_builtin_groups()
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")

    def _user(self, name, *, group=None, types=(), actions=()):
        user = User.objects.create_user(name, password="x")
        UserProfile.objects.create(user=user).tenants.add(self.tenant)
        if group:
            user.groups.add(Group.objects.get(name=group))
        if types:
            perm = ObjectPermission.objects.create(
                name=name, object_types=list(types), actions=list(actions))
            perm.users.add(user)
        return user

    def may(self, user, verb):
        return rbac.has_action(user, self.tenant, "changeset", verb)

    def test_the_built_in_roles(self):
        for group, merge, approve in (("Administrator", True, True), ("Operator", True, False),
                                      ("Read-only", False, False)):
            user = self._user(f"u-{group}", group=group)
            self.assertEqual((self.may(user, "merge"), self.may(user, "approve"),
                              self.may(user, "merge_unapproved")), (merge, approve, False), group)

    def test_all_types_with_every_verb_does_not_skip_the_second_person(self):
        user = self._user("every", types=["*"], actions=ACTIONS)
        self.assertTrue(self.may(user, "approve"))
        self.assertFalse(self.may(user, "merge_unapproved"))
        self.assertNotIn("merge_unapproved",
                         rbac.effective_actions(user, self.tenant)["changeset"])
        self.assertFalse(rbac.restrict_queryset(
            Tenant.objects.all(), user, self.tenant, "changeset", "merge_unapproved").exists())
        named = self._user("named", types=["changeset"], actions=["merge_unapproved"])
        self.assertTrue(self.may(named, "merge_unapproved"))

    def test_upgrade(self):
        self.assertEqual((tuple(MIGRATION.MERGE_VERBS), tuple(MIGRATION.APPROVE_VERBS)),
                         (MERGE_VERBS, APPROVE_VERBS))
        before = {name: [a for a in acts if a not in (*MERGE_VERBS, *APPROVE_VERBS)]
                  for name, _d, acts, _t in BUILTINS}
        for name, acts in before.items():
            ObjectPermission.objects.filter(name__in=grant_names(name)).update(actions=acts)
        changes = self._user("changes", types=["*"], actions=["view", "change"])
        looks = self._user("looks", types=["*"], actions=["view"])
        racks = self._user("racks", types=["rack"], actions=["view", "change"])
        for _ in range(2):
            MIGRATION.forwards(django_apps, None)
        for name, _d, acts, _t in BUILTINS:
            perm = ObjectPermission.objects.filter(name__in=grant_names(name)).first()
            self.assertEqual(sorted(perm.actions), sorted(acts), name)
        self.assertEqual([self.may(u, "merge") for u in (changes, looks, racks)],
                         [True, False, False])
        self.assertFalse(self.may(changes, "approve"))
