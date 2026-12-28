"""*Prove it's you* as a setting (auth_api.prove, auth_api.prove_setting).

Every test that is about being asked runs here for the other two choices as well:
under *Only for secrets* it has to pass as it stands, and under *Off* nothing in it
may ask. So a new place that asks, and has its test, is covered by itself."""
from __future__ import annotations

import ast
import contextlib
import inspect
from importlib import import_module
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import SimpleTestCase
from rest_framework.test import APIClient, APITestCase

from audit.models import ChangeLogEntry
from auth_api import prove
from auth_api.models import ApiToken, UserProfile, generate_api_key, hash_api_key
from auth_api.proof_testing import proved
from core.models import DeploymentSettings, Notification, Organization, Tenant

from .models import PersonalLogin
from .tests_login_review import UsingOnesOwnTests, _Review
from .tests_personal_logins import URL as MINE
from .tests_personal_logins import _Base as _Personal

SETTING = "/api/deployment/prove/"
#: Where being asked is tested. ``test_every_file_is_here`` keeps it whole.
FILES = ("api.tests_asking_rows", "auth_api.tests_prove", "auth_api.tests_mfa",
         "monitoring.tests_connect_addresses", "monitoring.tests_login_review",
         "monitoring.tests_logins_sweep", "monitoring.tests_login_picks",
         "monitoring.tests_personal_logins", "monitoring.tests_secret_sending",
         "monitoring.tests_shared_credentials", "monitoring.tests_terminal_login")
#: About the one's own authenticator, which asks under every choice, and about the
#: twelve hours, which only *Always* has.
ACCOUNT = ("auth_api.tests_mfa",)
ONLY_ALWAYS = {"UsingOnesOwnTests"}


def choose(ask: str, minutes: int = 5) -> None:
    DeploymentSettings.load()
    DeploymentSettings.objects.filter(pk=1).update(prove_ask=ask, prove_minutes=minutes)


def _asking():
    """``(class, its tests that are about being asked)`` in :data:`FILES`."""
    for name in FILES:
        module = import_module(name)
        for cls in vars(module).values():
            if not (inspect.isclass(cls) and cls.__module__ == name):
                continue
            tests = [n for n, f in vars(cls).items() if n.startswith("test_") and callable(f)
                     and "proof_required" in inspect.getsource(f)]
            if tests:
                yield name, cls, tests


def _under(cls, tests, ask, wrap=None):
    """``cls`` with only ``tests``, run with ``ask`` chosen."""
    def setUp(self):
        cls.setUp(self)
        choose(ask)

    body = {n: None for n in dir(cls) if n.startswith("test_")}
    body |= {n: wrap(getattr(cls, n)) if wrap else getattr(cls, n) for n in tests}
    return type(f"{cls.__name__}_{ask}", (cls,), {**body, "setUp": setUp,
                                                 "__module__": __name__})


def _never_asks(test):
    """The test's own expectations are those of *Always*; here only that
    nothing asks on the way, as far as it gets."""
    def run(self):
        from . import terminal_login

        real, asked = terminal_login._verdict, []

        def verdict(*args, **kw):
            refused, keep = real(*args, **kw)
            if refused is not None and refused.code == "proof_required":
                asked.append(refused.data)
            return refused, keep

        def asks(*args, **kw):
            asked.append(args)
            return prove.PermissionDenied({"code": "proof_required"})

        @contextlib.contextmanager
        def each(*_a, **_kw):
            with contextlib.suppress(AssertionError, KeyError, TypeError):
                yield

        with mock.patch.object(terminal_login, "_verdict", verdict), \
                mock.patch.object(self, "subTest", each), \
                mock.patch.object(prove, "asks", asks):
            with contextlib.suppress(AssertionError, KeyError, TypeError, IndexError,
                                     AttributeError):
                test(self)
        self.assertEqual(asked, [])
    return run


for _file, _cls, _tests in list(_asking()):
    if _cls.__name__ not in ONLY_ALWAYS:
        _made = _under(_cls, _tests, "secrets")
        globals()[_made.__name__] = _made
    if _file not in ACCOUNT:
        _made = _under(_cls, _tests, "off", _never_asks)
        globals()[_made.__name__] = _made
del _made, _cls, _tests, _file


