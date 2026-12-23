"""Remove the change log entries earlier versions wrote for syncs and polls.

    manage.py remove_sync_entries            # what would go
    manage.py remove_sync_entries --delete
    manage.py remove_sync_entries --delete --give-back-disk

What goes and what never does: audit/cleanup.py.
"""
from __future__ import annotations

from django.core.management.base import BaseCommand
from django.db.utils import OperationalError
from django.template.defaultfilters import filesizeformat

from audit import cleanup


class Command(BaseCommand):
    help = "Remove change log entries of syncs and polls (lists them unless --delete)."

    def add_arguments(self, parser):
        parser.add_argument("--delete", action="store_true", help="Remove them.")
        parser.add_argument("--give-back-disk", action="store_true",
                            help="Then rewrite the table, so that the disk gets the space "
                                 "back. Saves wait while it runs.")

    def handle(self, *args, **opts):
        found = cleanup.count()
        for kind in found["kinds"]:
            self.stdout.write(f"{kind['entries']:>12,}  {filesizeformat(kind['bytes']):>12}  "
                              f"{kind['label']}")
        self.stdout.write(f"{found['entries']:>12,}  {filesizeformat(found['bytes']):>12}  "
                          "in total")
        if opts["delete"] and found["entries"]:
            out = cleanup.remove(lambda o: self.stdout.write(
                f"\r{o['entries']:,} removed", ending=""))
            cleanup.reuse_space()
            self.stdout.write("\r" + self.style.SUCCESS(
                f"Removed {out['entries']:,} entries, {filesizeformat(out['bytes'])}."))
        elif found["entries"]:
            self.stdout.write("Nothing removed. Add --delete to remove them.")
        if opts["give_back_disk"]:
            try:
                cleanup.give_back_space()
            except OperationalError as exc:
                self.stderr.write(f"The table is in use, try again later: {exc}")
