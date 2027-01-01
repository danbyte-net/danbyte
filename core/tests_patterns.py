"""Every pattern somebody typed is matched under a deadline (#202, #606). The
code is read: a use of ``re`` on text that isn't written there, or of a
database regular expression, has to be on the list below, with why."""
from __future__ import annotations

import ast
import time
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

from danbyte_checks import patterns

SLOW = "^(a|a)*$"
LONG = "a" * 200 + "!"

#: ``file:function`` -> why its pattern is not one that somebody typed.
KNOWN = {
    "api/drawing_pdf.py:length": "the name of an attribute, from the code",
    "api/floor_plan_pdf.py:_LegendItemSerializer": "a constant of another file",
    "api/model_projection.py:_type_rules": "a table kept in the repository",
    "api/package_names.py:__init__": "a glob, written out by _glob so that it never goes back",
    "contrib/provider-notices/ingest_mail.py:parse_carrierone": "names from the code",
    "core/upgrade_notes.py:_tls_pinned": "two names from the code",
    "danbyte_checks/fingerprints.py:<module>": "a table in the same file",
    "danbyte_checks/fingerprints.py:_recog": "a table kept in the repository",
    "danbyte_checks/snmp_facts.py:_vlan_in": "called with patterns from the code",
    "monitoring/secret_store_azure.py:managed_refs": "constants and an escaped name",
    "planning/change_set_writes.py:why_not": "the text of two constants",
    "planning/looking.py:__init__": "escaped table names",
    "vulnerabilities/identifiers.py:_release_number": "a table in the same file",
    # The database's own engine, which doesn't go back over what it read; a
    # pattern it finds too large it refuses (core.expressions.regex_error).
    "api/cable_types.py:_part_no_q": "PostgreSQL, a whole number",
    "api/cable_types.py:_text_q": "PostgreSQL, a whole number",
    "api/list_table.py:_cmp": "PostgreSQL",
    "audit/api.py:get_queryset": "PostgreSQL, escaped names",
    "compliance/interfaces.py:_is_speed": "PostgreSQL, two numbers",
    "blueprints/includes.py:used_by": "PostgreSQL, an escaped slug",
}

CALLS = {"compile", "search", "match", "fullmatch", "sub", "subn", "split", "findall",
         "finditer", "template"}
SKIP = ("tests", "migrations", "node_modules", ".venv", "frontend", "site-packages", "scripts/")
HELPER = "danbyte_checks/patterns.py"


