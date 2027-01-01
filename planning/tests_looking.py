"""Looking at Danbyte with a change set in it (planning.looking): right,
private, and without a trace."""
from __future__ import annotations

import contextlib
import json
import re
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core.cache import cache
from django.db import connection, transaction
from django.db.models.expressions import RawSQL
from django.test import SimpleTestCase
from django.test.utils import CaptureQueriesContext
from django.urls import URLResolver, get_resolver
from redis.connection import AbstractConnection as Connection
from rest_framework.test import APIClient

from api import list_summaries
from api.models import (
    VLAN,
    Cable,
    Device,
    Interface,
    InterfaceTemplate,
    IPAddress,
    Prefix,
    Rack,
    Site,
)
from auth_api import rbac
from core import looking as private
from core.models import TenantSettings

from . import change_sets as engine
from . import looking as looked
from .change_set_writes import rules, template
from .looking import looking
from .models import AfterRow, ChangeSet
from .tests_change_set_types import _EveryType
from .tests_change_sets import _Sets
from .viewing import _ASIDE, _FILES


class _Look(_Sets):
    def look(self, path, cs=None, status=200, shows="now"):
        cs = cs or self.set
        r = self.client.get(path, HTTP_X_DANBYTE_VIEW=str(cs.pk))
        self.assertEqual(r.status_code, status, (path, r.content[:300]))
        if shows == "live":
            self.assertEqual(r["X-Danbyte-View"], "live", path)
        elif status == 200:
            self.assertEqual(r["X-Danbyte-View"], f"{cs.pk}; {shows}", path)
        return r.json()


class PictureTests(_Look):
    def test_the_pages_show_live_plus_the_set(self):
        live = Site.objects.create(tenant=self.tenant, name="Amsterdam")
        old = Site.objects.create(tenant=self.tenant, name="Old")
        self.patch(f"/api/sites/{live.pk}/", {"description": "moves"})
        self.delete(f"/api/sites/{old.pk}/")
        site, rack, switches, _cable = self.office()
        self.post("/api/prefixes/", {"cidr": "10.20.0.0/24", "site_id": site["id"]})
        got = self.look("/api/sites/")
        self.assertEqual([(s["name"], s["description"]) for s in got["results"]],
                         [("Amsterdam", "moves"), ("Utrecht", "")])
        self.assertEqual(got["count"], 2)
        rack = self.look(f"/api/racks/{rack['id']}/")
        self.assertEqual(rack["name"], "R1")
        got = self.look(f"/api/devices/?rack={rack['id']}")
        self.assertEqual([d["name"] for d in got["results"]], ["utr-sw1", "utr-sw2"])
        ports = self.look(f"/api/devices/{switches[0]['id']}/interfaces/")
        self.assertEqual(len(ports if isinstance(ports, list) else ports["results"]), 4)
        self.assertEqual(self.look("/api/cables/")["count"], 1)
        self.assertEqual(self.look("/api/prefixes/?search=10.20")["count"], 1)
        self.assertIn("utr-sw1", json.dumps(self.look("/api/search/?q=utr-sw")))
        self.assertNotIn("utr-sw1", self.client.get("/api/search/?q=utr-sw").content.decode())
        self.assertEqual(len(self.look(f"/api/topology/?site={site['id']}")["nodes"]), 2)
        self.look(f"/api/sites/{old.pk}/", status=404)
        # And nobody else sees any of it.
        self.assertEqual(self.client.get("/api/sites/").json()["count"], 2)
        for model in (Rack, Device, Cable, Interface, Prefix, IPAddress):
            self.assertEqual(model.objects.count(), 0)

    def test_the_picture_follows_the_set_and_the_live_data(self):
        site = Site.objects.create(tenant=self.tenant, name="A", description="d")
        self.patch(f"/api/sites/{site.pk}/", {"description": "mine"})
        self.assertEqual(self.look(f"/api/sites/{site.pk}/")["description"], "mine")
        # Somebody edits another field live: both show.
        Site.objects.filter(pk=site.pk).update(name="B")
        got = self.look(f"/api/sites/{site.pk}/")
        self.assertEqual((got["name"], got["description"]), ("B", "mine"))
        self.patch(f"/api/sites/{site.pk}/", {"description": "mine too"})
        self.assertEqual(self.look(f"/api/sites/{site.pk}/")["description"], "mine too")
        with mock.patch("planning.viewing.SMALL", 0):
            self.patch(f"/api/sites/{site.pk}/", {"description": "later"})
            got = self.look(f"/api/sites/{site.pk}/", shows="reviewed")
            self.assertEqual(got["description"], "mine too")

    def test_a_summary_that_was_never_built_is_live(self):
        """Not the set's devices alone. The live read builds it."""
        Device.objects.create(tenant=self.tenant, name="old", device_type=self.dtype)
        self.office()
        self.review()
        self.look("/api/port-utilization/", shows="live")
        self.assertEqual(self.look("/api/port-utilization/")["count"], 2)

    def test_the_picture_goes_when_the_set_is_done(self):
        self.office()
        token = self.review()["review"]["token"]
        self.assertTrue(self.set.after_rows.exists())
        self.merge(token)
        self.assertFalse(self.set.after_rows.exists())
        other = self._new_set("Second")
        self.post("/api/sites/", {"name": "x"}, cs=other)
        self.look("/api/sites/", cs=other)
        self.client.post(f"/api/change-sets/{other.pk}/close/")
        self.assertFalse(other.after_rows.exists())
        self.look("/api/sites/", cs=other, shows="live")

    def test_a_picture_that_fails_is_tried_once(self):
        self.office()
        with mock.patch.object(engine, "run_undone", side_effect=private.NotHere("x")) as run:
            for _ in range(3):
                self.look("/api/sites/", shows="live")
            self.assertEqual(run.call_count, 1)

    def test_looking_writes_locks_and_leaves_nothing(self):
        self.office()
        self.review()
        rows = AfterRow.objects.count()
        with CaptureQueriesContext(connection, ) as ran:
            self.look("/api/devices/")
        verbs = {q["sql"].split()[0].upper() for q in ran}
        self.assertLessEqual(verbs, {"SELECT", "WITH", "SAVEPOINT", "RELEASE", "ROLLBACK", "SET"})
        self.assertFalse([q for q in ran if "FOR UPDATE" in q["sql"]])
        self.assertEqual(AfterRow.objects.count(), rows)
        with self.assertRaises(private.NotHere), looking(self.set):
            Site.objects.create(tenant=self.tenant, name="x")


