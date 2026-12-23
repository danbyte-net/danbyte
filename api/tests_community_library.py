"""Community device types in Browse library (api.community_library,
docs/dcim/model-packs.md#community-types): the index, the one list, adding a
type from the server's, a browser's or a file's copy, and what a 3D pack does
to a type added this way."""
from __future__ import annotations

import hashlib
import io
import json
import os
import zipfile
from unittest import mock

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings

from audit.models import ChangeLogEntry
from core.models import DeploymentSettings
from integrations.servicenow_fields import TypeIndex

from . import community_library as cl
from . import model_pack_library as lib
from .model_pack import PackFiles, _match, import_pack
from .models import (
    Device,
    DeviceType,
    Manufacturer,
    ModuleType,
    Site,
    materialize_device_components,
)
from .tests_model_pack_install import _AppBase, _Resp
from .tests_model_pack_library import CATALOG, _entry, _index, _packs, _row

BASE = "https://lib.example.com/device-library/"
CHASSIS = """\
manufacturer: Cisco
model: Catalyst 9606R
slug: cisco-c9606r
part_number: C9606R
u_height: 8
front_image: true
comments: '[Data Sheet](https://www.cisco.com/ds.html)'
module-bays:
  - name: Slot 1
    position: '1'
  - name: PS 1
    position: '1'
"""
SWITCH = """\
manufacturer: Acme
model: Acme X1
slug: acme-x1
part_number: X1
u_height: 1
interfaces:
  - {name: Te1/0/1, type: 1000base-t}
  - {name: Te1/0/2, type: 10gbase-x-sfpp}
  - {name: Old1/0/1, type: 1000base-t}
module-bays:
  - {name: Old slot, position: '0'}
"""
CARD = "manufacturer: Cisco\nmodel: C9600-LC-48YL\npart_number: C9600-LC-48YL\n"
FILES = {
    "device-types/Cisco/C9606R.yaml": CHASSIS,
    "device-types/Acme/X1 & co.yaml": SWITCH,
    "module-types/Cisco/C9600-LC-48YL.yaml": CARD,
}
ROW = {
    "device-types/Cisco/C9606R.yaml": ["Catalyst 9606R", "C9606R", "cisco-c9606r", 8, 0, 2],
    "device-types/Acme/X1 & co.yaml": ["Acme X1", "X1", "acme-x1", 1, 3, 1],
    "module-types/Cisco/C9600-LC-48YL.yaml": ["C9600-LC-48YL", "C9600-LC-48YL", "", None, 0, 0],
}


def community(files=None, **patch) -> dict:
    files = FILES if files is None else files
    makers: dict = {}
    for path, text in files.items():
        kind, maker = path.split("-", 1)[0], path.split("/")[1]
        makers.setdefault(maker, []).append(
            [kind, path, *ROW[path], hashlib.sha256(text.encode()).hexdigest()[:8]])
    return {"format": "danbyte-library/catalog/v1", "generated": "2026-12-22",
            "count": len(files), "root": "community/", "fields": list(cl.FIELDS),
            "makers": makers, **patch}


def cid(path):
    return "community/" + path


def zipped(files: dict[str, bytes | str], index: dict | None = None, top="") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        if index is not None:
            z.writestr(top + "community.json", json.dumps(index))
        for name, data in files.items():
            z.writestr(top + name, data)
    return buf.getvalue()