class Reader(ast.NodeVisitor):
    """The uses in one file that take a pattern from somewhere else."""

    def __init__(self, tree):
        self.found: list[tuple[str, int]] = []
        self.where = ["<module>"]
        self.modules: set[str] = set()
        self.names: set[str] = set()  # ``from re import search``
        self.regex = False
        #: Module constants made of nothing but text written there.
        self.constants: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    if a.name in ("re", "regex", "re2"):
                        self.modules.add(a.asname or a.name)
                        self.regex |= a.name != "re"
            elif isinstance(node, ast.ImportFrom) and node.module in ("re", "regex", "re2"):
                self.names |= {a.asname or a.name for a in node.names if a.name in CALLS}
        for node in tree.body:
            if isinstance(node, ast.Assign) and self.written(node.value):
                self.constants |= {t.id for t in node.targets if isinstance(t, ast.Name)}

    def written(self, node) -> bool:
        if isinstance(node, ast.Constant):
            return True
        if isinstance(node, ast.JoinedStr):
            return all(self.written(v) for v in node.values)
        if isinstance(node, ast.FormattedValue):
            return self.written(node.value)
        if isinstance(node, ast.BinOp):
            return self.written(node.left) and self.written(node.right)
        if isinstance(node, ast.Name):
            return node.id in self.constants
        # Escaped text, joined or not, is text to find and no pattern.
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr == "escape":
                return True
            if node.func.attr == "join" and self.written(node.func.value) and node.args:
                return self.written(node.args[0])
            if node.func.attr in ("format", "lower", "upper"):
                return self.written(node.func.value) and all(map(self.written, node.args))
        if isinstance(node, (ast.GeneratorExp, ast.ListComp)):
            return self.written(node.elt)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and (
                node.func.id in ("map", "sorted")):
            return ast.unparse(node.args[0]).endswith("re.escape") or self.written(node.args[0])
        return False

    def _scope(self, node):
        self.where.append(node.name)
        self.generic_visit(node)
        self.where.pop()

    visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = _scope

    def note(self, node):
        self.found.append((self.where[-1], node.lineno))

    def visit_Call(self, node):
        f = node.func
        ours = (isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name)
                and f.value.id in self.modules and f.attr in CALLS) or (
                    isinstance(f, ast.Name) and f.id in self.names)
        name = getattr(f, "attr", getattr(f, "id", ""))
        takes = ours or name in ("RegexValidator", "RegexField")
        given = node.args[0] if node.args else next(
            (k.value for k in node.keywords if k.arg in ("pattern", "regex")), None)
        if takes and given is not None and not self.written(given):
            self.note(node)
        for k in node.keywords:
            if k.arg and k.arg.endswith(("__regex", "__iregex")) and not self.written(k.value):
                self.note(node)
        self.generic_visit(node)

    def visit_Dict(self, node):
        for k, v in zip(node.keys, node.values, strict=True):
            text = ast.unparse(k) if k is not None else ""
            if text.rstrip("'\"").endswith(("__regex", "__iregex")) and not self.written(v):
                self.note(node)
        self.generic_visit(node)


def unguarded(source: str) -> list[tuple[str, int]]:
    tree = ast.parse(source)
    reader = Reader(tree)
    reader.visit(tree)
    if reader.regex:
        reader.found.append(("import regex", 1))
    return reader.found


class CodeTests(SimpleTestCase):
    def test_every_typed_pattern_has_a_deadline(self):
        root, found, seen = Path(settings.BASE_DIR), [], 0
        for path in sorted(root.rglob("*.py")):
            name = path.relative_to(root).as_posix()
            if name == HELPER or any(s in name for s in SKIP):
                continue
            seen += 1
            found += [(f"{name}:{where}", line) for where, line in unguarded(
                path.read_text())]
        self.assertGreater(seen, 500)
        new = [f"{where} (line {line})" for where, line in found if where not in KNOWN]
        self.assertEqual(new, [], "Match it with danbyte_checks.patterns, or say in KNOWN "
                                  "why nobody types it.")
        self.assertEqual(set(KNOWN) - {w for w, _ in found}, set(), "no longer there")

    def test_the_reader_sees_them(self):
        for source in ("import re\ndef f(p): re.search(p, 'x')",
                       "import re as _re\n_re.compile(row.pattern)",
                       "from re import fullmatch\nfullmatch(spec['pattern'], v)",
                       "import regex", "import re\nre.sub(f'^{p}$', '', v)",
                       "qs.filter(name__regex=typed)", "Q(**{f'{path}__iregex': typed})",
                       "RegexValidator(regex=row.rule)"):
            self.assertTrue(unguarded(source), source)
        for source in ("import re\nA = r'a+'\nre.search(A + r'b', x)",
                       "import re\nre.search(rf'^{re.escape(x)}$', y)"):
            self.assertEqual(unguarded(source), [], source)


