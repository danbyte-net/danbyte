"""A saved login's password is in no answer, table or log (in the style of
auth_api/tests_people_sweep.py).

A marked password sits in a login of each kind: one's own, a machine's, a
shared one. They are saved, changed, shown, used in a terminal and refused. Then
everything Danbyte says is read: every URL under /api/ as the owner, a colleague
and an administrator, every column of every table, and every log line on the
way. A new endpoint, model or log line is covered without touching this file."""
from __future__ import annotations

import base64
import json
import logging
import re

from django.contrib.auth.models import User
from django.db import connection, transaction
from django.test import override_settings
from rest_framework.test import APIClient

from audit.models import ChangeLogEntry
from auth_api import tests_people_sweep as people
from auth_api.object_types import ACCESS_TYPES, ACTIONS, registry_payload
from auth_api.proof_testing import proved

from .models import DeviceCredential, PersonalLogin, SharedCredential, StoredSecret, TrustedHost
from .tests_ssh_fake import signed_in
from .tests_terminal_login import Machine, _Logins

SECRETS = {"personal": "Zq7-personal-marked", "device": "Zq7-device-marked",
           "shared": "Zq7-shared-marked", "typed": "Zq7-typed-marked",
           "old": "Zq7-replaced-marked"}


def _forms(word: str) -> list[str]:
    """As it is, and as somebody would have encoded it without thinking."""
    raw = word.encode()
    out = [word, raw.hex()]
    for lead in range(3):
        b64 = base64.b64encode(b"x" * lead + raw).decode()
        out.append(b64[4 if lead else 0: len(b64) - 4])
    return out


MARKS = re.compile("|".join(re.escape(f) for w in SECRETS.values() for f in _forms(w)))


class _Lines(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.DEBUG)
        self.lines = []

    def emit(self, record):
        self.lines.append(self.format(record))


