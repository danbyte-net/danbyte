"""Jobs the scheduler runs every few minutes start without Django's system
checks when run by hand (``run_scheduler --run`` or the plain command), so a
manual run costs no more than the job itself."""
from django.core.management import get_commands, load_command_class
from django.test import SimpleTestCase

from core.schedule import scheduler_tasks

#: At most this often counts as frequent.
OFTEN = 15 * 60


class TimerCommandTests(SimpleTestCase):
    def test_frequent_commands_skip_the_system_checks(self):
        names = {c for t in scheduler_tasks(bare_metal=True)
                 if t.every and t.every <= OFTEN for c in t.commands}
        self.assertIn("dispatch_checks", names)
        apps = get_commands()
        slow = [n for n in sorted(names)
                if load_command_class(apps[n], n).requires_system_checks]
        self.assertEqual(slow, [])
