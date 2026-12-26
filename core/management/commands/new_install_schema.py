"""Make or check the ready-made database of a new installation (core.new_install).

    python manage.py new_install_schema --write   # before a release
    python manage.py new_install_schema --check   # CI, on a slowly migrated database

Both need ``pg_dump`` no older than the server; ``PG_DUMP`` names another
command. The user needs CREATEDB: the work is done in a scratch database.
"""
from __future__ import annotations

import difflib
import gzip
import json
import os
import re
import shlex
import subprocess
import sys

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from core import new_install

_STAMP = r"\d{4}-\d\d-\d\d[ T]\d\d:\d\d:\d\d(?:\.\d+)?[+-]\d\d(?::\d\d)?"
_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
#: Lines of a dump that set up psql's or pg_dump's session, or need the owner
#: of the extension.
_SESSION = re.compile(r"^(\\|SET |SELECT pg_catalog\.set_config\(|COMMENT ON (EXTENSION|SCHEMA) )")


def clean(dump: str) -> str:
    """The statements alone, as any PostgreSQL that Danbyte runs on takes them."""
    lines = [line for line in dump.splitlines()
             if line.strip() and not line.startswith("--") and not _SESSION.match(line)]
    return "\n".join(lines) + "\n"


def comparable(sql: str) -> list[str]:
    """The lines without what differs from one installation to the next: ids,
    times, and the order the migrations were applied in."""
    sql = re.sub(_UUID, "<id>", re.sub(_STAMP, "<time>", sql))
    # PostgreSQL prints a list of texts in two ways, the second once the rule
    # was loaded from a dump. Both mean the same.
    sql = re.sub(r"\(ARRAY\[([^\]]*)\]\)::text\[\]",
                 lambda m: "ARRAY[" + re.sub(r"('[^']*'::character varying)", r"(\1)::text", m[1])
                 + "]", sql)
    lines = sql.splitlines()
    applied = re.compile(r"^\s*\(\d+, ('[^']+', '[^']+', '<time>'\))[,;]$")
    rest = [line for line in lines if not applied.match(line)]
    return rest + sorted(m[1] for line in lines if (m := applied.match(line)))


class Command(BaseCommand):
    help = "Make or check the ready-made database of a new installation."

    def add_arguments(self, parser):
        what = parser.add_mutually_exclusive_group(required=True)
        what.add_argument("--write", action="store_true",
                          help="Apply every migration to a scratch database and keep the result.")
        what.add_argument("--check", action="store_true",
                          help="Compare the file with this database, which "
                               "DANBYTE_SLOW_MIGRATE=1 migrate filled.")

    def handle(self, *args, **options):
        self.scratch = f"{settings.DATABASES['default']['NAME']}_newinstall"
        self._admin(f'DROP DATABASE IF EXISTS "{self.scratch}"')
        self._admin(f'CREATE DATABASE "{self.scratch}"')
        try:
            self._write() if options["write"] else self._check()
        finally:
            self._admin(f'DROP DATABASE IF EXISTS "{self.scratch}"')

    def _admin(self, sql: str) -> None:
        with connection.cursor() as c:
            c.execute(sql)

    def _migrate(self, **env) -> str:
        return subprocess.run([sys.executable, "manage.py", "migrate", "--noinput"],
                              cwd=settings.BASE_DIR, check=True, stdout=subprocess.PIPE, text=True,
                              env={**os.environ, "DB_NAME": self.scratch, **env}).stdout

    def _dump(self, name: str, *more: str) -> str:
        db = settings.DATABASES["default"]
        out = subprocess.run(
            [*shlex.split(os.environ.get("PG_DUMP", "pg_dump")), "-h", db["HOST"] or "127.0.0.1",
             "-p", str(db["PORT"] or 5432), "-U", db["USER"], "--no-owner", "--no-privileges",
             "--inserts", "--rows-per-insert=1000", *more, name],
            env={**os.environ, "PGPASSWORD": db["PASSWORD"]}, capture_output=True, text=True)
        if out.returncode:
            raise CommandError(out.stderr.strip() or "pg_dump failed")
        return clean(out.stdout)

    def _write(self) -> None:
        # Without what Django and Danbyte do after migrating: a new
        # installation does that itself.
        self._migrate(DANBYTE_SLOW_MIGRATE="1", DANBYTE_MIGRATIONS_ONLY="1")
        sql = re.sub(f"'{_STAMP}'", "now()", self._dump(self.scratch))
        names = re.findall(r"\(\d+, '([a-z_0-9]+)', '([a-z_0-9A-Z]+)', now\(\)\)", sql)
        if not names:
            raise CommandError("no migrations in the dump")
        head = json.dumps({"postgres": connection.pg_version,
                           "migrations": [".".join(n) for n in names]})
        text = f"{new_install.HEAD}{head}\n{sql}"
        new_install.FILE.parent.mkdir(exist_ok=True)
        new_install.FILE.write_bytes(gzip.compress(text.encode(), 9, mtime=0))
        self.stdout.write(f"{new_install.FILE.name}: {len(names)} migrations, "
                          f"{new_install.FILE.stat().st_size // 1024} KB")

    def _check(self) -> None:
        said = self._migrate(DANBYTE_SLOW_MIGRATE="")
        if new_install.LOADED not in said:
            raise CommandError(f"The ready-made database was not used:\n{said[:600]}")
        slow = comparable(self._dump(settings.DATABASES["default"]["NAME"]))
        fast = comparable(self._dump(self.scratch))
        lines = list(difflib.unified_diff(slow, fast, "one by one", "ready-made", n=1, lineterm=""))
        if lines:
            raise CommandError("The ready-made database is not what the migrations make:\n"
                               + "\n".join(line[:2000] for line in lines[:60]))
        self.stdout.write("The ready-made database is what the migrations make.")