class CodeTests(SimpleTestCase):
    def test_every_file_is_here(self):
        root, found = Path(settings.BASE_DIR), set()
        for path in root.rglob("tests*.py"):
            name = path.relative_to(root).as_posix()
            if any(s in name for s in (".venv", "node_modules", "site-packages")):
                continue
            if "proof_required" in path.read_text():
                found.add(name[:-3].replace("/", "."))
        self.assertEqual(found - set(FILES) - {__name__}, set())

    def test_one_place_decides(self):
        """Nothing else reads the setting, or counts seconds itself."""
        root, found = Path(settings.BASE_DIR), set()
        for path in root.rglob("*.py"):
            name = path.relative_to(root).as_posix()
            if any(s in name for s in ("tests", ".venv", "node_modules", "migrations",
                                       "site-packages")):
                continue
            for node in ast.walk(ast.parse(path.read_text())):
                word = getattr(node, "attr", "") or getattr(node, "id", "")
                if word in ("prove_ask", "prove_minutes", "proved_within"):
                    found.add(name)
        self.assertEqual(found, {"auth_api/prove.py", "auth_api/prove_setting.py",
                                 "core/models.py",  # where they are declared
                                 "core/management/commands/prove_its_you.py"})


class OwnLoginTests(UsingOnesOwnTests):
    """The twelve hours are what *Only for secrets* leaves out."""

    def test_no_question_every_twelve_hours(self):
        for ask in ("secrets", "off"):
            choose(ask)
            self.assertEqual(self._uses(None)[0]["t"], "ready", ask)
            PersonalLogin.objects.all().delete()


for _name in [n for n in dir(UsingOnesOwnTests) if n.startswith("test_")]:
    setattr(OwnLoginTests, _name, None)


class StaysTests(_Review):
    """What *Off* does not change."""

    def setUp(self):
        super().setUp()
        choose("off")
        self.proof()
        self.reveal = f"/api/monitoring/device-credentials/{self.cred.pk}/reveal/"

    def test_rights_tokens_and_the_log(self):
        self.assertEqual(self.client.post(self.reveal).status_code, 403)  # no reveal
        self.grant(self.ann, ["devicecredential"], ["view", "change", "reveal"])
        self.assertEqual(self.token().post(self.reveal).json()["code"], "token_no_secrets")
        read = ChangeLogEntry.objects.filter(action="reveal", object_id=str(self.cred.pk))
        self.assertFalse(read.exists())
        self.assertEqual(self.client.post(self.reveal).status_code, 200)
        self.assertEqual(read.get().user_name, "ann")

    def test_an_accepted_key_belongs_to_its_address(self):
        async def scene(m):
            first = await self.answer(f"device:{self.cred.pk}")
            await self.apart(self.move)
            again = await self.answer(f"device:{self.cred.pk}")
            return first["t"], again["code"]

        self.assertEqual(self.run_(scene), ("ready", "hostkey_nobody"))

    def test_a_new_one_has_to_be_accepted_and_then_is(self):
        self.grant(self.ann, ["sshhostkey"], ["view", "change"])

        async def scene(m):
            asked = await self.answer(f"device:{self.cred.pk}")
            then = await self.answer(f"device:{self.cred.pk}", accept=m.fingerprint)
            return asked["code"], then["t"]

        self.assertEqual(self.run_(scene, accept=False), ("hostkey_confirm", "ready"))

    def test_the_authenticator_still_asks(self):
        r = self.client.post("/api/auth/mfa/totp/setup/", {}, format="json")
        self.assertEqual((r.status_code, r.json().get("code")), (403, "proof_required"),
                         r.content)


class PersonalStaysTests(_Personal):
    def test_a_login_of_ones_own_is_ones_own(self):
        choose("off")
        login = self.save_one()
        other = self.signed_in(self.person("root", superuser=True))
        self.assertEqual(other.post(f"{MINE}{login.pk}/show/").status_code, 403)
        DeploymentSettings.objects.update(personal_login_show_own=True)
        self.assertEqual(other.post(f"{MINE}{login.pk}/show/").status_code, 404)
        self.assertEqual(self.client.post(f"{MINE}{login.pk}/show/").status_code, 200)