class IndexTests(SimpleTestCase):
    def test_only_well_formed_rows_are_read(self):
        good = ["device", "device-types/A/x.yaml", "X", "P", "s", 1, 2, 3, "0a1b2c3d"]
        bad = [
            ["device", "device-types/A/../x.yaml", "X"], ["device", "/etc/passwd", "X"],
            ["device", "device-types/../x.yaml", "X"], ["module", "device-types/A/y.yaml", "X"],
            ["device", "device-types/A\\b/y.yaml", "X"], ["device", "device-types/A/y.yaml", ""],
            ["device", "https://evil.example.com/y.yaml", "X"], "nope", [], [None] * 9, good,
        ]
        rows = cl.parse_index(community(makers={"A": [good, *bad], "": [good], "B": "x"}))
        self.assertEqual(rows, [["A", *good]])

    def test_columns_are_read_by_name(self):
        doc = community(fields=["new", "file", "kind", "model"],
                        makers={"A": [[1, "device-types/A/x.yaml", "device", "X"]]})
        self.assertEqual(cl.parse_index(doc),
                         [["A", "device", "device-types/A/x.yaml", "X", "", "", None, 0, 0, ""]])

    def test_odd_values_are_dropped(self):
        doc = community(makers={"A": [["device", "device-types/A/x.yaml", "  X \n y ", 7, {}, True,
                                       -1, "9", "<script>"]]})
        self.assertEqual(cl.parse_index(doc),
                         [["A", "device", "device-types/A/x.yaml", "X y", "7", "", None, 0, 0, ""]])

    def test_something_else_is_no_index(self):
        for doc in ([], {}, community(format="other"), community(makers=[]),
                    community(fields=["kind"])):
            with self.assertRaises(ValueError):
                cl.parse_index(doc)


class SearchTests(SimpleTestCase):
    def setUp(self):
        def d(model, part, vendor="Cisco"):
            return {"id": f"device/{part}", "kind": "device", "vendor": vendor, "model": model,
                    "part_number": part, "family": "F", "category": "switch", "packs": ["p"],
                    "has_3d": True, "u_height": 1, "ports": 48, "bays": 3}

        def c(model, part, vendor="Cisco", kind="device"):
            return [vendor, kind, f"{kind}-types/{vendor}/{part or model}.yaml", model, part, "",
                    1, 0, 0, ""]

        self.lib = cl.Library(
            [d("Catalyst 9300-48P", "C9300-48P"), d("Catalyst 3650-24PS", "WS-C3650-24PS")],
            [c("Catalyst 9606R", "C9606R"), c("C9606-FAN", "C9606-FAN", kind="module"),
             c("Catalyst 9300-48P-E", "C9300-48P-E"), c("Catalyst 3650-48PS-L", "WS-C3650-48PS-L"),
             c("PowerEdge R640", "", "Dell"), c("X9", "x9", "acme"),
             c("Dup", "c9300-48p", "CISCO")])

    def parts(self, text):
        rows, _ = self.lib.search(text)
        return [t.part_number or t.model for t in rows]

    def test_as_people_type_them(self):
        self.assertEqual(self.parts("C9606R"), ["C9606R"])
        self.assertEqual(self.parts("c9300-48p"), ["C9300-48P", "C9300-48P-E"])
        self.assertEqual(self.parts("c930048p"), ["C9300-48P", "C9300-48P-E"])
        self.assertEqual(self.parts("WS-C3650"), ["WS-C3650-24PS", "WS-C3650-48PS-L"])
        self.assertEqual(self.parts("dell r640"), ["PowerEdge R640"])
        self.assertEqual(self.parts("C9606R="), ["C9606R"])
        self.assertEqual(self.parts("nothing"), [])
        self.assertEqual(len(self.parts(" - ")), len(self.lib.rows))

    def test_an_ordering_code_finds_its_hardware_and_says_so(self):
        for text, found in (("C9300-48P-A", "C9300-48P"), ("C9300-48P-10A", "C9300-48P"),
                            ("Cisco C9606R Chassis", "C9606R"),
                            ("WS-C3650-24PS-S", "WS-C3650-24PS")):
            rows, instead = self.lib.search(text)
            self.assertEqual(rows[0].part_number, found, text)
            self.assertEqual(instead, found)
        self.assertEqual(self.lib.search("C9606R")[1], "")
        # Nothing of the hardware left in what would be searched for.
        self.assertEqual(self.lib.search("AB-1-2"), ([], ""))

    def test_a_type_with_a_3d_version_is_not_listed_twice(self):
        self.assertNotIn("Dup", [t.model for t in self.lib.rows])
        self.assertEqual([t.community for t in self.lib.rows[:3]], [False, False, True])

    def test_facets_count_what_the_other_filters_leave(self):
        f = self.lib.facets(self.lib.rows, {"has_3d": {"no"}, "vendor": {"Cisco"}})
        self.assertEqual({o["value"]: o["count"] for o in f["has_3d"]}, {"yes": 2, "no": 4})
        self.assertEqual(f["vendor"][0], {"value": "Cisco", "count": 4, "label": "Cisco"})
        self.assertEqual(f["category"][-1]["label"], "Not given")

    def test_sorting_puts_the_blank_last_both_ways(self):
        for order in ("part_number", "-part_number"):
            self.assertEqual(self.lib.ordered(self.lib.rows, order)[-1].model, "PowerEdge R640")
        self.assertEqual(self.lib.ordered(self.lib.rows, "password"), self.lib.rows)


