"""A setting's pattern that never ends is stopped (#606)."""
from __future__ import annotations

import time

from core.tests_patterns import LONG, SLOW

from .models import Blueprint
from .tests import BLUEPRINTS, Base


class SlowPatternTests(Base):
    def test_a_check_is_answered_at_once(self):
        """A viewer's check, fifty settings deep."""
        body = "parameters:\n" + "".join(
            f'  p{n}: {{type: text, pattern: "{SLOW}", default: "{LONG}"}}\n' for n in range(50))
        started = time.monotonic()
        found = self.ok(self.client.post(f"{BLUEPRINTS}check/", {"body": body}, format="json"))
        self.assertLess(time.monotonic() - started, 6)
        self.assertEqual(len(found["errors"]), 50)
        self.assertEqual(found["errors"][0], {
            "where": "parameters.p0",
            "message": "default: This pattern takes too long to match; simplify it."})
        self.assertEqual(found["error"]["line"], 2)

    def test_a_value_typed_at_a_deploy(self):
        body = f'parameters:\n  code: {{type: text, pattern: "{SLOW}"}}\nobjects: []\n'
        r = self.client.post(BLUEPRINTS, {"name": "S", "body": body}, format="json")
        slow = Blueprint.objects.get(pk=self.ok(r, 201)["id"])
        p = self.ok(self.plan(slow, **self.target(code=LONG)))
        self.assertIn("takes too long to match", str(p))
        self.assertNotIn("takes too long", str(self.ok(self.plan(slow, **self.target(code="aa")))))
