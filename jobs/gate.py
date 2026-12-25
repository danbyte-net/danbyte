"""The job class of every queue (``settings.RQ``).

A job for a tenant that is being deleted (``core.tenant_lock``) is not run: it
would work on rows that are going, and wait for them. Told by the tenant's id
among the job's arguments. A job that names only an object of the tenant
resolves the tenant itself and stops there, or finds the object gone.
"""
from __future__ import annotations

import logging
from uuid import UUID

from rq.job import Job as RqJob

log = logging.getLogger("danbyte.jobs")

SKIPPED = "not run: the tenant is being deleted"


class Job(RqJob):
    def perform(self):
        if _for_closed_tenant(self.args, self.kwargs):
            log.info("%s %s", self.func_name, SKIPPED)
            return SKIPPED
        return super().perform()


def _for_closed_tenant(args, kwargs) -> bool:
    """Not being able to tell is an error, and the job fails."""
    named = {str(v) for v in (*(args or ()), *(kwargs or {}).values())
             if isinstance(v, UUID) or (isinstance(v, str) and len(v) == 36)}
    if not named:
        return False
    from core.tenant_lock import locked_ids

    return any(str(pk) in named for pk in locked_ids())
