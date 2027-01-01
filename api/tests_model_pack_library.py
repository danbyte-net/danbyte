"""Browsing and installing from the public device library
(api.model_pack_library, docs/dcim/model-packs.md#browse-the-library)."""
from __future__ import annotations

import hashlib
import json
import os
from unittest import mock

import requests
from django.conf import settings
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from core.models import DeploymentSettings

from . import model_pack_install as mpi
from . import model_pack_library as lib
from .models import DeviceType, ModelPack
from .tests_model_pack_install import FACE, _AppBase, _inline, _Resp, img

CATALOG = "https://lib.example.com/device-library/packs.json"
INDEX = "https://lib.example.com/device-library/catalog.json"
COMMUNITY = "https://lib.example.com/device-library/community.json"


def _packs(*rows) -> bytes:
    return json.dumps({"format": "danbyte-library/catalog/v1", "generated": "2026-12-17",
                       "packs": list(rows)}).encode()


def _row(pid, version="1.1.0", *, kind="pack", file=None, sha="", includes=()):
    return {"kind": kind, "id": pid, "name": pid.title(), "description": f"About {pid}",
            "version": version, "license": "CC-BY-4.0", "author": "Tester",
            "requires": [], "counts": {"device": 2, "module": 1}, "size": 1234,
            "sha256": sha, "includes": list(includes),
            "file": file or f"packs/{pid}-{version}.zip"}


def _index(*entries) -> bytes:
    return json.dumps({"format": "danbyte-library/catalog/v1", "generated": "2026-12-17",
                       "count": len(entries), "entries": list(entries)}).encode()


def _entry(model, pack, **extra):
    return {"id": f"device/Acme/{model}", "kind": "device", "vendor": "Acme",
            "model": model, "part_number": f"P-{model}", "family": "F1",
            "category": "switch", "summary": "x" * 500, "ports": {"summary": ["8 x 1G"]},
            "packs": [{"id": pack, "name": pack, "version": "1.1.0"}], **extra}


@override_settings(MODEL_PACK_SOURCE_URL="", MODEL_PACK_ALLOWED_HOSTS=["lib.example.com"],
                   MODEL_PACK_REDIRECT_HOSTS=[])