@override_settings(MODEL_PACK_SOURCE_URL="", MODEL_PACK_ALLOWED_HOSTS=["lib.example.com"],
                   MODEL_PACK_REDIRECT_HOSTS=[])
class _Base(_AppBase):
    def setUp(self):
        super().setUp()
        self._cat = override_settings(MODEL_PACK_CATALOG_URL=CATALOG)
        self._cat.enable()
        self.addCleanup(self._cat.disable)
        self.forget()
        self.addCleanup(self.forget)
        self.site_files = {
            BASE + "packs.json": _packs(_row("acme-test")),
            BASE + "catalog.json": _index(_entry("Z9", "acme-test", has_3d=True, u_height=2,
                                                 ports={"interfaces": 8}, module_bays=[{}])),
            BASE + "community.json": json.dumps(community()).encode(),
        }
        for path, text in FILES.items():
            self.site_files[BASE + "community/" + path.replace(" ", "%20").replace(
                "&", "%26")] = text.encode()
        self.asked = []
        patch = mock.patch("core.ssrf.safe_get", side_effect=self.answer)
        patch.start()
        self.addCleanup(patch.stop)

    def forget(self):
        key = lib._cache_key(CATALOG)
        cache.delete_many([key, key + ":community"])

    def answer(self, url, **kw):
        self.asked.append(url)
        body = self.site_files.get(url)
        if isinstance(body, Exception):
            raise body
        return _Resp(404) if body is None else _Resp(200, body)

    def types(self, query="", status=200):
        r = self.client.get(f"/api/model-packs/library/types/{query}")
        self.assertEqual(r.status_code, status, r.content)
        return r.json()

    def add(self, *paths, status=200, **body):
        r = self.client.post("/api/model-packs/library/add/",
                             {"ids": [cid(p) for p in paths], **body}, format="json")
        self.assertEqual(r.status_code, status, r.content)
        return r.json().get("results", r.json())

    def offer(self, **files):
        return self.client.post("/api/model-packs/library/offer/", {
            k: SimpleUploadedFile(f"{k}.zip" if k == "file" else f"{k}.json", v)
            for k, v in files.items()}, format="multipart")

    def airgap(self):
        ds = DeploymentSettings.load()
        ds.disable_update_check = True
        ds.save()