class DeadlineTests(SimpleTestCase):
    def test_a_slow_one_is_stopped(self):
        started = time.monotonic()
        with self.assertRaisesMessage(patterns.SlowPattern, "takes too long to match"):
            patterns.compile(SLOW).fullmatch(LONG)
        self.assertLess(time.monotonic() - started, 1)

    def test_many_slow_ones_are_no_slower_than_a_few(self):
        started = time.monotonic()
        with patterns.budget(0.5):
            for _ in range(50):
                with self.assertRaises(patterns.SlowPattern):
                    patterns.compile(SLOW).fullmatch(LONG)
            self.assertTrue(patterns.compile("^a").search is not None)
        self.assertLess(time.monotonic() - started, 1.5)

    def test_a_job_leaves_a_hopeless_one_alone(self):
        rx, started = patterns.compile(SLOW + "|x{99}"), time.monotonic()
        for _ in range(100):
            with self.assertRaises(patterns.SlowPattern):
                rx.fullmatch(LONG)
        self.assertLess(time.monotonic() - started, 2.5)

    def test_an_outpost_has_no_regex_package(self):
        from unittest import mock

        with mock.patch.object(patterns, "regex", None):
            with self.assertRaises(patterns.SlowPattern):
                patterns.compile("^(a+)+$").fullmatch("a" * 60 + "!")
            self.assertTrue(patterns.compile("^A+$", patterns.IGNORECASE).search("aaa"))

    def test_one_that_grows_too_big_is_refused(self):
        for text in ("(((a{999}){999}){999}){999}", "(" * 90 + "a" + "){1,9}" * 90,
                     r"(\p{L}{999}){999}"):
            with self.assertRaises(patterns.PatternError) as caught:
                patterns.compile(text)
            self.assertEqual(str(caught.exception), patterns.TOO_BIG)
        self.assertEqual(patterns.check("(a{999}){999}"), patterns.TOO_BIG)
        for text in (r"^\d{1,3}(\.\d{1,3}){3}$", r"([a-z0-9-]{1,63}\.){1,8}[a-z]{2,}", r"\p{L}{1,50}"):
            patterns.compile(text)

    def test_on_save(self):
        self.assertEqual(patterns.check(r"Version\s+([0-9]\S*)"), "")
        self.assertIn("Not a valid regular expression", patterns.check("("))
        self.assertEqual(patterns.check(SLOW), patterns.TOO_SLOW)
        # An Outpost could not read it.
        self.assertIn("Not a valid", patterns.check(r"\p{L}+"))


class UseTests(SimpleTestCase):
    """What the stored ones do when they are too slow: nothing, and soon."""

    def test_a_platforms_version_pattern(self):
        from api.software_versions import extract, validate_version_pattern

        started = time.monotonic()
        self.assertIsNone(extract(LONG, "^((a|a)*)$"))
        self.assertLess(time.monotonic() - started, 1)
        with self.assertRaisesMessage(Exception, "takes too long to match"):
            validate_version_pattern("^((a|a)*)$")

    def test_a_placement_rule(self):
        from integrations.placement import pattern_matches

        self.assertFalse(pattern_matches(f"regex:{SLOW}", LONG))
        self.assertTrue(pattern_matches("regex:^ESX", "esx-1"))

    def test_a_check(self):
        from danbyte_checks.base import CheckConfigError, get_checker

        for kind, key in (("tcp", "expect"), ("udp", "expect"), ("telnet", "expect"),
                          ("http", "expected_body_regex"), ("ssh", "expected_output_regex")):
            with self.assertRaisesMessage(CheckConfigError, "takes too long"):
                get_checker(kind).validate_params({"port": 1, key: SLOW})

    def test_package_globs(self):
        import fnmatch

        from api.package_names import Matcher

        names = ["nginx", "nginx-common", "a-b-c", "abcabc", "a" * 120 + "c", "cab", "a.b"]
        for glob in ("nginx*", "*nginx", "a*b*c", "*a*b*", "a**c", "*" + "a*" * 40 + "b", "a.b*"):
            matcher = Matcher([(1, [f"generic:{glob}"])])
            for name in names:
                with self.subTest(glob=glob, name=name):
                    self.assertEqual(bool(matcher.match("generic", name)),
                                     fnmatch.fnmatchcase(name, glob))