class LibraryTests(_AppBase):
    def setUp(self):
        super().setUp()
        # _AppBase blanks the catalog; these tests name one.
        self._cat = override_settings(MODEL_PACK_CATALOG_URL=CATALOG)
        self._cat.enable()
        self.addCleanup(self._cat.disable)
        keys = [lib._cache_key(CATALOG), lib._cache_key(CATALOG) + ":community"]
        self.addCleanup(cache.delete_many, keys)
        cache.delete_many(keys)

    def served(self, packs=None, index=None):
        packs = packs if packs is not None else [_row("acme-test"), _row("other-pack")]
        index = index if index is not None else [_entry("X1", "acme-test"),
                                                 _entry("Y1", "other-pack")]
        # This library is one from before community.json (api.community_library).
        return [_Resp(200, _packs(*packs)), _Resp(200, _index(*index)), _Resp(404)]

    def get(self, responses=(), query=""):
        with mock.patch("core.ssrf.safe_get", side_effect=list(responses)) as g:
            r = self.client.get(f"/api/model-packs/library/{query}")
        return r, g

    def post(self, body, responses=()):
        with _inline(), mock.patch("core.ssrf.safe_get", side_effect=list(responses)) as g:
            r = self.client.post("/api/model-packs/library/install/", body, format="json")
        return r, g

    # ── offline ──

    def test_airgapped_makes_no_network_call(self):
        ds = DeploymentSettings.load()
        ds.disable_update_check = True
        ds.save()
        r, g = self.get()
        g.assert_not_called()
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["offline"])
        self.assertIn("internet", r.json()["detail"])
        self.assertTrue(r.json()["can_install"])
        r, g = self.post({"id": "acme-test"})
        g.assert_not_called()
        self.assertEqual(r.status_code, 400)
        self.assertFalse(ModelPack.objects.exists())

    def test_a_blank_catalog_url_is_no_library(self):
        with override_settings(MODEL_PACK_CATALOG_URL=""):
            r, g = self.get()
        g.assert_not_called()
        self.assertEqual(r.json(), {"offline": True, "detail": lib.NO_LIBRARY,
                                    "can_install": True})

    # ── reading ──

    def test_lists_packs_and_slim_devices(self):
        r, g = self.get(self.served())
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual([c.args[0] for c in g.call_args_list], [CATALOG, INDEX, COMMUNITY])
        body = r.json()
        self.assertFalse(body["offline"])
        self.assertEqual(body["generated"], "2026-12-17")
        p = body["packs"][0]
        self.assertEqual((p["id"], p["kind"], p["version"], p["types"], p["size"]),
                         ("acme-test", "pack", "1.1.0", 3, 1234))
        self.assertEqual((p["status"], p["installed_version"]), ("not_installed", None))
        self.assertNotIn("url", p)
        self.assertNotIn("file", p)
        self.assertNotIn("sha256", p)
        self.assertEqual(body["devices"][0], {
            "id": "device/Acme/X1", "kind": "device", "vendor": "Acme", "model": "X1",
            "part_number": "P-X1", "family": "F1", "category": "switch",
            "packs": ["acme-test"]})

    def test_installed_and_update_available(self):
        self.install(self.checked().pk)  # acme-test 1.1.0 by upload
        r, _ = self.get(self.served([_row("acme-test", "1.1.0"), _row("other-pack")]))
        status = {p["id"]: (p["status"], p["installed_version"]) for p in r.json()["packs"]}
        self.assertEqual(status, {"acme-test": ("installed", "1.1.0"),
                                  "other-pack": ("not_installed", None)})
        r, _ = self.get(self.served([_row("acme-test", "1.10.0")]), "?refresh=1")
        self.assertEqual(r.json()["packs"][0]["status"], "update_available")
        # An installed copy newer than the library's is not an update.
        r, _ = self.get(self.served([_row("acme-test", "1.0.9")]), "?refresh=1")
        self.assertEqual(r.json()["packs"][0]["status"], "installed")

    def test_cached_until_refreshed(self):
        r, g = self.get(self.served())
        self.assertEqual(g.call_count, 3)
        r, g = self.get()
        g.assert_not_called()
        self.assertEqual(len(r.json()["packs"]), 2)
        r, g = self.get(self.served([_row("acme-test")]), "?refresh=1")
        self.assertEqual(g.call_count, 3)
        self.assertEqual(len(r.json()["packs"]), 1)

    def test_refresh_takes_install_rights(self):
        self.get(self.served())
        self.login(self.user("viewer", ["devicetype"], ["view"]))
        r, g = self.get(self.served(), "?refresh=1")
        self.assertEqual(r.status_code, 403)
        g.assert_not_called()
        r, _ = self.get()
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.json()["can_install"])

    def test_without_view_rights(self):
        self.login(self.user("nobody", ["site"], ["view"]))
        r, g = self.get(self.served())
        self.assertEqual(r.status_code, 403)
        g.assert_not_called()

    def test_a_failed_fetch_is_a_clear_error_and_not_cached(self):
        r, _ = self.get([_Resp(500)])
        self.assertEqual(r.status_code, 502)
        self.assertIn("answered 500", r.json()["detail"])
        r, _ = self.get([_Resp(200, b"not json")])
        self.assertEqual(r.status_code, 502)
        self.assertIn("isn't readable", r.json()["detail"])
        r, g = self.get(self.served())
        self.assertEqual((r.status_code, g.call_count), (200, 3))

    def test_tenants_see_their_own_installs(self):
        self.install(self.checked().pk)
        self.get(self.served())
        self.login(self.root, self.other)
        r, g = self.get()
        g.assert_not_called()
        self.assertEqual(r.json()["packs"][0]["status"], "not_installed")

    # ── the URL guard ──

    def test_a_zip_on_another_host_is_not_listed(self):
        r, _ = self.get(self.served([_row("acme-test"),
                                     _row("evil", file="https://evil.example.com/e.zip"),
                                     _row("plain", file="http://lib.example.com/p.zip")]))
        self.assertEqual([p["id"] for p in r.json()["packs"]], ["acme-test"])
        r, g = self.post({"id": "evil"})
        g.assert_not_called()
        self.assertEqual(r.status_code, 400)
        self.assertIn("id", r.json())

    # ── packs for a newer Danbyte ──

    def test_packs_for_a_newer_danbyte_are_listed_and_refused(self):
        packs = json.dumps({
            "format": "danbyte-library/catalog/v1", "generated": "2026-12-17",
            "packs": [_row("acme-test")],
            "newer_packs": [{**_row("now"), "min_danbyte": "0.24.0"},
                            {**_row("later"), "min_danbyte": "0.25.0"},
                            {**_row("odd"), "min_danbyte": "soon"}]}).encode()
        served = [_Resp(200, packs), _Resp(200, _index(_entry("X1", "later"))), _Resp(404)]
        with mock.patch("core.version.running_release", return_value="0.24.1"):
            r, _ = self.get(served)
            got = {p["id"]: (p["min_danbyte"], p["refused"]) for p in r.json()["packs"]}
            self.assertEqual(got, {
                "acme-test": ("", ""), "now": ("0.24.0", ""),
                "later": ("0.25.0", "Needs Danbyte 0.25.0 or newer."),
                "odd": ("", "min_danbyte: soon is not a version like 0.24.0.")})
            self.assertEqual([d["model"] for d in r.json()["devices"]], ["X1"])
            r, g = self.post({"id": "later"})
            g.assert_not_called()
            self.assertEqual((r.status_code, r.json()["id"]),
                             (400, "Needs Danbyte 0.25.0 or newer."))
        # Upgraded since: the kept list answers for the Danbyte that runs now.
        with mock.patch("core.version.running_release", return_value="0.25.0"):
            r, _ = self.get()
            self.assertEqual({p["id"]: p["refused"] for p in r.json()["packs"]}["later"], "")

    def test_a_catalog_on_another_host_is_not_read(self):
        with override_settings(MODEL_PACK_CATALOG_URL="https://evil.example.com/packs.json"):
            r, g = self.get()
        g.assert_not_called()
        self.assertEqual(r.status_code, 502)
        self.assertIn("Packs download only from", r.json()["detail"])

    def test_a_redirect_elsewhere_is_refused(self):
        r, g = self.get([_Resp(302, headers={"Location": "https://169.254.169.254/"})])
        self.assertEqual((r.status_code, g.call_count), (502, 1))

    # ── installing ──

    def test_install_resolves_the_zip_on_the_server(self):
        body = self.p.zip_bytes()
        sha = hashlib.sha256(body).hexdigest()
        self.get(self.served([_row("acme-test", sha=sha)]))
        r, g = self.post({"id": "acme-test", "url": "https://evil.example.com/x.zip"},
                         [_Resp(200, body)])
        self.assertEqual(r.status_code, 202, r.content)
        url = "https://lib.example.com/device-library/packs/acme-test-1.1.0.zip"
        self.assertEqual(g.call_args_list[0].args[0], url)
        pack = ModelPack.objects.get(pk=r.json()["id"])
        self.assertEqual((pack.source, pack.source_url, pack.status, pack.sha256),
                         ("url", url, "checked", sha))
        self.assertEqual(self.install(pack.pk).status_code, 202)
        r, _ = self.get()
        self.assertEqual(r.json()["packs"][0]["status"], "installed")

    def test_a_checksum_mismatch_is_refused(self):
        self.get(self.served([_row("acme-test", sha="0" * 64)]))
        r, _ = self.post({"id": "acme-test"}, [_Resp(200, self.p.zip_bytes())])
        pack = ModelPack.objects.get(pk=r.json()["id"])
        self.assertEqual(pack.status, "refused")
        self.assertIn("SHA-256", pack.error)
        self.assertFalse(mpi.archive_path(pack).exists())

    def test_an_unknown_id_is_refused(self):
        self.get(self.served())
        for body in ({"id": "nope"}, {"id": ""}, {}, {"id": ["acme-test"]}):
            r, g = self.post(body)
            self.assertEqual(r.status_code, 400, body)
            g.assert_not_called()
        self.assertFalse(ModelPack.objects.exists())

    def test_a_bundle_installs_the_same_way(self):
        self.get(self.served([_row("acme-all", kind="bundle", includes=["acme-test"])]))
        r, g = self.post({"id": "acme-all"}, [_Resp(200, self.p.zip_bytes())])
        self.assertEqual(r.status_code, 202, r.content)
        self.assertEqual(g.call_args_list[0].args[0],
                         "https://lib.example.com/device-library/packs/acme-all-1.1.0.zip")

    def test_install_reads_the_library_when_not_cached(self):
        body = self.p.zip_bytes()
        r, g = self.post({"id": "acme-test"}, [*self.served()[:2], _Resp(200, body)])
        self.assertEqual(r.status_code, 202, r.content)
        self.assertEqual(g.call_count, 3)

    def test_install_takes_install_rights(self):
        self.get(self.served())
        self.login(self.user("viewer", ["devicetype"], ["view"]))
        r, g = self.post({"id": "acme-test"})
        self.assertEqual(r.status_code, 403)
        g.assert_not_called()
        self.login(self.admin_user("siteadmin", sites=[self.site]))
        self.assertEqual(self.post({"id": "acme-test"})[0].status_code, 403)
        self.assertFalse(ModelPack.objects.exists())

    def test_the_install_lands_in_the_active_tenant(self):
        body = self.p.zip_bytes()
        self.get(self.served())
        self.login(self.root, self.other)
        r, _ = self.post({"id": "acme-test"}, [_Resp(200, body)])
        self.assertEqual(ModelPack.objects.get(pk=r.json()["id"]).tenant, self.other)
        self.login(self.root, self.tenant)
        self.assertEqual(self.client.get(f"/api/model-packs/{r.json()['id']}/").status_code,
                         404)


