"""Where a setting is: the assistant's answers, and the links into Settings that
mails and lists carry (0.22 settings overhaul)."""
from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from django.conf import settings
from django.test import SimpleTestCase

from . import settings_catalog as cat

ROOT = Path(settings.BASE_DIR)
ROUTES = ROOT / "frontend" / "src" / "routes"
LINK = re.compile(r'"(/settings(?:/[a-z-]+)*(?:\?[a-z=&]+)?(?:#[a-z0-9-]+)?)"')


class FindTests(SimpleTestCase):
    def first(self, query):
        return cat.find(query)[0]

    def test_the_words_people_use(self):
        for query, setting in (
                ("logo", "Identity"), ("proxy", "Outbound delivery"),
                ("where do I change the logo", "Identity"),
                ("who may approve change sets", "Change sets"),
                ("change log", "Change log"), ("warranty", "Support coverage"),
                ("datalix", "Datalix sync"), ("Default check interval", "Schedule"),
                ("users", "Users")):
            with self.subTest(query):
                self.assertEqual(self.first(query)["setting"], setting)
        self.assertIn("Site certificate", [m["setting"] for m in cat.find("certificate")])

    def test_a_whole_word_is_not_the_beginning_of_another(self):
        self.assertNotIn("Sessions", [m["setting"] for m in cat.find("logo")])
        self.assertIn("Site certificate", [m["setting"] for m in cat.find("certif")])

    def test_the_level_is_in_the_link(self):
        self.assertEqual(self.first("config drift")["url"],
                         "/settings/monitoring?scope=deployment#config-drift")
        self.assertEqual(self.first("alerting")["url"], "/settings/monitoring#alerting")
        self.assertEqual(self.first("last seen")["who"], "superuser")


class LinkTests(SimpleTestCase):
    """Every address of a settings page in the server's code."""

    def links(self):
        for path in ROOT.rglob("*.py"):
            rel = path.relative_to(ROOT)
            if rel.parts[0] in (".venv", "frontend", "site", "node_modules") \
                    or path.name.startswith("test") or "migrations" in rel.parts:
                continue
            for link in LINK.findall(path.read_text(encoding="utf-8")):
                yield str(rel), link

    def test_they_lead_to_a_card_at_its_level(self):
        data = cat._catalog()
        pages = {p["to"]: p for p in data["pages"]}
        seen = []
        for where, link in self.links():
            seen.append(link)
            with self.subTest(where=where, link=link):
                parts = urlsplit(link)
                name = parts.path.strip("/").replace("/", ".")
                self.assertTrue((ROUTES / f"{name}.tsx").exists(), "no such page")
                page = pages.get(parts.path)
                level = parse_qs(parts.query).get("scope", [None])[0]
                if level:
                    self.assertIn(level, page["scopes"])
                if parts.fragment:
                    card = next((c for c in data["cards"] if c["page"] == page["key"]
                                 and cat.anchor(c["label"]) == parts.fragment), None)
                    self.assertIsNotNone(card, "no such card")
                    if page.get("defaultScope"):
                        self.assertIn(level or page["defaultScope"],
                                      card.get("scopes", page["scopes"]))
        self.assertIn("/settings/monitoring?scope=deployment#email-digest", seen)
        self.assertGreater(len(seen), 10)