#: What was done, not what is: only a merge writes history.
_HISTORY = re.compile(r"^/api/changelog/|/versions/$")


#: These need something else than the database: the engines' state in Redis, a
#: library on the internet, a DNS server. The page is told, and shows all of
#: them live.
ALWAYS_LIVE = re.compile(r"^/api/(monitoring/(engine-health|stats)/|model-packs/library/"
                         r"|dns-zones/[^/]+/records/)")


#: The first read of these makes their row, or builds their summary.
_MAKES_ITS_ROW = re.compile(
    r"settings/$|^/api/monitoring/engines/|^/api/(?:port-utilization|macs)/$")


def answers(get, paths) -> dict:
    """``{path: (status, body without times)}``."""
    out = {}
    for path in paths:
        r = get(path)
        text = re.sub(r'"\d{4}-\d\d-\d\dT[^"]*"', '"T"', r.content.decode(errors="replace"))
        try:
            body = json.loads(text)
        except ValueError:  # a drawing or a file
            body = r.get("Content-Type")
        out[path] = (r.status_code, body)
    return out


@contextlib.contextmanager
def let_go():
    """The block's locks end with it. A test is one transaction, and one that
    reads every table would hold thousands."""
    with transaction.atomic():
        yield
        transaction.set_rollback(True)


#: Rows inside another record, by keys only they have. They get an id of
#: their own each time they are written.
_NEW_ID_EACH_TIME = (
    {"id", "application", "position"},  # a member of a group
    {"id", "part_number", "length_unit", "color_name"},  # "Sold in" on a cable type
    {"id", "part_number", "cable_type", "recent"},  # and found by its search
)


