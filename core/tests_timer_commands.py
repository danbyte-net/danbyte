"""Commands a timer runs every few minutes start without Django's system
checks, which import every URL and view before any work is done."""
import re
from pathlib import Path

from django.conf import settings
from django.core.management import get_commands, load_command_class
from django.test import SimpleTestCase

SERVICES = Path(settings.BASE_DIR) / "services"
#: Every minute, or every N minutes: ``*:0/5``.
OFTEN = re.compile(r"^OnCalendar=\*:0/\d+", re.M)


class TimerCommandTests(SimpleTestCase):
    def test_frequent_commands_skip_the_system_checks(self):
        names = set()
        for timer in SERVICES.glob("*.timer"):
            if OFTEN.search(timer.read_text()):
                unit = timer.with_suffix(".service").read_text()
                names.update(re.findall(r"manage\.py ([a-z_]+)", unit))
        self.assertIn("dispatch_checks", names)
        apps = get_commands()
        slow = [n for n in sorted(names)
                if load_command_class(apps[n], n).requires_system_checks]
        self.assertEqual(slow, [])
