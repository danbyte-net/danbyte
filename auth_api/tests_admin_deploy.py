"""The built-in Administrator grant lists deploy (0.22, migration 0070).

Administrators manage the grants and could give themselves deploy, so
withholding it protected nothing; Operator and Read-only stay without it.
"""
from __future__ import annotations

import contextlib
import importlib
import io

from django.apps import apps as django_apps
from django.contrib.auth.models import Group, User
from django.test import SimpleTestCase, TestCase

from auth_api import rbac
from auth_api.builtin_groups import (
    ADMIN_DEPLOY_VERBS,
    BUILTINS,
    ensure_builtin_groups,
    grant_names,
)
from auth_api.models import ObjectPermission, UserProfile
from core.models import Organization, Tenant

MIGRATION = importlib.import_module("auth_api.migrations.0070_administrator_deploy")
BEFORE = ["view", "add", "change", "delete", "view_credits", "view_cost"]


def _run():
    with contextlib.redirect_stdout(io.StringIO()) as out:
        MIGRATION.forwards(django_apps, None)
    return out.getvalue()


class SeedTests(SimpleTestCase):
    def test_the_migration_froze_the_same_verb(self):
        self.assertEqual(tuple(MIGRATION.VERBS), ADMIN_DEPLOY_VERBS)

    def test_only_administrator_lists_deploy(self):
        for name, _desc, actions, _types in BUILTINS:
            with self.subTest(group=name):
                self.assertEqual("deploy" in actions, name == "Administrator")


class EngineTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        ensure_builtin_groups()
        org = Organization.objects.create(name="O", slug="o")
        cls.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        cls.users = {}
        for name in ("Administrator", "Operator", "Read-only"):
            u = User.objects.create_user(f"{name.lower()}-deploy", password="x")
            UserProfile.objects.create(user=u).tenants.add(cls.tenant)
            u.groups.add(Group.objects.get(name=name))
            cls.users[name] = u

    def test_only_administrators_deploy_blueprints(self):
        for name, user in self.users.items():
            with self.subTest(group=name):
                self.assertEqual(
                    rbac.has_action(user, self.tenant, "blueprint", "deploy"),
                    name == "Administrator")


class MigrationTests(TestCase):
    def setUp(self):
        ensure_builtin_groups()
        self.admin_group = Group.objects.get(name="Administrator")
        self.operator_group = Group.objects.get(name="Operator")
        ObjectPermission.objects.filter(name__in=grant_names("Administrator")).delete()
        self.seeded = []
        for name in grant_names("Administrator"):
            perm = ObjectPermission.objects.create(
                name=name, object_types=["*", "user", "group", "objectpermission"],
                actions=list(BEFORE))
            perm.groups.add(self.admin_group)
            self.seeded.append(perm)

    def _actions(self, perm):
        perm.refresh_from_db()
        return list(perm.actions)

    def test_upgrade_adds_deploy_once(self):
        _run()
        _run()
        for perm in self.seeded:
            self.assertEqual(self._actions(perm), [*BEFORE, "deploy"])

    def test_operator_read_only_and_copies_are_untouched(self):
        copy = ObjectPermission.objects.create(
            name="Administrator copy", object_types=["*"], actions=list(BEFORE))
        copy.groups.add(self.admin_group)
        others = list(ObjectPermission.objects.filter(
            name__in=[*grant_names("Operator"), *grant_names("Read-only")]))
        before = {p.pk: list(p.actions) for p in [copy, *others]}
        _run()
        for perm in [copy, *others]:
            self.assertEqual(self._actions(perm), before[perm.pk], perm.name)

    def test_a_grant_shared_with_another_group_is_left_with_a_note(self):
        perm = self.seeded[0]
        perm.groups.add(self.operator_group)
        out = _run()
        self.assertEqual(self._actions(perm), BEFORE)
        self.assertIn(perm.name, out)