class ListTests(_Base):
    def test_one_list_3d_first_paged_on_the_server(self):
        body = self.types("?page_size=2")
        self.assertEqual(body["count"], 4)
        self.assertEqual([(r["model"], r["has_3d"], r["community"]) for r in body["results"]],
                         [("Z9", True, False), ("Acme X1", False, True)])
        z9 = body["results"][0]
        self.assertEqual((z9["u_height"], z9["ports"], z9["bays"]), (2, 8, 1))
        asked = len(self.asked)
        body = self.types("?page_size=2&page=2")
        self.assertEqual([r["model"] for r in body["results"]],
                         ["C9600-LC-48YL", "Catalyst 9606R"])
        self.assertEqual(len(self.asked), asked)  # from the cache

    def test_filters_and_search(self):
        self.assertEqual([r["part_number"] for r in self.types("?search=c9606r")["results"]],
                         ["C9606R"])
        self.assertEqual(self.types("?search=C9606R-A")["searched"], "C9606R")
        self.assertEqual(self.types("?f_kind=module")["count"], 1)
        self.assertEqual(self.types("?f_has_3d=yes")["count"], 1)
        self.assertEqual(self.types("?f_vendor=Cisco&f_kind=device")["count"], 1)
        self.assertEqual([r["part_number"] for r in self.types("?ordering=-part_number")
                          ["results"]][:2], ["X1", "P-Z9"])
        r = self.client.get("/api/model-packs/library/types/facets/?f_vendor=Cisco").json()
        self.assertEqual(r["facets"]["kind"], [
            {"value": "device", "count": 1, "label": "Device"},
            {"value": "module", "count": 1, "label": "Module"}])

    def test_a_library_without_the_file_is_the_packs_alone(self):
        del self.site_files[BASE + "community.json"]
        self.assertEqual([r["model"] for r in self.types()["results"]], ["Z9"])
        r = self.client.get("/api/model-packs/library/")
        self.assertEqual((r.status_code, r.json()["types"]), (200, 1))
        self.assertEqual(self.asked.count(BASE + "community.json"), 1)

    def test_a_broken_file_doesnt_take_the_packs_down(self):
        for body in (b"not json", b"{}", ConnectionError("reset")):
            self.forget()
            self.site_files[BASE + "community.json"] = body
            self.assertEqual(self.types()["count"], 1, body)

    def test_airgapped_reads_nothing(self):
        self.airgap()
        self.types(status=502)
        self.assertEqual(self.asked, [])

    def test_rights(self):
        self.login(self.user("nobody", ["site"], ["view"]))
        self.types(status=403)
        self.login(self.user("viewer", ["devicetype"], ["view"]))
        self.assertEqual(self.types()["count"], 4)
        self.add("device-types/Cisco/C9606R.yaml", status=403)
        self.assertEqual(self.offer(file=b"x").status_code, 403)
        self.assertEqual(self.client.get("/api/model-packs/library/offer/").json()["can_add"], [])

    def test_a_row_names_the_type_it_already_is_in_this_tenant_only(self):
        made = self.add("device-types/Cisco/C9606R.yaml")[0]["type"]
        row = self.types("?search=C9606R")["results"][0]
        self.assertEqual(row["added"], {"id": made["id"], "name": "Catalyst 9606R"})
        self.login(self.root, self.other)
        self.assertIsNone(self.types("?search=C9606R")["results"][0]["added"])

    def test_a_type_the_user_may_not_see_is_not_named(self):
        self.add("module-types/Cisco/C9600-LC-48YL.yaml")
        self.login(self.user("viewer", ["devicetype"], ["view"]))
        self.assertIsNone(self.types("?f_kind=module")["results"][0]["added"])