class SettingTests(APITestCase):
    def setUp(self):
        self.tenant = Tenant.objects.create(
            org=Organization.objects.create(name="O", slug="o"), name="T", slug="t")
        self.root, self.other = (self.person(n, superuser=True) for n in ("root", "other"))
        self.client.force_login(self.root)

    def person(self, name, superuser=False, role="custom"):
        user = User.objects.create_user(name, password="x", is_superuser=superuser)
        profile = UserProfile.objects.get_or_create(user=user)[0]
        profile.role = role
        profile.save()
        profile.tenants.add(self.tenant)
        return user

    def put(self, ask, minutes=5, client=None, **headers):
        return (client or self.client).put(SETTING, {"ask": ask, "minutes": minutes},
                                           format="json", **headers)

    def now(self):
        row = DeploymentSettings.load()
        return row.prove_ask, row.prove_minutes

    def test_asking_less_asks_once_more_and_the_others_hear(self):
        self.assertEqual(self.client.get(SETTING).json(), {
            "ask": "always", "minutes": 5, "may_change": True, "method": "password"})
        for ask, minutes in (("off", 5), ("secrets", 5), ("always", 6)):
            r = self.put(ask, minutes)
            self.assertEqual((r.status_code, r.json()["code"]), (403, "proof_required"))
        self.assertEqual(self.now(), ("always", 5))
        proved(self.client)
        self.assertEqual(self.put("off").status_code, 200)
        self.assertEqual(self.now(), ("off", 5))
        told = Notification.objects.get()
        self.assertEqual((told.user, told.actor_name), (self.other, "root"))
        self.assertIn("It was Always, again after 5 minutes.", told.body)
        entry = ChangeLogEntry.objects.filter(object_type="core.deploymentsettings").first()
        self.assertEqual((entry.user_name, entry.changes["prove_ask"]["new"]), ("root", "off"))
        self.assertTrue(entry.access)
        # Back to asking takes nothing and tells nobody; nor does saving it again.
        proved(self.client, ago=3600)
        self.assertEqual(self.put("secrets", 1).status_code, 200)
        self.assertEqual(self.put("secrets", 1).status_code, 200)
        self.assertEqual(Notification.objects.count(), 1)

    def test_a_long_proof_is_too_old_for_the_setting_itself(self):
        choose("always", 60)
        proved(self.client, ago=20 * 60)
        self.assertEqual(self.put("off", 60).json()["code"], "proof_required")
        self.assertIn("five minutes", self.put("off", 60).json()["counts"])

    def test_who_and_what_may_not(self):
        admin = APIClient()
        admin.force_login(self.person("admin", role="admin"))
        proved(admin)
        self.assertFalse(admin.get(SETTING).json()["may_change"])
        self.assertEqual(self.put("off", client=admin).status_code, 403)
        anybody = APIClient()
        anybody.force_login(self.person("anybody"))
        self.assertEqual(anybody.get(SETTING).status_code, 403)
        key = generate_api_key()
        ApiToken.objects.create(user=self.root, tenant=self.tenant, name="ci", reads_secrets=True,
                                key_hash=hash_api_key(key), prefix=key[:11])
        token = APIClient()
        token.credentials(HTTP_AUTHORIZATION=f"Token {key}")
        self.assertIn(self.put("off", client=token).status_code, (401, 403))
        proved(self.client)
        with mock.patch("audit.context.current_via", return_value="chat"):
            self.assertEqual(self.put("off").status_code, 403)
        # The other settings' form doesn't take it.
        self.client.put("/api/deployment/email/", {"prove_ask": "off", "prove_minutes": 60},
                        format="json")
        self.assertEqual(self.now(), ("always", 5))
        for body in (("never", 5), ("off", 0), ("off", 61)):
            self.assertEqual(self.put(*body).status_code, 400)

    def test_how_long_a_proof_counts(self):
        request = mock.Mock(session={prove.KEY: {"user": 1, "at": 0}})
        for minutes, words in ((1, "a minute"), (5, "five minutes"), (45, "45 minutes")):
            choose("always", minutes)
            self.assertIn(words, prove.counts())
            with mock.patch.object(prove.time, "time", return_value=minutes * 60 - 1):
                self.assertTrue(prove.passes(request.session, 1))
            with mock.patch.object(prove.time, "time", return_value=minutes * 60 + 1):
                self.assertFalse(prove.passes(request.session, 1))
            self.assertLessEqual(prove.lasts(prove.ACCOUNT), 300)
        self.assertNotIn("host keys", prove.counts(keys=True))  # 45 is longer than 30

    def test_on_the_server(self):
        call_command("prove_its_you", ask="secrets", minutes=10, stdout=mock.Mock())
        self.assertEqual(self.now(), ("secrets", 10))
        self.assertEqual(Notification.objects.count(), 2)

    def test_an_install_that_did_not_ask_before_using_one(self):
        from django.apps import apps

        move = import_module("core.migrations.0089_prove_setting").from_personal_logins
        rows = mock.Mock()
        with mock.patch.object(apps, "get_model", return_value=mock.Mock(objects=rows)):
            move(apps, None)
        rows.filter.assert_called_once_with(personal_login_ask=False)
        rows.filter.return_value.update.assert_called_once_with(prove_ask="secrets")
