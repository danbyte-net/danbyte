"""``rqworker-pool`` with a part of the workers kept free for what a person
started and for checks (:mod:`jobs.pool`). Takes django-rq's place under the
same name and arguments, so units, compose files and drop-ins stay as they are."""
from __future__ import annotations

import importlib
import os

from django_rq.jobs import get_job_class
from django_rq.queues import get_queues
from django_rq.utils import reset_db_connections
from django_rq.workers import get_worker_class
from rq.logutils import setup_loghandlers
from rq.serializers import resolve_serializer

from jobs.pool import Pool

_django_rq = importlib.import_module("django_rq.management.commands.rqworker-pool")


class Command(_django_rq.Command):
    help = "Run the background workers; a quarter of them never takes low or discovery."

    def handle(self, *args, **options):
        if options.get("pid"):
            with open(os.path.expanduser(options["pid"]), "w") as f:
                f.write(str(os.getpid()))
        level = {0: "WARNING", 1: "INFO"}.get(options["verbosity"], "DEBUG")
        setup_loghandlers(level)
        job_class = get_job_class(options["job_class"])
        queues = get_queues(*args, job_class=job_class, queue_class=options["queue_class"])
        pool = Pool(
            queues=queues, connection=queues[0].connection, num_workers=options["num_workers"],
            serializer=resolve_serializer(options["serializer"]),
            worker_class=get_worker_class(options.get("worker_class")), job_class=job_class,
        )
        # No open database connection may cross a fork.
        reset_db_connections()
        pool.start(burst=options.get("burst", False), logging_level=level)