class DefaultsTests(_AppBase):
    def test_the_public_library_is_the_default(self):
        if os.getenv("MODEL_PACK_CATALOG_URL") is not None or os.getenv(
                "MODEL_PACK_ALLOWED_HOSTS") is not None:
            self.skipTest("set in the environment")
        with override_settings(MODEL_PACK_CATALOG_URL=PUBLIC):
            for url in (PUBLIC, BACKUP):
                self.assertIsNone(mpi.url_refusal(url))
                self.assertIsNone(mpi.url_refusal(url.replace("packs.json", "packs/a.zip")))
            self.assertIsNotNone(mpi.url_refusal("https://evil.example.com/a.zip"))
        self.assertEqual(settings.MODEL_PACK_ALLOWED_HOSTS,
                         ["library.danbyte.net", "danbyte-net.github.io"])
        if os.getenv("MODEL_PACK_BACKUP_URL") is None:
            self.assertEqual(settings.MODEL_PACK_BACKUP_URL, BACKUP)


PUBLIC = "https://library.danbyte.net/packs.json"
BACKUP = "https://danbyte-net.github.io/device-library/packs.json"


@override_settings(MODEL_PACK_SOURCE_URL="", MODEL_PACK_REDIRECT_HOSTS=[],
                   MODEL_PACK_ALLOWED_HOSTS=["library.danbyte.net", "danbyte-net.github.io"],
                   MODEL_PACK_CATALOG_URL=PUBLIC, MODEL_PACK_BACKUP_URL=BACKUP)
