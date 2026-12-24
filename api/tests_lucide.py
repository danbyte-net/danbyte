"""The icons the server draws (sensitivity labels on PDFs) by the name that was picked."""
import re

from django.conf import settings
from django.test import SimpleTestCase

from api.templatetags.api_extras import LUCIDE_DIR, _load_lucide


class IconTests(SimpleTestCase):
    def test_renamed_icons_are_drawn_by_both_names(self):
        source = (settings.BASE_DIR / "frontend/src/lib/lucide-renamed.ts").read_text()
        names = re.findall(r'^  "?([a-z0-9-]+)"?: "([a-z0-9-]+)"', source, re.M)
        names += re.findall(r'^  "?([a-z0-9-]+)"?:\n\s+"([a-z0-9-]+)"', source, re.M)
        self.assertGreater(len(names), 60)
        self.assertEqual([n for pair in names for n in pair if not _load_lucide(n)], [])

    def test_a_drawing_has_no_size_and_no_license_line(self):
        for name in ("building-complex", "building-2"):
            svg = _load_lucide(name)
            self.assertTrue(svg.startswith("<svg"))
            self.assertNotIn('width="24"', svg)

    def test_an_unknown_name_is_nothing(self):
        for name in ("no-such-icon", "../settings", ""):
            self.assertEqual(_load_lucide(name), "")
        self.assertTrue(LUCIDE_DIR.is_dir())