class AddTests(_Base):
    def test_the_chassis_and_its_change_log(self):
        res = self.add("device-types/Cisco/C9606R.yaml")[0]
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["type"]["created"], {"module_bays": 2})
        self.assertEqual(self.asked[-1], BASE + "community/device-types/Cisco/C9606R.yaml")
        dt = DeviceType.objects.get(pk=res["type"]["id"])
        self.assertEqual((dt.tenant, dt.part_number, dt.u_height, dt.manufacturer.name),
                         (self.tenant, "C9606R", 8, "Cisco"))
        self.assertEqual(dt.pack_state["pack"]["id"], cl.PACK_ID)
        # Pictures only when asked for: no note, nothing fetched.
        self.assertFalse(any("picture" in n for n in res["type"]["notes"]))
        causes = set(ChangeLogEntry.objects.filter(object_id=str(dt.pk))
                     .values_list("cause", flat=True))
        self.assertEqual(causes, {"Device library: Cisco Catalyst 9606R"})
        self.assertEqual(TypeIndex(self.tenant).match("Cisco", ["C9606R"]), str(dt.pk))

    def test_several_at_once_and_one_that_fails_stops_none(self):
        del self.site_files[BASE + "community/device-types/Cisco/C9606R.yaml"]
        res = self.add("device-types/Cisco/C9606R.yaml", "device-types/Acme/X1 & co.yaml",
                       "module-types/Cisco/C9600-LC-48YL.yaml", "device-types/No/such.yaml")
        self.assertEqual([r["ok"] for r in res], [False, True, True, False])
        self.assertIn("404", res[0]["error"])
        self.assertTrue(ModuleType.objects.filter(tenant=self.tenant,
                                                  part_number="C9600-LC-48YL").exists())

    def test_a_name_already_taken(self):
        self.add("device-types/Cisco/C9606R.yaml")
        res = self.add("device-types/Cisco/C9606R.yaml")[0]
        self.assertEqual(res["error"], "This tenant already has the device type Catalyst 9606R.")
        mfr = Manufacturer.objects.create(tenant=self.tenant, name="Other", slug="other")
        DeviceType.objects.create(tenant=self.tenant, name="Acme X1", manufacturer=mfr)
        res = self.add("device-types/Acme/X1 & co.yaml")[0]
        self.assertIn("taken by a device type from Other", res["error"])
        self.assertEqual(DeviceType.objects.filter(tenant=self.tenant).count(), 2)

    def test_stacked_port_names(self):
        res = self.add("device-types/Acme/X1 & co.yaml", stack_positions=True)[0]
        dt = DeviceType.objects.get(pk=res["type"]["id"])
        self.assertEqual(set(dt.interface_templates.values_list("name", flat=True)),
                         {"Te{position}/0/1", "Te{position}/0/2", "Old{position}/0/1"})

    def test_pictures_when_asked(self):
        with mock.patch("api.devicetype_import._fetch_elevation_image", return_value=True) as f:
            res = self.add("device-types/Cisco/C9606R.yaml", images=True)[0]
        f.assert_called_once()
        self.assertIn("Front picture added.", res["type"]["notes"])

    def test_untrusted_yaml(self):
        path = "device-types/Cisco/C9606R.yaml"
        url = BASE + "community/" + path
        index = community()
        cases = {
            "changed": (CHASSIS.replace("8", "9"), None),
            "readable": ("a: [", ""), "aliases": ("a: &a [1]\nb: *a\n", ""),
            "another type": (CHASSIS.replace("9606R", "9607R"), ""),
            "isn't a device": ("form_factor: 4-post-cabinet\nmodel: Catalyst 9606R\n", ""),
            "too large": (CHASSIS + "#" * cl.MAX_YAML_BYTES, ""),
            "can't store": (CHASSIS.replace("name: Slot 1", f"name: {'x' * 5000}"), ""),
        }
        for want, (text, digest) in cases.items():
            with self.subTest(want):
                doc = json.loads(json.dumps(index))
                if digest is not None:
                    doc["makers"]["Cisco"][0][-1] = digest
                self.site_files[BASE + "community.json"] = json.dumps(doc).encode()
                self.site_files[url] = text.encode()
                self.forget()
                cl._built.clear()
                res = self.add(path)[0]
                self.assertFalse(res["ok"])
                self.assertIn(want, res["error"])
        self.assertFalse(DeviceType.objects.exists())
        self.assertFalse(Manufacturer.objects.exists())

    def test_add_rights_are_per_kind(self):
        self.login(self.user("dev", ["devicetype", "moduletype"], ["view"]))
        self.add("device-types/Cisco/C9606R.yaml", status=403)
        u = self.user("mods", ["devicetype"], ["view"])
        from auth_api.models import ObjectPermission

        g = ObjectPermission.objects.create(name="m", object_types=["moduletype"],
                                            actions=["view", "add"])
        g.users.add(u)
        g.tenants.add(self.tenant)
        self.login(u)
        res = self.add("device-types/Cisco/C9606R.yaml", "module-types/Cisco/C9600-LC-48YL.yaml")
        self.assertEqual([r["ok"] for r in res], [False, True])
        self.assertEqual(res[0]["error"], "You can't add device types.")

    def test_a_site_limited_users_types_stay_at_their_site(self):
        ds = DeploymentSettings.load()
        ds.enhanced_site_separation = True
        ds.save()
        self.login(self.user("local", ["devicetype", "device"], ["view", "add", "change"],
                             sites=[self.site]))
        res = self.add("device-types/Cisco/C9606R.yaml")[0]
        self.assertTrue(res["ok"], res)
        self.assertEqual(DeviceType.objects.get().owning_site, self.site)
        two = Site.objects.create(tenant=self.tenant, name="B")
        self.login(self.user("both", ["devicetype", "device"], ["view", "add", "change"],
                             sites=[self.site, two]))
        self.add("device-types/Acme/X1 & co.yaml", status=403)

    def test_bad_requests(self):
        for body in ({}, {"ids": []}, {"ids": "x"}, {"ids": [1]}, {"ids": ["a"] * 21},
                     {"ids": ["a"], "source": "ftp"}, {"ids": ["a"], "images": "yes"},
                     {"ids": ["a"], "source": "browser"}):
            r = self.client.post("/api/model-packs/library/add/", body, format="json")
            self.assertEqual(r.status_code, 400, body)