class SecondAddressTests(SimpleTestCase):
    """The library's second address stands in when the first doesn't answer."""

    zip = "https://library.danbyte.net/packs/a%20b-1.0.0.zip"
    other = "https://danbyte-net.github.io/device-library/packs/a%20b-1.0.0.zip"

    def setUp(self):
        cache.delete(mpi._FIRST_DOWN)
        self.addCleanup(cache.delete, mpi._FIRST_DOWN)
        off = mock.patch("api.devicetype_import.airgap_refusal", return_value=None)
        off.start()
        self.addCleanup(off.stop)

    def get(self, url, *answers):
        with mock.patch("core.ssrf.safe_get", side_effect=list(answers)) as g:
            try:
                got = mpi._get(url, "*/*")
            except Exception as exc:  # noqa: BLE001 - the test looks at it
                got = exc
        return got, [c.args[0] for c in g.call_args_list]

    def test_the_first_answers(self):
        got, asked = self.get(self.zip, _Resp(200, b"x"))
        self.assertEqual((got.status_code, asked), (200, [self.zip]))

    def test_the_second_answers_and_is_asked_first_for_a_while(self):
        got, asked = self.get(self.zip, requests.ConnectionError("down"), _Resp(200, b"x"))
        self.assertEqual((got.status_code, asked), (200, [self.zip, self.other]))
        got, asked = self.get(self.zip, _Resp(200, b"x"))
        self.assertEqual((got.status_code, asked), (200, [self.other]))
        got, asked = self.get(self.zip, _Resp(503), _Resp(200, b"x"))
        self.assertEqual((got.status_code, asked), (200, [self.other, self.zip]))

    def test_an_error_page_is_no_answer(self):
        got, asked = self.get(self.zip, _Resp(503), _Resp(200, b"x"))
        self.assertEqual((got.status_code, asked), (200, [self.zip, self.other]))
        self.assertIsNone(cache.get(mpi._FIRST_DOWN))

    def test_the_first_error_is_the_one_told(self):
        got, asked = self.get(self.zip, _Resp(503), _Resp(404))
        self.assertIn("503", str(got))
        self.assertEqual(len(asked), 2)

    def test_only_files_of_the_library_have_one(self):
        self.assertEqual(mpi.backup_of(self.zip), self.other)
        self.assertIsNone(mpi.backup_of(self.other))
        self.assertIsNone(mpi.backup_of("https://library.danbyte.net.example.com/packs/a.zip"))
        got, asked = self.get(self.other, _Resp(404))
        self.assertEqual(len(asked), 1)

    def test_a_library_of_your_own_has_none(self):
        with override_settings(MODEL_PACK_CATALOG_URL="https://lib.example.com/packs.json",
                               MODEL_PACK_ALLOWED_HOSTS=["lib.example.com"],
                               MODEL_PACK_BACKUP_URL=""):
            got, asked = self.get("https://lib.example.com/packs/a.zip", _Resp(503))
        self.assertIn("503", str(got))
        self.assertEqual(len(asked), 1)

    def test_a_second_address_must_be_allowed(self):
        with override_settings(MODEL_PACK_ALLOWED_HOSTS=["library.danbyte.net"]):
            self.assertEqual(mpi.backup_url(), "")
            self.assertIsNone(mpi.backup_of(self.zip))

    def test_an_installation_that_only_allows_the_second(self):
        # Its MODEL_PACK_ALLOWED_HOSTS is from before the first existed.
        with override_settings(MODEL_PACK_ALLOWED_HOSTS=["danbyte-net.github.io"]):
            self.assertEqual(mpi.catalog_url(), BACKUP)
            got, asked = self.get(mpi.catalog_url(), _Resp(200, b"x"))
        self.assertEqual(asked, [BACKUP])


