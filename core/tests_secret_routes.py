"""Every place that takes a secret kept for others in hand is on a known route
out, and every route asks before it is changed (core.secret_routes). Read from the
code, so a new integration that sends a login on fails here until it says where
to, and who is asked."""
from __future__ import annotations

import ast
from importlib import import_module
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.test import SimpleTestCase

from monitoring.secrets import EncryptedJSONField

from .secret_routes import FIELDS, ROUTES, SENDERS

#: What hands over a kept secret, by the name it is called or read by. A field
#: or method of this kind that is new belongs here, and FIELDS makes you look.
TAKES = {"secret_params", "resolve_secret", "resolve_psk", "resolve_ppk", "get_private_key",
         "read_managed", "read_external"}
ASKS = {"decides", "decides_outpost", "require_reader", "require_proof", "may_send_on",
        "require_again", "guard", "proof"}
SKIP = {"node_modules", ".venv", "frontend", "migrations", "tests", "site", "dist", "management",
        "examples", "docs", "scripts", ".claude", "danbyte_checks"}


def _modules():
    root = Path(settings.BASE_DIR)
    for path in root.rglob("*.py"):
        parts = path.relative_to(root).parts
        if not SKIP & set(parts) and not path.name.startswith(("tests", "conftest")) \
                and not path.name.endswith("_testing.py"):
            yield ".".join(parts)[:-3], path


def _functions(tree):
    """``(qualified name, node)`` of the functions at the top or in a class."""
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            yield node.name, node
        elif isinstance(node, ast.ClassDef):
            for sub in node.body:
                if isinstance(sub, ast.FunctionDef | ast.AsyncFunctionDef):
                    yield f"{node.name}.{sub.name}", sub


def _takes(node) -> bool:
    for n in ast.walk(node):
        if isinstance(n, ast.Attribute) and n.attr in TAKES and isinstance(n.ctx, ast.Load):
            return True
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and (
                n.func.id in TAKES or n.func.id == "getattr" and any(
                    isinstance(a, ast.Constant) and a.value in TAKES for a in n.args)):
            return True
    return False


class SecretRouteTests(SimpleTestCase):
    maxDiff = None

    def test_every_function_that_takes_one_is_on_a_route(self):
        found = {f"{module}:{name}" for module, path in _modules()
                 for name, node in _functions(ast.parse(path.read_text()))
                 if _takes(node)}
        self.assertEqual(sorted(found - set(SENDERS)), [], "say where these send it")
        self.assertEqual(sorted(set(SENDERS) - found), [], "these take none any more")
        self.assertEqual(set(SENDERS.values()) - set(ROUTES), set())

    def test_every_route_asks_or_says_why_not(self):
        for name, route in ROUTES.items():
            with self.subTest(name):
                self.assertTrue(route.asks or route.because)
            for where in route.asks:
                with self.subTest(where):
                    module, qualified = where.split(":")
                    path = Path(import_module(module).__file__)
                    node = dict(_functions(ast.parse(path.read_text()))).get(qualified)
                    self.assertIsNotNone(node, "gone")
                    names = {n.func.id if isinstance(n.func, ast.Name) else
                             getattr(n.func, "attr", "")
                             for n in ast.walk(node) if isinstance(n, ast.Call)}
                    names |= {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}
                    self.assertTrue(names & ASKS, f"asks nobody: {sorted(names)}")

    def test_every_encrypted_field_is_sorted(self):
        found = {f"{m._meta.label_lower}.{f.name}" for m in apps.get_models()
                 for f in m._meta.fields if isinstance(f, EncryptedJSONField)}
        self.assertEqual(sorted(found - set(FIELDS)), [], "own, handed on or never leaves?")
        self.assertEqual(sorted(set(FIELDS) - found), [])
