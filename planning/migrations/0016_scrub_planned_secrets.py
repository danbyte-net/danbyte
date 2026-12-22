"""Remove passwords and keys from stored planned changes and change sets.

A plan is readable by everyone who can see it, so a secret may not be in one.
The filter that keeps them out missed some: a Wi-Fi, IPsec or routing
pre-shared key, an FHRP authentication key, a webhook's extra headers. This
takes them, and every other name the filter drops, out of the rows it let
them into:

* ``PlannedChange.payload``, ``before`` and ``display``, in every state and
  in change sets too. The plan stays usable: applying it leaves the stored key
  alone, and its display says the key has to be typed again.
* the last review of a change set, which repeats the display;
* the change log of both, as "•••" (what audit 0004, 0006 and 0012 did);
* the journal note an applied change left on its object.

Only names and structure are looked at, never what tenant a row is in.
Running it again finds nothing. The names are frozen here on purpose.
"""
from django.db import migrations
from django.db.models import Q

#: Exact write names. No readable field of any type is called one of these.
SECRETS = (
    "additional_headers", "api_key", "api_token", "auth_key", "client_secret",
    "passphrase", "passwd", "password", "ppk", "private_key", "psk", "secret",
    "ssh_private_key", "token", "token_id", "token_secret",
)
LABELS = {
    "additional_headers": "Additional headers", "auth_key": "Authentication key",
    "ppk": "PPK", "psk": "PSK",
}
MASK = "•••"
LEFT_OUT = "Left out, type it again"
#: A change that is done: there is nothing left to type.
HIDDEN = "Hidden"
BATCH = 500


def _label(name):
    return LABELS.get(name) or name.replace("_", " ").capitalize()


def _is_row(row):
    return isinstance(row, dict) and row.get("field") in SECRETS


def _shown(rows):
    """The text each secret row of a display left in a journal note, and what
    goes in its place."""
    out = []
    for row in rows if isinstance(rows, list) else ():
        if not _is_row(row) or row.get("to") in (MASK, LEFT_OUT, HIDDEN):
            continue
        label = row.get("label") or row["field"]
        out.append((
            f"{label}: {row.get('from') or '-'} → {row.get('to') or '-'}",
            f"{label}: {MASK}",
        ))
    return out


def _clean_display(rows, text, **extra):
    """``rows`` with every secret row saying ``text``, or None when clean."""
    if not isinstance(rows, list):
        return None
    out = [
        {**row, "from": "", "to": text, **extra}
        if _is_row(row) and row.get("to") not in (MASK, LEFT_OUT, HIDDEN) else row
        for row in rows
    ]
    return out if out != rows else None


def _clean_plan(pc, done):
    """Take the secrets out of one plan. True when it held any."""
    payload = pc.payload if isinstance(pc.payload, dict) else {}
    before = pc.before if isinstance(pc.before, dict) else {}
    names = [n for n in SECRETS if n in payload or n in before]
    text = HIDDEN if done else LEFT_OUT
    # ``cleaned`` is what the upgrade note looks for.
    marks = {"cleaned": True} if done else {"cleaned": True, "left_out": True}
    display = _clean_display(pc.display, text, **marks)
    if not names and display is None:
        return False
    rows = display if display is not None else list(pc.display or [])
    shown = {row.get("field") for row in rows if isinstance(row, dict)}
    rows += [
        {"field": n, "label": _label(n), "from": "", "to": text, **marks}
        for n in names if payload.get(n) and n not in shown
    ]
    if names:
        pc.payload = {k: v for k, v in payload.items() if k not in SECRETS}
        pc.before = {k: v for k, v in before.items() if k not in SECRETS}
    pc.display = rows
    return True


def _clean_review(review, text):
    """A review's rows repeat each change's display, and name the values of a
    conflict. Changed in place; True when it held any."""
    dirty = False
    rows = review.get("rows") if isinstance(review, dict) else None
    for row in rows if isinstance(rows, list) else ():
        if not isinstance(row, dict):
            continue
        display = _clean_display(row.get("display"), text)
        if display is not None:
            row["display"], dirty = display, True
        for clash in row.get("conflicts") or ():
            if not _is_row(clash):
                continue
            for side in ("was", "live", "yours"):
                if clash.get(side) and clash[side] != MASK:
                    clash[side], dirty = MASK, True
    return dirty


