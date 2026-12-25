"""Download a release, then become the bundle launcher.

What ``danbyte-upgrade.service`` runs on a bundle install
(``core.upgrade.start_upgrade``). Not for use by hand: it needs the lock of an
upgrade that was started. ``danbyte upgrade online`` starts one.
"""
from __future__ import annotations

import os
import signal
from pathlib import Path

from django.core.management.base import BaseCommand


def _first_environment() -> dict[str, str]:
    """The environment this process was started with. ``os.environ`` has all
    of ``.env`` in it by now, which the launcher and the new release must read
    for themselves: the upgrade can change it."""
    try:
        raw = Path("/proc/self/environ").read_bytes()
    except OSError:
        return dict(os.environ)
    pairs = (item.split(b"=", 1) for item in raw.split(b"\0") if b"=" in item)
    return {os.fsdecode(k): os.fsdecode(v) for k, v in pairs}


class Command(BaseCommand):
    help = "Download a release and start its upgrade (run by danbyte-upgrade.service)."

    def add_arguments(self, parser):
        parser.add_argument("version", help="release tag")

    def handle(self, *args, **opts):
        from core import upgrade, upgrade_download

        bundle = upgrade_download.run(opts["version"])
        if bundle is None:
            raise SystemExit(1)
        env = _first_environment()
        env["DANBYTE_UPGRADE_PCT_BASE"] = str(upgrade_download.PCT_SHARE)
        # Python ignores these; the launcher's shell expects them to work.
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)
        signal.signal(signal.SIGXFSZ, signal.SIG_DFL)
        os.execve("/bin/sh", ["/bin/sh", str(upgrade.BUNDLE_SCRIPT), str(bundle),
                              "--version", opts["version"]], env)
