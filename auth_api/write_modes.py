"""What somebody who is not a person may write: nothing, proposals, or live.

An API token, a script and an assistant each have a mode:

* ``read``: every write is refused;
* ``propose``: every write goes into a change set for a person to review and
  merge (:mod:`planning.proposing`);
* ``full``: writes are live, like its owner's.

The tenant sets the highest mode for each of the three, and that wins over the
single setting. A signed-in person is not limited by any of this.
"""
from __future__ import annotations

READ, PROPOSE, FULL = "read", "propose", "full"
#: Least first.
MODES = (READ, PROPOSE, FULL)
CHOICES = [(FULL, "Write live"), (PROPOSE, "Propose only"), (READ, "Read only")]

#: Who the tenant's highest mode is for, and the column that holds it.
CAPS = {
    "token": "max_token_mode",
    "script": "max_script_mode",
    "agent": "max_agent_mode",
}

#: Set on a request by :mod:`planning.proposing` once it has decided about it,
#: to the token it decided for. A write by a propose-only token without it is
#: refused where the token is read, whatever view it was sent to.
DECIDED = "_danbyte_proposing"

PROPOSE_ONLY = ("This API token can only propose changes, and this can't be proposed. "
                "Nothing was saved.")


def lowest(*modes) -> str:
    """The most limited of ``modes``. One nobody knows counts as ``read``."""
    return min((m if m in MODES else READ for m in modes), key=MODES.index)


def cap(tenant_id, kind: str) -> str:
    """The highest mode the tenant allows ``kind`` (a key of :data:`CAPS`)."""
    from core.models import TenantSettings

    column = CAPS[kind]
    row = TenantSettings.objects.filter(tenant_id=tenant_id).values_list(column, flat=True).first()
    return FULL if row is None else lowest(row)
