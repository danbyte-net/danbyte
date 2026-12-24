"""YAML that somebody brings is read in one place, which refuses what unfolds
(#614)."""
from __future__ import annotations

import ast
import io
import time
import zipfile
from pathlib import Path
from unittest import mock

import yaml
from django.conf import settings
from django.contrib.auth.models import User
from django.test import SimpleTestCase
from rest_framework.test import APITestCase

from auth_api.models import UserProfile
from core.models import Organization, Tenant

from . import safe_yaml


def unfolds(levels=9) -> str:
    """The report's file: each block merges the one before it eight times."""
    lines = ["manufacturer: M", "model: X2", "slug: x2", "u_height: 1", "a0: &a0 {k: v}"]
    for n in range(1, levels + 1):
        lines += [f"a{n}: &a{n}", f"  <<: [{', '.join([f'*a{n - 1}'] * 8)}]"]
    return "\n".join(lines)


#: ``file`` -> why it may read YAML itself.
KNOWN = {"core/safe_yaml.py": "the one place"}
READS = {"load", "load_all", "safe_load", "safe_load_all", "full_load", "full_load_all",
         "unsafe_load", "unsafe_load_all", "compose", "compose_all", "parse", "scan"}
SKIP = ("tests", "migrations", "node_modules", ".venv", "frontend", "site-packages", "scripts/")


def reads_yaml(source: str) -> list[int]:
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(
                node.func.value, ast.Name) and node.func.value.id in ("yaml", "_yaml") \
                and node.func.attr in READS:
            found.append(node.lineno)
        elif isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] in (
                "yaml", "ruamel") or isinstance(node, ast.Import) and any(
                    a.name == "yaml" and a.asname not in (None, "_yaml")
                    or a.name.startswith("ruamel") for a in node.names):
            found.append(node.lineno)
    return found


class CodeTests(SimpleTestCase):
    def test_nothing_else_reads_yaml(self):
        root, found, seen = Path(settings.BASE_DIR), set(), 0
        for path in root.rglob("*.py"):
            name = path.relative_to(root).as_posix()
            if any(s in name for s in SKIP):
                continue
            seen += 1
            if reads_yaml(path.read_text()):
                found.add(name)
        self.assertGreater(seen, 500)
        self.assertEqual(found, set(KNOWN), "Read it with core.safe_yaml.load.")

    def test_the_reader_sees_them(self):
        for source in ("import yaml\nyaml.safe_load(x)", "from yaml import safe_load",
                       "import yaml as y", "import yaml\nyaml.load(x, Loader=L)"):
            self.assertTrue(reads_yaml(source), source)
        self.assertEqual(reads_yaml("import yaml\nyaml.safe_dump(x)"), [])


class LoadTests(SimpleTestCase):
    def test_what_is_refused(self):
        for text, says in (
            (unfolds(), "Line 7: merge keys (<<) are not allowed."),
            ("a: {x: 1}\nb:\n  <<: {y: 2}", "Line 3: merge keys (<<) are not allowed."),
            ("a: &a [1]\nb: *a", "Line 2: aliases"),
            ("[" * 60 + "]" * 60, "nested more than 50 levels"),
            ("[" * 100_000, "Line "),
            ("[" + "a," * 500_001 + "]", "more than 500,000 values"),
            ("a" * (safe_yaml.MAX_BYTES + 1), "larger than 2 MB"),
            ("a: .nan", "Line 1: nan is not a number"),
            ("a: 1\nb: 2020-13-45", "Line 2: 2020-13-45 can't be read"),
            ("a: 1\nb: \"\\0\"", "Line 2: the character \\x00"),
            (b"a: \xff", "UTF-8"), ("a: [1", "Line "),
            ("a: !!python/object/apply:os.system [x]", "Line 1: could not determine"),
        ):
            with self.subTest(says):
                started = time.monotonic()
                with self.assertRaises(yaml.YAMLError) as got:
                    safe_yaml.load(text)
                self.assertIn(says, str(got.exception))
                self.assertLess(time.monotonic() - started, 5)

    def test_what_is_read(self):
        text = ("# a\nmanufacturer: M\nu_height: 1.5\nis: yes\nday: 2020-01-02\nnone:\n"
                "say: 'a << b & *c'\nkeep: &named x\nports:\n  - {name: Gi1, n: 0x10}\n")
        self.assertEqual(safe_yaml.load(text), yaml.safe_load(text))
        self.assertEqual(safe_yaml.load(text.encode("utf-16")), yaml.safe_load(text))
        self.assertEqual([safe_yaml.load(t) for t in ("", None, b"", "# only")], [None] * 4)
        with self.assertRaisesMessage(yaml.YAMLError, "anchors and aliases"):
            safe_yaml.load(text, anchors=False)


class UploadTests(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        tenant = Tenant.objects.create(org=org, name="T", slug="t")
        user = User.objects.create_superuser("root", password="x")
        UserProfile.objects.get_or_create(user=user)[0].tenants.add(tenant)
        self.client.force_login(user)
        self.client.post(f"/api/tenants/{tenant.id}/switch/")

    def test_a_device_module_or_rack_type(self):
        started = time.monotonic()
        r = self.client.post("/api/device-types/import-yaml/", {"items": [
            unfolds(), f"{unfolds()}\nmodule_bays: []", f"form_factor: x\n{unfolds()}"]},
            format="json")
        self.assertEqual(r.content.decode().count("merge keys (<<) are not allowed"), 3,
                         r.content)
        self.assertLess(time.monotonic() - started, 3)

    def test_many_large_files_share_one_limit(self):
        large = "x: [" + "1," * 4_000 + "1]"
        with mock.patch.object(safe_yaml, "MAX_TOGETHER", 10_000):
            r = self.client.post("/api/device-types/import-yaml/",
                                 {"items": [large] * 6 + ["model: small"]}, format="json")
        said = [x["error"] for x in r.json()["results"]]
        self.assertNotIn("too large together", said[0])
        self.assertTrue(all("too large together" in x for x in said[3:]), said)
        # The next request starts anew, and outside of one there is no such limit.
        r = self.client.post("/api/device-types/import-yaml/", {"items": [large]}, format="json")
        self.assertNotIn("too large together", r.json()["results"][0]["error"])
        for _ in range(4):
            self.assertEqual(len(safe_yaml.load(large)["x"]), 4_001)

    def test_a_zip_for_the_library(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("types/x.yaml", unfolds())
        buf.seek(0)
        buf.name = "x.zip"
        started = time.monotonic()
        r = self.client.post("/api/model-packs/library/offer/", {"file": buf})
        self.assertEqual(r.status_code, 400, r.content)
        self.assertLess(time.monotonic() - started, 3)

    def test_json_that_is_nested_too_deep(self):
        for levels in (150, 5000, 200_000):
            body = '{"a":' * levels + "1" + "}" * levels
            r = self.client.post("/api/sites/", body, content_type="application/json")
            self.assertEqual(r.status_code, 400, levels)
            self.assertIn("nested more than 100", r.content.decode())


class CsvTests(SimpleTestCase):
    def test_a_header_wider_than_any_table(self):
        from api.io_files import FileTooLarge, _csv_rows

        with self.assertRaisesMessage(FileTooLarge, "too many columns"):
            list(_csv_rows(io.BytesIO(b"a," * 100_000 + b"\n" + b"1\n" * 10)))
        self.assertEqual(list(_csv_rows(io.BytesIO(b"a,b\n1,2\n"))), [{"a": "1", "b": "2"}])