def settled(value):
    """Lists that come in no order of their own, in one."""
    if isinstance(value, dict):
        if any(row <= value.keys() for row in _NEW_ID_EACH_TIME):
            value = {**value, "id": None}
        return {k: settled(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return sorted((settled(v) for v in value), key=lambda v: json.dumps(v, sort_keys=True))
    return value


#: What may be sent while looking: the greeting of a new connection, and the question
#: what the scheduler says of itself (core.job_switch), which is about no record.
_MAY_SEND = re.compile(rb"\*\d+\r\n\$\d+\r\n(HELLO|CLIENT|SELECT|AUTH|"
                       rb"GET\r\n\$\d+\r\ndanbyte:schedule:(alive|last))\r\n")


@contextlib.contextmanager
def no_redis(test):
    """Fails when a request that looks sends the shared server anything: a
    private cache that leaks, or a job that is queued."""
    sent, real = [], Connection.send_packed_command

    def send(conn, command, *args, **kwargs):
        said = b"".join(command)
        if private.active() and not _MAY_SEND.match(said):
            sent.append(said[:200])
        return real(conn, command, *args, **kwargs)

    with mock.patch.object(Connection, "send_packed_command", send):
        yield
    test.assertEqual(sent, [])


class SameAsReplayTests(_EveryType, _Look):
    """Every endpoint that reads, over a set with every type in it, answers as
    it does after the set was really run. Then live again, as before."""

    #: Not about the tenant's records, or never with a set (planning.viewing).
    ASIDE = re.compile(r"^/api/(plugins|schema|docs)")

    def paths(self, made) -> list[str]:
        lists, details = [], []
        for pattern in every_read():
            if self.ASIDE.match(pattern) or _ASIDE.match(pattern) or _FILES.search(pattern):
                continue
            if "{}" not in pattern:
                lists.append(pattern)
            elif pattern.count("{}") == 1:
                ids = made.get(pattern.split("{}")[0], ())
                details += [pattern.replace("{}", str(i)) for i in ids]
        return lists + details

    def filled(self):
        """A set that adds, edits and deletes one of every type it can."""
        table, made = self.table(), {}
        for path, body, _edit in table.values():
            new = self.post(f"/api/{path}/", body)["id"]
            made.setdefault(f"/api/{path}/", []).append(new)
        dev = self._device(name="edited")
        gone = self._device(name="gone")
        self.patch(f"/api/devices/{dev.pk}/", {"description": "x", "name": "it's \"new\" {%s}"})
        self.delete(f"/api/devices/{gone.pk}/")
        self.office()
        for pc in self.set.changes():
            made.setdefault(path_of(pc.object_type), []).append(str(pc.object_id))
        made["/api/devices/"].append(str(self.dev.pk))
        return {k: list(dict.fromkeys(v)) for k, v in made.items()}

    def test_every_read(self):
        made = self.filled()
        self.assertTrue(self.review()["review"]["ok"])
        paths = self.paths(made)
        self.assertGreater(len(paths), 600)

        def live_now(path):
            if _MAKES_ITS_ROW.search(path):
                return self.client.get(path)
            with let_go():
                return self.client.get(path)

        for path in filter(_MAKES_ITS_ROW.search, paths):
            live_now(path)
        before = answers(live_now, paths)

        def alone(path):
            with (contextlib.suppress(private.NotHere), let_go(), private.private(),
                  rbac.short_memo()):
                r = self.client.get(path)
            return r

        with engine._undone():
            run = engine.Run(self.tenant, self.admin)
            for pc in engine.Graph(self.set.changes()).ordered():
                run.write(pc)
            for kind in list_summaries.kinds():
                list_summaries.flush(kind, self.tenant)
            replayed = answers(alone, paths)
        shown, live = {}, []

        def look(path):
            r = self.client.get(path, HTTP_X_DANBYTE_VIEW=str(self.set.pk))
            shown[path] = r.get("X-Danbyte-View", "")
            return r

        with no_redis(self):
            looked = answers(look, paths)
        wrong = []
        for path in paths:
            if shown[path] == "live":
                live.append(path)
            elif settled(looked[path]) != settled(replayed[path]) and not _HISTORY.search(path):
                wrong.append((path, first_difference(
                    settled(looked[path]), settled(replayed[path]))))
        after = answers(live_now, paths)
        self.assertEqual([(p, first_difference(after[p][1], before[p][1]))
                          for p in paths if after[p] != before[p]], [])
        self.assertEqual(wrong, [])
        self.assertEqual([p for p in live if not ALWAYS_LIVE.match(p)], [])


def first_difference(a, b, at="") -> str:
    if isinstance(a, dict) and isinstance(b, dict):
        for k in {**a, **b}:
            if a.get(k) != b.get(k):
                return first_difference(a.get(k), b.get(k), f"{at}.{k}")
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        mine, other = [x for x in a if x not in b], [y for y in b if y not in a]
        if len(mine) == len(other) == 1:
            return first_difference(mine[0], other[0], f"{at}[]")
        return f"{at}: only looked {str(mine)[:500]} <> only replayed {str(other)[:500]}"
    return f"{at}: {str(a)[:200]} <> {str(b)[:200]}"


def source_files():
    """The app's own code, without tests, migrations and what runs apart."""
    for path in sorted(Path(settings.BASE_DIR).glob("*/**/*.py")):
        top, *rest = path.relative_to(settings.BASE_DIR).parts
        if (top in ("backups", "scripts", "node_modules", "frontend", "docs") or top[0] == "."
                or {"migrations", "management"} & set(rest) or path.name.startswith("tests")):
            continue
        yield path


class RightsTests(_Look):
    """Nobody sees more this way than live."""

    TYPES = ["site", "device", "cable", "interface", "changeset", "rack", "prefix"]

    def setUp(self):
        super().setUp()
        self.here = Site.objects.create(tenant=self.tenant, name="Here")
        self.there = Site.objects.create(tenant=self.tenant, name="There")
        self.device = Device.objects.create(tenant=self.tenant, name="secret-sw", site=self.there,
                                            device_type=self.dtype, role=self.role)
        self.mine = Device.objects.create(tenant=self.tenant, name="my-sw", site=self.here,
                                          device_type=self.dtype, role=self.role)

    def test_what_is_hidden_live_stays_hidden(self):
        """The set moves a device of another site into the reader's, renames
        one, adds one there and one here."""
        self.patch(f"/api/devices/{self.device.pk}/", {"site_id": str(self.here.pk)})
        self.patch(f"/api/devices/{self.mine.pk}/", {"description": "seen"})
        for name, site in (("new-there", self.there), ("new-here", self.here)):
            self.post("/api/devices/", {"name": name, "site_id": str(site.pk),
                                        "device_type_id": str(self.dtype.pk),
                                        "role_id": str(self.role.pk)})
        a = Interface.objects.create(device=self.device, name="x1", type="1000base-t")
        b = Interface.objects.create(device=self.mine, name="x1", type="1000base-t")
        self.post("/api/cables/", {
            "a": [{"kind": "interface", "id": str(a.pk)}],
            "b": [{"kind": "interface", "id": str(b.pk)}]},
                  status=202)
        self.review()
        self.client.get("/api/port-utilization/")  # builds its summary
        viewer = self.member("local", self.TYPES, ["view"], sites=[self.here])
        self.as_user(viewer)
        got = self.look("/api/devices/")
        self.assertEqual({d["name"] for d in got["results"]}, {"my-sw", "new-here"})
        self.assertEqual(got["count"], 2)
        self.assertEqual(self.look(f"/api/devices/{self.mine.pk}/")["description"], "seen")
        self.look(f"/api/devices/{self.device.pk}/", status=404)
        for path in ("/api/search/?q=secret", "/api/search/?q=there",
                     "/api/topology/", "/api/lifecycle/", "/api/port-utilization/"):
            self.assertNotIn("secret-sw", json.dumps(self.look(path)), path)
            self.assertNotIn("new-there", json.dumps(self.look(path)), path)

    def test_only_who_may_see_the_set(self):
        self.office()
        self.review()
        for types, tenant in ((["site", "device"], None), (self.TYPES, self.other_tenant())):
            who = self.member(f"no-{len(types)}", types, ["view"], tenant=tenant)
            self.as_user(who)
            r = self.client.get("/api/sites/", HTTP_X_DANBYTE_VIEW=str(self.set.pk))
            self.assertEqual(r.get("X-Danbyte-View", "live"), "live")
            self.assertNotIn("Utrecht", r.content.decode())
        self.client.logout()
        r = self.client.get("/api/sites/", HTTP_X_DANBYTE_VIEW=str(self.set.pk))
        self.assertIn(r.status_code, (401, 403))

    def other_tenant(self):
        from core.models import Tenant

        return Tenant.objects.create(name="Else", slug="else", org=self.tenant.org)

    def test_a_reader_looks_and_changes_nothing(self):
        self.office()
        self.review()
        who = self.member("reads", self.TYPES, ["view"])
        self.as_user(who)
        self.assertEqual(self.look("/api/sites/")["count"], 3)
        r = self.client.post("/api/sites/", {"name": "x"}, format="json",
                             HTTP_X_DANBYTE_VIEW=str(self.set.pk))
        self.assertEqual(r.status_code, 409)

    def test_a_question_that_is_a_post_with_a_session(self):
        """As a browser asks: signed in by a cookie, with its CSRF token."""
        _site, _rack, switches, _cable = self.office()
        self.review()
        browser = APIClient(enforce_csrf_checks=True)
        browser.force_login(self.admin)
        s = browser.session
        s["current_tenant_id"] = str(self.tenant.id)
        s.save()
        token = "a" * 32
        browser.cookies["csrftoken"] = token
        view = {"HTTP_X_DANBYTE_VIEW": str(self.set.pk)}
        ask = {"device_ids": [switches[0]["id"]]}
        r = browser.post("/api/monitoring/status/", ask, format="json",
                         HTTP_X_CSRFTOKEN=token, **view)
        self.assertEqual((r.status_code, r["X-Danbyte-View"]), (200, f"{self.set.pk}; now"))
        # Without the token the view itself refuses.
        r = browser.post("/api/monitoring/status/", ask, format="json", **view)
        self.assertIn(r.status_code, (401, 403))

    def test_files_are_live_or_nothing(self):
        view = {"HTTP_X_DANBYTE_VIEW": str(self.set.pk)}
        r = self.client.post("/api/io/device/export/", {"fmt": "csv"}, format="json", **view)
        self.assertEqual((r.status_code, r.json()["code"]), (409, "not_live"))
        for path in ("/api/devices/report/", "/api/inventory/ansible/", "/api/sites/?format=csv"):
            r = self.client.get(path, **view)
            self.assertEqual((r.status_code, r.json()["code"]), (409, "not_live"), path)

    def test_without_the_header_everything_is_live(self):
        self.office()
        self.review()
        for path in ("/api/devices/", "/api/inventory/ansible/"):
            r = self.client.get(path)
            self.assertEqual(r.status_code, 200, path)
            self.assertNotIn("utr-sw1", r.content.decode(), path)

    def test_no_credential_is_kept(self):
        """Whatever a set writes, its kept rows hold none."""
        self.office()
        self.review()
        for table, row in AfterRow.objects.exclude(row=None).values_list("table", "row"):
            model = looked.model_of_table(table)
            for column in looked._secrets(model):
                self.assertIn(row.get(column), (None, ""), (table, column))


def every_read() -> list[str]:
    out = []

    def walk(patterns, before=""):
        for p in patterns:
            if isinstance(p, URLResolver):
                walk(p.url_patterns, before + str(p.pattern))
                continue
            path = template(before + str(p.pattern))
            cls = getattr(p.callback, "cls", None)
            actions = getattr(p.callback, "actions", None)
            if (path.startswith("/api/") and ".{}" not in path and cls is not None
                    and ("get" in actions if actions else hasattr(cls, "get"))):
                out.append(path)

    walk(get_resolver().url_patterns)
    return list(dict.fromkeys(out))


def path_of(label) -> str:
    return next(p for p, t in rules()["lists"].items() if t == label)


class EveryQueryTests(_Look):
    """However a statement names a table, it reads the set, or is refused."""

    def setUp(self):
        super().setUp()
        self.live = Site.objects.create(tenant=self.tenant, name="Live")
        self.patch(f"/api/sites/{self.live.pk}/", {"name": "Moved"})
        self.new = self.post("/api/sites/", {"name": "New"})
        self.review()

    def names(self, sql, params=None):
        with connection.cursor() as cur:
            cur.execute(sql, params)
            return sorted(r[0] for r in cur.fetchall())

    def test_every_shape_of_a_query(self):
        t = str(self.tenant.pk)
        for sql in (
            "SELECT name FROM api_site WHERE tenant_id = %s",
            'SELECT "api_site"."name" FROM "api_site" WHERE tenant_id = %s',
            "select s.name from api_site s where s.tenant_id = %s",
            "SELECT name FROM (SELECT * FROM api_site) z WHERE tenant_id = %s",
            "WITH x AS (SELECT * FROM api_site) SELECT name FROM x WHERE tenant_id = %s",
            "WITH RECURSIVE x AS (SELECT id, name, tenant_id FROM api_site UNION "
            "SELECT s.id, s.name, s.tenant_id FROM api_site s JOIN x ON x.id = s.id) "
            "SELECT name FROM x WHERE tenant_id = %s",
            "(SELECT name FROM api_site WHERE tenant_id = %s) UNION (SELECT 'New')",
            "SELECT name FROM api_site WHERE tenant_id = %s AND id IN (SELECT id FROM api_site)",
            "/* a note */ SELECT name FROM api_site WHERE tenant_id = %s",
            "-- a note\nSELECT name FROM api_site WHERE tenant_id = %s",
        ):
            with self.subTest(sql), looking(self.set):
                self.assertEqual(self.names(sql, [t]), ["Moved", "New"])
        with looking(self.set):
            mine = Site.objects.filter(tenant=self.tenant)
            self.assertEqual({s.name for s in mine.raw("SELECT * FROM api_site WHERE tenant_id = %s",
                                                       [t])}, {"Moved", "New"})
            self.assertEqual(sorted(mine.annotate(
                n=RawSQL("(SELECT count(*) FROM api_site x WHERE x.name = 'New')", []))
                .values_list("name", "n")), [("Moved", 1), ("New", 1)])
            self.assertEqual(mine.extra(where=["api_site.name = 'New'"]).count(), 1)
            self.assertEqual({s.name for s in mine.iterator()}, {"Moved", "New"})
            self.assertEqual({s.name for s in mine.union(mine)}, {"Moved", "New"})

    def test_what_would_slip_past_is_refused(self):
        for sql in (
            "SELECT name FROM public.api_site",
            'SELECT name FROM "public"."api_site"',
            "SELECT 1; SELECT name FROM api_site",
            "SELECT name FROM api_site FOR UPDATE",
            "SELECT name FROM api_site FOR SHARE",
            "TABLE api_site",
            "COPY api_site TO STDOUT",
            "UPDATE api_site SET name = name",
            "WITH x AS (DELETE FROM api_site RETURNING name) SELECT * FROM x",
            "DO $$ BEGIN PERFORM 1; END $$",
            "PREPARE p AS SELECT name FROM api_site",
        ):
            with self.subTest(sql), self.assertRaises(private.NotHere), looking(self.set):
                self.names(sql)
        # Caught by whoever asked: the answer still goes as a whole.
        with self.assertRaises(private.NotHere), looking(self.set):
            with contextlib.suppress(Exception):
                cache.client.get_client()
        # These go past the wrapper, so nothing outside backups may use them.
        past = re.compile(r"\.(?:callproc|copy_expert|copy_to|copy_from)\(|psycopg2?\.connect\(")
        used = [str(p) for p in source_files() if past.search(p.read_text())]
        self.assertEqual(used, [])

    def test_no_function_or_trigger_reads_a_table(self):
        """One would read the live rows from inside, where nothing is laid
        over them. A new one has to be dealt with in planning.looking."""
        with connection.cursor() as cur:
            cur.execute("SELECT proname, prosrc FROM pg_proc WHERE probin IS NULL "
                        "AND pronamespace = current_schema()::regnamespace")
            found = [name for name, body in cur.fetchall()
                     if re.search(r"\b(from|join|table)\b", body, re.I)]
            cur.execute("SELECT tgname FROM pg_trigger WHERE NOT tgisinternal")
            self.assertEqual((found, cur.fetchall()), ([], []))

    def test_every_view_is_laid_over_too(self):
        self.office()
        self.review()
        with connection.cursor() as cur:
            cur.execute("SELECT relname FROM pg_class WHERE relkind IN ('v', 'm') "
                        "AND relnamespace = current_schema()::regnamespace")
            views = {r[0] for r in cur.fetchall()}
        with looking(self.set):
            self.assertIn("utr-sw1", self.names("SELECT name FROM api_lifecycle_entry"))
        from .looking import _Overlay

        self.assertLessEqual(views, set(_Overlay(self.set).queries))

    def test_what_a_person_typed_never_reaches_the_statement(self):
        evil = "x'); DROP TABLE api_site; -- \" %s %% {0} \\ $$ 🙂"
        self.patch(f"/api/sites/{self.live.pk}/", {
            "name": evil, "custom_fields": {}, "description": '{"a": [1, "\'"]}'})
        self.post("/api/sites/", {"name": evil + "2", "description": "'; SELECT 1"})
        self.review()
        got = self.look("/api/sites/")["results"]
        self.assertEqual({s["name"] for s in got}, {evil, evil + "2", "New"})
        with looking(self.set), CaptureQueriesContext(connection) as ran:
            list(Site.objects.all())
        self.assertNotIn("DROP", "".join(q["sql"] for q in ran))


class CompareTests(_Look):
    def test_two_sets_on_one_object(self):
        a = Site.objects.create(tenant=self.tenant, name="A")
        b = Site.objects.create(tenant=self.tenant, name="B")
        c = Site.objects.create(tenant=self.tenant, name="C")
        other = self._new_set("Core refresh")
        self.patch(f"/api/sites/{a.pk}/", {"description": "x", "name": "A1"})
        self.patch(f"/api/sites/{b.pk}/", {"description": "x"})
        self.patch(f"/api/sites/{c.pk}/", {"description": "x"})
        self.patch(f"/api/sites/{a.pk}/", {"description": "y"}, cs=other)
        self.delete(f"/api/sites/{b.pk}/", cs=other)
        path = f"/api/change-sets/{self.set.pk}/compare/?with={other.pk}"
        got = self.client.get(path).json()
        self.assertEqual({(o["name"], o["there"], o["clash"],
                           tuple(f["name"] for f in o["fields"])) for o in got["objects"]},
                         {("A1", "update", True, ("description",)), ("B", "delete", True, ())})
        self.assertEqual(self.rows()["others"],
                         [{"id": str(other.pk), "name": "Core refresh", "objects": 2}])
        for bad in ("", "?with=x", f"?with={self.tenant.pk}"):
            r = self.client.get(f"/api/change-sets/{self.set.pk}/compare/{bad}")
            self.assertEqual(r.status_code, 400, bad)
        # Somebody of another site is told of neither.
        self.as_user(self.member("local", ["site", "changeset"], ["view"], sites=[c]))
        r = self.client.get(path)
        if r.status_code == 200:
            self.assertEqual(r.json()["objects"], [])

    def test_a_save_while_only_looking_is_refused(self):
        r = self.client.post("/api/sites/", {"name": "x"}, format="json",
                             HTTP_X_DANBYTE_VIEW=str(self.set.pk))
        self.assertEqual((r.status_code, r.json()["code"]), (409, "looking_only"))
        self.assertFalse(Site.objects.filter(name="x").exists())


class DoneWhenTests(_Look):
    """The four "Done when" points of #582, each by its own words."""

    def branch_office(self):
        """The issue's example: 1 site, 2 racks, 6 switches, 40 cables, 8
        VLANs and 8 prefixes."""
        for n in range(5, 25):
            InterfaceTemplate.objects.create(
                device_type=self.dtype, name=f"Gi1/0/{n}", type="1000base-t")
        site = self.post("/api/sites/", {"name": "Utrecht"})
        racks = [self.post("/api/racks/", {"name": f"R{n}", "site_id": site["id"],
                                           "u_height": 42}) for n in (1, 2)]
        switches = [self.post("/api/devices/", {
            "name": f"utr-sw{n}", "device_type_id": str(self.dtype.pk),
            "role_id": str(self.role.pk), "site_id": site["id"],
            "rack_id": racks[n % 2]["id"], "position": 10 + n, "face": "front"})
            for n in range(6)]
        ports = []
        for s in switches:
            got = self.get(f"/api/devices/{s['id']}/interfaces/")
            ports.append(got if isinstance(got, list) else got["results"])
        for n in range(40):
            one, two = n // 20 * 2, n // 20 * 2 + 1
            self.post("/api/cables/", {
                "a": [{"kind": "interface", "id": ports[one][n % 20]["id"]}],
                "b": [{"kind": "interface", "id": ports[two][n % 20]["id"]}], "type": "cat6"})
        for n in range(8):
            self.post("/api/vlans/", {"vlan_id": 100 + n, "name": f"v{n}", "site_id": site["id"]})
            self.post("/api/prefixes/", {"cidr": f"10.20.{n}.0/24", "site_id": site["id"]})
        return site

    COUNTS = {Site: 1, Rack: 2, Device: 6, Cable: 40, VLAN: 8, Prefix: 8}

    def count(self):
        return {m: m.objects.filter(tenant=self.tenant).count() for m in self.COUNTS}

    def test_new_objects_that_refer_to_each_other_merge_in_one_step(self):
        self.branch_office()
        got = self.review()
        self.assertTrue(got["review"]["ok"], got["review"])
        self.merge(got["review"]["token"])
        self.assertEqual(self.count(), self.COUNTS)

    def test_nothing_in_a_branch_is_visible_live_before_the_merge(self):
        """Also not after somebody looked at it: pages, exports, the API and
        monitoring's inventory."""
        paths = ["/api/sites/", "/api/racks/", "/api/devices/", "/api/cables/", "/api/vlans/",
                 "/api/prefixes/", "/api/search/?q=utr", "/api/topology/", "/api/lifecycle/",
                 "/api/inventory/ansible/", "/api/monitoring/stats/"]

        def exported():
            r = self.client.post("/api/io/device/export/", {"fmt": "csv"}, format="json")
            self.assertEqual(r.status_code, 200)
            return b"".join(r.streaming_content)

        before, files = answers(self.client.get, paths), exported()
        self.assertEqual({status for status, _body in before.values()}, {200})
        self.branch_office()
        self.review()
        self.assertEqual(self.look("/api/cables/")["count"], 40)
        for path in paths[:9]:
            self.look(path)
        self.assertEqual(answers(self.client.get, paths), before)
        self.assertEqual(exported(), files)
        self.assertEqual(set(self.count().values()), {0})

    def test_a_failed_merge_changes_nothing(self):
        self.office()
        token = self.review()["review"]["token"]
        Site.objects.create(tenant=self.tenant, name="Utrecht")
        before = self.count()
        r = self.client.post(f"/api/change-sets/{self.set.pk}/merge/", {"token": token},
                             format="json")
        self.assertGreaterEqual(r.status_code, 400)
        self.assertEqual(self.count(), before)

    def test_the_author_cant_approve_when_a_second_person_is_required(self):
        TenantSettings.objects.update_or_create(
            tenant=self.tenant, defaults={"change_sets_need_approval": True})
        self.office()
        token = self.review()["review"]["token"]
        self.client.post(f"/api/change-sets/{self.set.pk}/submit/")
        r = self.client.post(f"/api/change-sets/{self.set.pk}/approve/", {"token": token},
                             format="json")
        self.assertEqual(r.status_code, 403, r.content)
        r = self.client.post(f"/api/change-sets/{self.set.pk}/merge/", {"token": token},
                             format="json")
        self.assertGreaterEqual(r.status_code, 400)
        self.assertEqual(self.count()[Device], 0)


class StartOfAQueryTests(SimpleTestCase):
    """What stands before the first word of a query."""

    def test_comments_and_brackets_are_skipped(self):
        self.assertEqual(looked._HEAD.match("/* a */ (\n-- b\nSELECT 1")[1], "SELECT")
        self.assertTrue(looked._WITH.match("/* a */ -- b\nWITH RECURSIVE x AS")[1])

    def test_many_comments_do_not_hang(self):
        # Doubles with every comment when the pattern tries each split.
        for pattern in (looked._HEAD, looked._WITH):
            self.assertIsNone(pattern.match("/**/" * 5000 + "1"))
