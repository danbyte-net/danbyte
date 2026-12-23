"""A value that a random id can hold is no proof that something is hidden."""
from __future__ import annotations

import uuid

from django.test import SimpleTestCase

from core.text_testing import without_ids
from danbyte.test_runner import may_be_in_a_uuid


class LuckTests(SimpleTestCase):
    def test_what_an_id_can_hold(self):
        some = str(uuid.uuid4())
        for value in ("cab-b", "4321", "12345", "b", some[:8], some[6:15], some[20:28]):
            self.assertTrue(may_be_in_a_uuid(value), value)
        for value in ("hidden-cabinet", "rack-b", "C-77", "10.0.0.1", "a-b-c", "", some):
            self.assertFalse(may_be_in_a_uuid(value), value)

    def test_such_a_check_fails_whatever_the_ids_are(self):
        answer = f'{{"id": "{uuid.uuid4()}", "name": "x"}}'
        with self.assertRaisesMessage(AssertionError, "part of a random id"):
            self.assertNotIn("dead", answer)
        with self.assertRaisesMessage(AssertionError, "part of a random id"):
            self.assertNotIn(b"4321", answer.encode())
        self.assertNotIn("4321", without_ids(answer))
        self.assertNotIn("4321", "no ids here")
        self.assertNotIn("4321", [answer])

    def test_a_text_without_its_ids(self):
        one = uuid.uuid4()
        for answer in (f"a {one} b", {"a": one, "b": [one.hex]}, f"<{one}>".encode()):
            text = without_ids(answer)
            self.assertNotIn(str(one)[24:], text)
            self.assertIn("<id>", text)