@override_settings(MODEL_PACK_SOURCE_URL="", MODEL_PACK_ALLOWED_HOSTS=["lib.example.com"],
                   MODEL_PACK_REDIRECT_HOSTS=[])
class AutoInstallTests(_AppBase):
    """``auto`` (the setup wizard's packs): a pack with nothing to review
    installs by itself after its check; anything else waits for a person."""

    def setUp(self):
        super().setUp()
        self._cat = override_settings(MODEL_PACK_CATALOG_URL=CATALOG)
        self._cat.enable()
        self.addCleanup(self._cat.disable)
        keys = [lib._cache_key(CATALOG), lib._cache_key(CATALOG) + ":community"]
        self.addCleanup(cache.delete_many, keys)
        cache.delete_many(keys)

    served = LibraryTests.served
    get = LibraryTests.get
    post = LibraryTests.post

    def auto(self, body=None, *, pid="acme-test", **kw):
        data = self.p.zip_bytes() if body is None else body
        sha = hashlib.sha256(data).hexdigest()
        self.get(self.served([_row(pid, sha=sha)]))
        r, g = self.post({"id": pid, "auto": True, **kw}, [_Resp(200, data)])
        return r, g

    def test_a_clean_pack_installs_by_itself(self):
        r, _ = self.auto()
        self.assertEqual(r.status_code, 202, r.content)
        pack = ModelPack.objects.get(pk=r.json()["id"])
        self.assertTrue(pack.auto_install)
        self.assertEqual(mpi.auto_review(pack) if pack.status == "checked" else [], [])
        self.assertEqual(pack.status, "installed", (pack.error, pack.report.get("auto")))
        self.assertEqual(pack.report["auto"], {"state": "installed"})
        self.assertEqual(pack.installed_by, self.root)

    def test_without_auto_it_waits_as_before(self):
        body = self.p.zip_bytes()
        self.get(self.served([_row("acme-test", sha=hashlib.sha256(body).hexdigest())]))
        r, _ = self.post({"id": "acme-test"}, [_Resp(200, body)])
        pack = ModelPack.objects.get(pk=r.json()["id"])
        self.assertEqual(pack.status, "checked")
        self.assertFalse(pack.auto_install)
        self.assertNotIn("auto", pack.report)

    def test_auto_must_be_a_boolean(self):
        self.get(self.served())
        r, g = self.post({"id": "acme-test", "auto": "yes"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("auto", r.json())
        g.assert_not_called()

    def test_a_pack_with_only_warnings_installs_by_itself(self):
        self.p.write("models/Acme/stray.webp", img(FACE))
        r, _ = self.auto()
        pack = ModelPack.objects.get(pk=r.json()["id"])
        self.assertGreater(pack.report["check"]["warnings"], 0)
        self.assertEqual(pack.status, "installed", (pack.error, pack.report.get("auto")))
        self.assertEqual(pack.report["auto"], {"state": "installed"})

    def test_a_pack_that_changes_existing_types_waits(self):
        first, _ = self.auto()
        self.assertEqual(ModelPack.objects.get(pk=first.json()["id"]).status, "installed")
        cache.delete(lib._cache_key(CATALOG))
        r, _ = self.auto()
        pack = ModelPack.objects.get(pk=r.json()["id"])
        self.assertEqual(pack.status, "checked")
        reasons = pack.report["auto"]["reasons"]
        self.assertTrue(any("existing type" in x for x in reasons), reasons)
        self.assertTrue(any("replaces installed" in x for x in reasons), reasons)

    def test_airgapped_refuses_without_a_network_call(self):
        ds = DeploymentSettings.load()
        ds.disable_update_check = True
        ds.save()
        r, g = self.post({"id": "acme-test", "auto": True})
        self.assertEqual(r.status_code, 400)
        g.assert_not_called()
        self.assertFalse(ModelPack.objects.exists())

    def test_airgapped_after_the_request_refuses_the_download(self):
        # The switch flipped between the request and the job: the job's own
        # URL guard refuses, and nothing installs.
        body = self.p.zip_bytes()
        self.get(self.served([_row("acme-test", sha=hashlib.sha256(body).hexdigest())]))
        with mock.patch("api.model_pack_install._enqueue"):
            r, _ = self.post({"id": "acme-test", "auto": True})
        ds = DeploymentSettings.load()
        ds.disable_update_check = True
        ds.save()
        with mock.patch("core.ssrf.safe_get") as g:
            mpi.run_check(r.json()["id"])
        g.assert_not_called()
        pack = ModelPack.objects.get(pk=r.json()["id"])
        self.assertEqual(pack.status, "refused")
        self.assertNotIn("auto", pack.report)

    def test_waits_for_another_install_then_starts(self):
        body = self.p.zip_bytes()
        sha = hashlib.sha256(body).hexdigest()
        self.get(self.served([_row("acme-test", sha=sha)]))
        # Another pack is installing (its job not run yet).
        busy = ModelPack.objects.create(tenant=self.tenant, status="installing",
                                        created_by=self.root, installed_by=self.root)
        r, _ = self.post({"id": "acme-test", "auto": True}, [_Resp(200, body)])
        pack = ModelPack.objects.get(pk=r.json()["id"])
        self.assertEqual(pack.status, "checked")
        self.assertEqual(pack.report["auto"], {"state": "waiting"})
        # When that install ends, the waiting pack goes next.
        ModelPack.objects.filter(pk=busy.pk).update(status="failed")
        with _inline():
            mpi.auto_next(self.tenant)
        pack.refresh_from_db()
        self.assertEqual(pack.status, "installed", pack.error)

    def test_a_user_who_lost_install_rights_gets_nothing(self):
        body = self.p.zip_bytes()
        self.get(self.served([_row("acme-test", sha=hashlib.sha256(body).hexdigest())]))
        with mock.patch("api.model_pack_install._enqueue"):
            r, _ = self.post({"id": "acme-test", "auto": True})
        with mock.patch.object(mpi, "may_install", return_value=False), \
                mock.patch("core.ssrf.safe_get", return_value=_Resp(200, body)):
            mpi.run_check(r.json()["id"])
        pack = ModelPack.objects.get(pk=r.json()["id"])
        self.assertEqual(pack.status, "failed")
        self.assertFalse(DeviceType.objects.filter(tenant=self.tenant).exists())


class AutoReviewTests(SimpleTestCase):
    """What counts as nothing to review, on stored check reports."""

    def sec(self, pid, **kw):
        row = {"id": pid, "installable": True, "installed": None, "needs": [],
               "check": {"ok": True, "errors": 0, "warnings": 0},
               "import": {"created": 2, "matched": 0, "errors": 0}}
        row.update(kw)
        return row

    def bundle(self, *secs, **report):
        return ModelPack(kind="bundle", status="checked",
                         report={"packs": list(secs), "problems": [], **report})

    def test_a_clean_bundle(self):
        self.assertEqual(mpi.auto_review(self.bundle(self.sec("a"), self.sec("b"))), [])

    def test_warnings_hold_nothing_but_any_pack_can_hold_the_bundle(self):
        reasons = mpi.auto_review(self.bundle(
            self.sec("a"), self.sec("b", check={"ok": True, "errors": 0, "warnings": 2})))
        self.assertEqual(reasons, [])
        reasons = mpi.auto_review(self.bundle(self.sec("a", installable=False,
                                                        check={"ok": False, "errors": 1})))
        self.assertIn("a: check errors", reasons)
        self.assertIn("a: can't be installed", reasons)
        reasons = mpi.auto_review(self.bundle(self.sec("a", needs=[
            {"id": "x", "state": "missing"}])))
        self.assertEqual(reasons, ["a: needs x"])

    def test_bundle_problems_and_catalog_errors_hold_it(self):
        b = self.bundle(self.sec("a"), problems=[{"level": "warning", "message": "m"}],
                        catalog_error="down")
        self.assertEqual(set(mpi.auto_review(b)),
                         {"1 bundle problem", "the pack catalog couldn't be read"})
        self.assertEqual(mpi.auto_review(self.bundle()), ["no packs"])

    def test_only_a_checked_pack(self):
        self.assertEqual(mpi.auto_review(ModelPack(status="checking")), ["not checked"])