@override_settings(API_STRICT_QUERY_PARAMS=False, DISCOVERY_ENABLED=True)
class LoginsSweepTests(_Logins):
    paths, fill = people.SweepTests.paths, people.SweepTests.fill

    def setUp(self):
        super().setUp()
        self.log = _Lines()
        root = logging.getLogger()
        level = root.level
        root.addHandler(self.log)
        root.setLevel(logging.DEBUG)
        self.addCleanup(root.setLevel, level)
        self.addCleanup(root.removeHandler, self.log)
        self.configure(personal_login_show_own=True)
        everything = [t["slug"] for t in registry_payload() if t["slug"] not in ACCESS_TYPES]
        self.grant(self.ann, everything, list(ACTIONS))
        self.bob, self.root = self.person("bob"), self.person("root")
        self.grant(self.bob, everything, list(ACTIONS))
        User.objects.filter(pk=self.root.pk).update(is_superuser=True)

    def client_of(self, user):
        client = APIClient(HTTP_HOST="danbyte.test", raise_request_exception=False)
        client.cookies["sessionid"] = signed_in(User.objects.get(pk=user.pk), self.tenant)
        return client

    def make(self):
        """Save, replace, show, use and refuse one of each, over the API."""
        me = self.client_of(self.ann)
        proved(me)
        mine = me.post("/api/me/logins/", {
            "name": "AD admin", "kind": "ssh_password", "username": "adm-ann",
            "password": SECRETS["old"]}, format="json").json()
        me.patch(f"/api/me/logins/{mine['id']}/", {"password": SECRETS["personal"]},
                 format="json")
        # Wrong ones, whose answers must not quote them.
        said = [me.post("/api/me/logins/", {
            "name": "bad", "kind": "ssh_key", "username": "x",
            "private_key": f"-----BEGIN {SECRETS['personal']}"}, format="json"),
            me.post("/api/me/logins/", {"name": "", "kind": "?", "username": "a b",
                                        "password": SECRETS["personal"]}, format="json")]
        me.delete(f"/api/monitoring/device-credentials/{self.cred.pk}/")
        self.cred = DeviceCredential.objects.get(pk=me.post(
            "/api/monitoring/device-credentials/", {
                "device": str(self.device.pk), "name": "kept", "kind": "ssh_password",
                "username": "netadmin", "password": SECRETS["device"]}, format="json").json()["id"])
        shared = me.post("/api/monitoring/shared-credentials/", {
            "name": "ops", "kind": "ssh_password", "username": "ops", "all_hosts": True,
            "password": SECRETS["shared"]}, format="json").json()
        shown = [me.post(f"/api/me/logins/{mine['id']}/show/"),
                 me.post(f"/api/monitoring/device-credentials/{self.cred.pk}/reveal/"),
                 me.post(f"/api/monitoring/shared-credentials/{shared['id']}/reveal/")]
        # The one place each may be read, by who may: else this test sees nothing.
        for r, kind in zip(shown, ("personal", "device", "shared"), strict=True):
            self.assertEqual(r.json()["secret"]["password"], SECRETS[kind])
        for r in said:
            self.assertEqual(r.status_code, 400)
            self.assertIsNone(MARKS.search(r.content.decode()))

        async def scene(m):
            for choice, kind in ((f"personal:{mine['id']}", "personal"),
                                 (f"device:{self.cred.pk}", "device"),
                                 (f"shared:{shared['id']}", "shared")):
                m.password = SECRETS[kind]
                self.assertEqual((await self.answer(choice, accept=m.fingerprint))["t"], "ready")
                m.password = "another"
                self.assertEqual((await self.answer(choice, accept=m.fingerprint))["code"],
                                 "login_refused")
            return m.secrets

        got = self.run_(scene, machine=Machine())
        self.assertEqual(set(got), {SECRETS["personal"], SECRETS["device"], SECRETS["shared"]})
        self.rows = {m._meta.label_lower: m.objects.first() for m in (
            PersonalLogin, DeviceCredential, SharedCredential, ChangeLogEntry, TrustedHost)}
        self.rows.update({"api.device": self.device, "core.tenant": self.tenant,
                          "auth.user": self.ann, "api.site": self.site})

    def read(self, user) -> dict[str, str]:
        client, found, n = self.client_of(user), {}, 0
        entries = ChangeLogEntry.objects.values_list("pk", flat=True)
        extra = [f"/api/people/{self.ann.pk}/logins/", f"/api/people/{self.ann.pk}/access/",
                 f"/api/monitoring/terminal-logins/?device={self.device.pk}",
                 "/api/search/?q=marked", "/api/changelog/?page_size=500",
                 "/api/changelog/?search=marked",
                 *[f"/api/io/{t['slug']}/export/?fmt=csv" for t in registry_payload()],
                 *[f"/api/changelog/{pk}/" for pk in entries]]
        for route, callback in [*people.api_routes(), *((p, None) for p in extra)]:
            for path in self.paths(route, callback) if callback else [route]:
                try:
                    with transaction.atomic():
                        r = client.get(path)
                        body = b"".join(r.streaming_content) if r.streaming else r.content
                        transaction.set_rollback(True)
                except Exception:  # noqa: BLE001 - half a page; not what is tested
                    continue
                n += r.status_code == 200
                if m := MARKS.search(body.decode("utf-8", "replace")):
                    found[f"{user} {path}"] = m.group()
        self.assertGreater(n, 150, "the sweep reads next to nothing")
        return found

    def test_nothing_says_it(self):
        self.make()
        found = {}
        for user in (self.ann, self.bob, self.root):
            found |= self.read(user)
        self.assertEqual(found, {})

        # The tables, every column of every row.
        with connection.cursor() as c:
            for table in connection.introspection.table_names(c):
                c.execute(f'SELECT to_jsonb(t)::text FROM "{table}" t')
                for (row,) in c.fetchall():
                    if MARKS.search(row):
                        found[table] = "a row"
        self.assertEqual(found, {})
        # Opened with the install's key, a personal one is still sealed.
        for row in StoredSecret.objects.filter(ref__startswith="personal-logins/"):
            self.assertIsNone(MARKS.search(json.dumps(row.value)))

        self.assertGreater(len(self.log.lines), 50)
        self.assertEqual([line for line in self.log.lines if MARKS.search(line)], [])

    def test_the_marks_are_found_in_any_dress(self):
        for word in SECRETS.values():
            for text in (word, f'{{"p":"{word}"}}', word.encode().hex(),
                         base64.b64encode(f"user:{word}".encode()).decode()):
                self.assertIsNotNone(MARKS.search(text), text)
