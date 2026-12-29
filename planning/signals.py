"""What other apps hear of planning."""
from __future__ import annotations

from django.dispatch import Signal

#: ``change_set`` went live, by ``user``; an undo is a set that goes live too.
#: Sent in the transaction of the merge: what fails in a receiver undoes it.
change_set_merged = Signal()