class OfferTests(_Base):
    """A server that can't reach the library: a browser's copy, and a file."""

    def setUp(self):
        super().setUp()
        self.airgap()

    def browser(self):
        return self.offer(**{n: self.site_files[f"{BASE}{n}.json"]
                             for n in ("packs", "catalog", "community")})

    def test_the_browsers_copy_is_the_same_list(self):
        r = self.browser()
        self.assertEqual(r.status_code, 201, r.content)
        offer = r.json()["offer"]
        self.assertEqual((offer["source"], offer["types"]), ("browser", 4))
        # The browser fetches the pack itself, so it is told where.
        self.assertEqual(offer["packs"][0]["url"], BASE + "packs/acme-test-1.1.0.zip")
        self.assertEqual(self.types("?source=browser&search=c9606r")["count"], 1)
        path = "device-types/Cisco/C9606R.yaml"
        res = self.add(path, source="browser", yaml={cid(path): CHASSIS}, images=True)[0]
        self.assertTrue(res["ok"], res)
        self.assertEqual(self.asked, [])  # nor its pictures

    def test_what_the_browser_sends_is_checked_like_the_rest(self):
        self.browser()
        path = "device-types/Cisco/C9606R.yaml"
        for yaml in ({}, {cid(path): 5}, {cid(path): "x" * (cl.MAX_YAML_BYTES + 1)},
                     {cid(path): CHASSIS + "# edited"}):
            self.assertFalse(self.add(path, source="browser", yaml=yaml)[0]["ok"])
        self.site_files[BASE + "packs.json"] = _packs(
            _row("acme-test"), _row("evil", file="https://evil.example.com/e.zip"))
        packs = self.browser().json()["offer"]["packs"]
        self.assertEqual([p["id"] for p in packs], ["acme-test"])
        for files in ({"packs": b"x", "catalog": b"y"}, {"packs": b"[]", "catalog": b"[]"},
                      {"packs": self.site_files[BASE + "packs.json"]}):
            self.assertEqual(self.offer(**files).status_code, 400)

    def test_an_offer_is_the_users_and_the_tenants_own(self):
        self.browser()
        second = self.admin_user("second")
        self.login(second)
        self.assertIsNone(self.client.get("/api/model-packs/library/offer/").json()["offer"])
        self.types("?source=browser", status=502)
        self.login(self.root, self.other)
        self.types("?source=browser", status=502)
        self.login(self.root)
        self.assertEqual(self.client.delete("/api/model-packs/library/offer/").status_code, 204)
        self.types("?source=browser", status=502)
        self.assertEqual(os.listdir(os.path.join(self.media, "model-packs", "offers")), [])

    def test_the_librarys_own_zip(self):
        body = zipped({cid(p): t for p, t in FILES.items()}, community())
        r = self.offer(file=body)
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual((r.json()["offer"]["source"], r.json()["offer"]["file"]),
                         ("file", "file.zip"))
        self.assertEqual(self.types("?source=file")["count"], 3)
        self.types("?source=browser", status=502)
        res = self.add("device-types/Acme/X1 & co.yaml", source="file")[0]
        self.assertTrue(res["ok"], res)
        self.assertEqual(self.asked, [])

    def test_any_zip_of_types(self):
        # A repository's own zip: one top folder, and files that aren't types.
        body = zipped({**FILES, "rack-types/APC/a.yaml": "form_factor: x\nmodel: a\n",
                       "README.md": "hi", "elevation-images/a.png": b"\x89PNG", "bad.yaml": "a: ["},
                      top="device-library-master/")
        self.assertEqual(self.offer(file=body).json()["offer"]["types"], 3)
        row = self.types("?source=file&search=X1")["results"][0]
        self.assertEqual((row["ports"], row["bays"], row["u_height"]), (3, 1, 1))
        self.assertTrue(self.add(row["file"], source="file")[0]["ok"])

    def test_an_index_cant_name_what_isnt_in_the_zip(self):
        body = zipped({cid("device-types/Cisco/C9606R.yaml"): CHASSIS}, community())
        self.assertEqual(self.offer(file=body).json()["offer"]["types"], 1)

    def test_files_that_are_no_types(self):
        for body in (b"plain", zipped({"a.txt": "x"}), zipped({"a.yaml": "x: 1"})):
            r = self.offer(file=body)
            self.assertEqual(r.status_code, 400)
            self.assertNotIn("pack", r.json())
        r = self.offer(file=self.p.zip_bytes())
        self.assertEqual((r.status_code, r.json()["pack"]), (400, True))
        with override_settings(MODEL_PACK_MAX_BYTES=10):
            self.assertIn("larger", self.offer(file=zipped(FILES)).json()["file"])

    def test_an_old_offer_is_dropped(self):
        self.browser()
        path = cl._offer_path(self.tenant, self.root, "browser")
        os.utime(path, (1, 1))
        self.types("?source=browser", status=502)
        self.assertFalse(path.exists())