def _mask_values(data):
    """Mask the secrets of a logged payload. True when it held any."""
    dirty = False
    for name in SECRETS if isinstance(data, dict) else ():
        if data.get(name) not in (None, "", MASK):
            data[name], dirty = MASK, True
    return dirty


def _clean_logged(field, value):
    """One field of a snapshot: ``(new value, whether it changed)``."""
    if field in ("payload", "before"):
        return value, _mask_values(value)
    if field == "display":
        rows = _clean_display(value, MASK)
        return (value, False) if rows is None else (rows, True)
    if field == "review":
        return value, _clean_review(value, MASK)
    return value, False


_FIELDS = ("payload", "before", "display", "review")


def _clean_entry(entry):
    dirty = False
    changes = entry.changes if isinstance(entry.changes, dict) else {}
    for field in _FIELDS:
        diff = changes.get(field)
        for side in ("old", "new") if isinstance(diff, dict) else ():
            if side in diff:
                diff[side], hit = _clean_logged(field, diff[side])
                dirty |= hit
        for snapshot in (entry.pre_change, entry.post_change):
            if isinstance(snapshot, dict) and field in snapshot:
                snapshot[field], hit = _clean_logged(field, snapshot[field])
                dirty |= hit
    return dirty


def _in_batches(qs, clean, fields):
    """Run ``clean`` over ``qs`` and save the rows it changed, BATCH at a time.
    ``bulk_update`` leaves ``updated_at`` alone: nobody edited the row."""
    held = []
    for obj in qs.order_by("pk").iterator(chunk_size=BATCH):
        if clean(obj):
            held.append(obj)
        if len(held) >= BATCH:
            qs.model.objects.bulk_update(held, fields)
            held = []
    if held:
        qs.model.objects.bulk_update(held, fields)


def scrub(apps, schema_editor):
    PlannedChange = apps.get_model("planning", "PlannedChange")
    ChangeSet = apps.get_model("planning", "ChangeSet")
    Entry = apps.get_model("audit", "ChangeLogEntry")
    JournalEntry = apps.get_model("audit", "JournalEntry")

    #: (object type, object id) → the texts to take out of its notes. From the
    #: plans and from the log, which still has the ones deleted with a task.
    notes = {}

    def note(object_type, object_id, display):
        texts = _shown(display) if object_type and object_id else ()
        if texts:
            notes.setdefault((object_type, str(object_id)), {}).update(texts)

    merged = set(ChangeSet.objects.filter(state="merged").values_list("pk", flat=True))

    def plan(pc):
        note(pc.object_type, pc.object_id, pc.display)
        return _clean_plan(pc, pc.state == "applied" or pc.change_set_id in merged)

    _in_batches(
        PlannedChange.objects.filter(
            Q(payload__has_any_keys=SECRETS) | Q(before__has_any_keys=SECRETS)
            | Q(display__regex=f'"field": "({"|".join(SECRETS)})"')),
        plan, ["payload", "before", "display"],
    )
    _in_batches(
        ChangeSet.objects.filter(review__isnull=False),
        lambda cs: _clean_review(cs.review, HIDDEN if cs.state == "merged" else LEFT_OUT),
        ["review"],
    )

    def entry(e):
        for snapshot in (e.pre_change, e.post_change):
            if isinstance(snapshot, dict):
                note(snapshot.get("object_type"), snapshot.get("object_id"),
                     snapshot.get("display"))
        return _clean_entry(e)

    _in_batches(
        Entry.objects.filter(
            object_type__in=("planning.plannedchange", "planning.changeset")),
        entry, ["changes", "pre_change", "post_change"],
    )

    for (object_type, object_id), texts in notes.items():
        for j in JournalEntry.objects.filter(object_type=object_type, object_id=object_id):
            text = j.comments
            for shown, hidden in texts.items():
                text = text.replace(shown, hidden)
            if text != j.comments:
                JournalEntry.objects.filter(pk=j.pk).update(comments=text)


class Migration(migrations.Migration):
    dependencies = [
        ("planning", "0015_past_rule_event"),
        ("audit", "0015_changelog_provision_action"),
    ]

    operations = [migrations.RunPython(scrub, migrations.RunPython.noop)]
