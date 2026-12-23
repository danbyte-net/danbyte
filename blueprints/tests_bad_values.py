"""Values no answer could carry in a blueprint (#605): a message that says
where, at every way in."""
from __future__ import annotations

import json

from .models import Blueprint
from .tests import BLUEPRINTS, Base

RACK = "objects:\n  - rack: {name: %s}"
BAD = {
    "a number that is none": ("objects:\n  - rack: {name: R1, u_height: .nan}", 2),
    "one without end": ("objects:\n  - rack: {name: R1, u_height: .inf}", 2),
    "one too large": ("objects:\n  - rack: {name: R1, u_height: 1.0e+999}", 2),
    "half a character": (RACK % '"\\ud800"', 2),
    "in a key": ('objects: []\n"\\udc00": 1', 2),
    "in a default": ('parameters:\n  code: {type: text, default: "\\ud800"}', 2),
    "a zero character": ('parameters:\n  code: {type: text, default: "\\0"}', 2),
    "half a character, not escaped": (RACK % "\ud800", 2),
    "no date": (RACK % "2020-13-45", 2),
    "too many digits": (RACK % ("9" * 6000), 2),
    "too deep": ("[" * 9000, None),
}


class BadValueTests(Base):
    def post(self, path, body):
        # Escaped, as a browser sends it: the test client can't write it plain.
        return self.client.post(f"{BLUEPRINTS}{path}", json.dumps(body),
                                content_type="application/json")

    def test_every_way_in_says_where(self):
        for what, (body, line) in BAD.items():
            with self.subTest(what):
                found = self.ok(self.post("check/", {"body": body}))
                self.assertFalse(found["ok"])
                self.assertEqual(found["error"]["line"], line)
                read = self.ok(self.post("parse/", {"body": body}))
                self.assertIsNone(read["document"])
                self.assertTrue(read["error"])
                self.assertEqual(self.post("", {"name": "N", "body": body}).status_code, 400)
                self.assertEqual(self.post("import/", {
                    "name": "N", "text": body}).status_code, 400)
        self.assertEqual(Blueprint.objects.count(), 1)

    def test_a_saved_one_opens_and_can_be_corrected(self):
        """As 0.22.0-dev1 saved it."""
        old = Blueprint.objects.create(
            tenant=self.tenant, name="Old", slug="old", body=RACK % '"\\ud800"',
            parameters=[], summary={"rack": 1})
        url = f"{BLUEPRINTS}{old.pk}/"
        self.assertIn("ud800", self.ok(self.client.get(url))["body"])
        p = self.ok(self.plan(old, **{"site_id": str(self.site_a.pk)}))
        self.assertFalse(p["ok"])
        self.assertIn("Line 2: the character", str(p))
        self.assertNotEqual(self.deploy("x", old).status_code, 500)
        for path in ("drift/", "export/", "used-by/", "versions/"):
            self.assertEqual(self.client.get(url + path).status_code, 200, path)
        self.assertEqual(self.client.patch(url, {"description": "x"}, format="json").status_code,
                         200)
        self.ok(self.client.patch(url, {"body": RACK % "R1"}, format="json"))
        self.assertTrue(self.ok(self.plan(old, **{"site_id": str(self.site_a.pk)}))["ok"])

    def test_typed_at_a_deploy(self):
        for body in ({"values": {"code": "\ud800"}}, {"values": {"\ud800": 1}},
                     {"overrides": {"a": {"name": "\udfff"}}}, {"adopt": ["\ud800"]}):
            r = self.post(f"{self.blueprint.pk}/plan/", {**self.target(), **body})
            self.assertEqual(r.status_code, 400, r.content)
            self.assertIn("can't be used in text", str(r.json()[next(iter(body))]))

    def test_the_builders_document(self):
        for value in ("\ud800", 1e999):
            r = self.client.post(
                f"{BLUEPRINTS}dump/",
                '{"document": {"objects": [{"rack": {"name": %s}}]}}' % (
                    "1e999" if value == 1e999 else '"\\ud800"'),
                content_type="application/json")
            self.assertEqual(r.status_code, 400, r.content)
