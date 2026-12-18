"""Browsing and installing from the public device library
(api.model_pack_library, docs/dcim/model-packs.md#browse-the-library)."""
from __future__ import annotations

import hashlib
import json
import os
from unittest import mock

from django.conf import settings
from django.core.cache import cache
from django.test import override_settings

from core.models import DeploymentSettings

from . import model_pack_install as mpi
from . import model_pack_library as lib
from .models import ModelPack
from .tests_model_pack_install import _AppBase, _inline, _Resp

CATALOG = "https://lib.example.com/device-library/packs.json"
INDEX = "https://lib.example.com/device-library/catalog.json"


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
        self.addCleanup(cache.delete, lib._cache_key(CATALOG))
        cache.delete(lib._cache_key(CATALOG))

    def served(self, packs=None, index=None):
        packs = packs if packs is not None else [_row("acme-test"), _row("other-pack")]
        index = index if index is not None else [_entry("X1", "acme-test"),
                                                 _entry("Y1", "other-pack")]
        return [_Resp(200, _packs(*packs)), _Resp(200, _index(*index))]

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
        self.assertEqual([c.args[0] for c in g.call_args_list], [CATALOG, INDEX])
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
        self.assertEqual(g.call_count, 2)
        r, g = self.get()
        g.assert_not_called()
        self.assertEqual(len(r.json()["packs"]), 2)
        r, g = self.get(self.served([_row("acme-test")]), "?refresh=1")
        self.assertEqual(g.call_count, 2)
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
        self.assertEqual((r.status_code, g.call_count), (200, 2))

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
        r, g = self.post({"id": "acme-test"}, [*self.served(), _Resp(200, body)])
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
        url = "https://danbyte-net.github.io/device-library/packs.json"
        with override_settings(MODEL_PACK_CATALOG_URL=url):
            self.assertIsNone(mpi.url_refusal(url))
            self.assertIsNone(mpi.url_refusal(
                "https://danbyte-net.github.io/device-library/packs/a-1.0.0.zip"))
            self.assertIsNotNone(mpi.url_refusal("https://evil.example.com/a.zip"))
        self.assertEqual(settings.MODEL_PACK_ALLOWED_HOSTS, ["danbyte-net.github.io"])
