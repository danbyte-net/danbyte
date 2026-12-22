"""What the app is told a set takes is what the server takes."""
from __future__ import annotations

import json
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

from api.object_writes import viewset_for

from . import change_set_types as types
from .change_set_writes import MANY, routes, rules, why_not
from .collecting import _ASKS, _OWN

FIXTURE = Path(settings.BASE_DIR) / "frontend/src/lib/change-set-writes.fixture.json"


def payload() -> dict:
    return {"types": sorted(types.TAKEN), "refused": {**types.LATER, **types.NEVER},
            "writes": rules()}


def collected(cls, action) -> bool:
    """:meth:`planning.collecting.CollectView._collect`, up to the body."""
    model = getattr(getattr(cls, "queryset", None), "model", None)
    if model is None or viewset_for(model) is not cls:
        return False
    label = model._meta.label_lower
    return label in types.TAKEN and (
        action in ("create", "update", "partial_update", "destroy", "bulk_delete")
        or action == "bulk_create" and label in MANY)


class WritesTests(SimpleTestCase):
    def test_the_rules_say_what_the_server_does(self):
        wrong = []
        for method, path, cls, action in routes():
            probe = path.replace("{}", "00000000-0000-0000-0000-000000000000")
            takes = bool(_OWN.match(probe) or _ASKS.match(probe)) or collected(cls, action)
            if takes != (why_not(method, path) == ""):
                wrong.append((method, path, action, "taken" if takes else "refused"))
        self.assertEqual(wrong, [])

    def test_the_app_is_tested_against_these_rules(self):
        """The frontend's test reads them from a file: no server there. Write
        it anew with ``python manage.py change_set_writes``."""
        self.assertEqual(json.loads(FIXTURE.read_text()), json.loads(json.dumps(payload())))