class PackLaterTests(_Base):
    """The 3D pack of a type added from the community file."""

    def install(self):
        files = PackFiles(self.p.root)
        try:
            return import_pack(self.tenant, files, dry_run=False)
        finally:
            files.close()

    def test_the_pack_takes_the_type_over_and_leaves_its_devices(self):
        res = self.add("device-types/Acme/X1 & co.yaml")[0]
        dt = DeviceType.objects.get(pk=res["type"]["id"])
        dt.interface_templates.filter(name="Te1/0/2").update(description="uplink")
        dev = Device.objects.create(tenant=self.tenant, site=self.site, name="sw1",
                                    device_type=dt)
        materialize_device_components(dev)

        def built():
            return (sorted(dev.interfaces.values_list("name", "type")),
                    sorted(dev.module_bays.values_list("name", "position")))

        before = built()
        self.assertEqual((len(before[0]), len(before[1])), (3, 1))
        rows = {t.path: t for t in self.install().types}
        self.assertEqual(rows["device-types/Acme/X1.yaml"].action, "matched")
        self.assertEqual(rows["device-types/Acme/X1.yaml"].id, str(dt.pk))
        self.assertEqual(DeviceType.objects.filter(tenant=self.tenant).count(), 1)
        dt.refresh_from_db()
        self.assertTrue(dt.model_3d)
        self.assertEqual(dt.pack_state["pack"]["id"], "acme-test")
        # The pack's ports and bays, not both sets side by side.
        self.assertEqual(
            dict(dt.interface_templates.values_list("name", "type")),
            {"Te1/0/1": "10gbase-x-sfpp", "Te1/0/2": "10gbase-x-sfpp"})
        self.assertEqual(set(dt.module_bay_templates.values_list("name", flat=True)),
                         {"PS-0", "FAN 1"})
        self.assertEqual(dt.interface_templates.get(name="Te1/0/2").description, "uplink")
        dev.refresh_from_db()
        self.assertEqual((dev.device_type, built()), (dt, before))

    def match(self, **data):
        return _match(DeviceType, self.tenant, {
            "manufacturer": "acme", "model": "Acme X1", "part_number": "X1", **data})

    def test_matching(self):
        res = self.add("device-types/Acme/X1 & co.yaml")[0]
        dt = DeviceType.objects.get(pk=res["type"]["id"])
        self.assertEqual(self.match(), (dt, None))
        self.assertEqual(self.match(part_number="x1", model="Renamed"), (dt, None))
        # The pack corrected the part number.
        self.assertEqual(self.match(part_number="X1-NEW"), (dt, None))
        self.assertEqual(self.match(part_number="N", model="N", slug="acme-x1"), (dt, None))
        self.assertEqual(self.match(part_number="N", model="N", slug="other"), (None, None))
        self.assertEqual(self.match(manufacturer="Other"), (None, None))
        # A type that isn't from here is only its own part number.
        DeviceType.objects.filter(pk=dt.pk).update(pack_state=None)
        self.assertEqual(self.match(part_number="X1-NEW"), (None, None))

    def test_two_types_of_one_part_number_go_by_name(self):
        mfr = Manufacturer.objects.create(tenant=self.tenant, name="Acme", slug="acme")
        make = DeviceType.objects.create
        one = make(tenant=self.tenant, name="Acme X1", part_number="X1", manufacturer=mfr)
        two = make(tenant=self.tenant, name="Acme X1 kit", part_number="X1", manufacturer=mfr)
        # Made by hand, which one is meant is the person's to say.
        self.assertIn("more than one", self.match()[1])
        DeviceType.objects.filter(pk__in=[one.pk, two.pk]).update(
            pack_state={"pack": {"id": cl.PACK_ID}})
        one.refresh_from_db()
        self.assertEqual(self.match(), (one, None))
        self.assertIsNone(self.match(model="Third")[0])
        self.assertIn("more than one", self.match(model="Third")[1])


class TypeIndexTests(_AppBase):
    def test_a_catalyst_ordering_code_is_its_hardware(self):
        mfr = Manufacturer.objects.create(tenant=self.tenant, name="Cisco", slug="cisco")

        def make(part):
            return str(DeviceType.objects.create(tenant=self.tenant, name=part, part_number=part,
                                                 manufacturer=mfr).pk)

        p48, old = make("C9300-48P"), make("C6509")
        index = TypeIndex(self.tenant)
        for text in ("C9300-48P", "C9300-48P-A", "c9300-48p-e", "C9300-48P-10A", "C9300-48P-A="):
            self.assertEqual(index.match("Cisco Systems, Inc.", [text]), p48, text)
        self.assertEqual(index.match("", ["C9300-48P-A"]), p48)
        self.assertEqual(index.match("Cisco", ["C6509"]), old)
        for text in ("C6509-E", "C9300-48P-X", "C9300-48PX"):
            self.assertIsNone(index.match("Cisco", [text]), text)
        self.assertIsNone(index.match("Acme", ["C9300-48P-A"]))
        # The code's own type, when it is there, is the one.
        own = make("C9300-48P-E")
        self.assertEqual(TypeIndex(self.tenant).match("Cisco", ["C9300-48P-E"]), own)
