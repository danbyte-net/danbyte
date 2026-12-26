"""An undo, and merging again after it, are rounds of the set they belong to:
every one points at that set, says which way it goes, and is named after it.
Chains made before, "Undo Undo wewe", are brought into that shape."""
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def into_rounds(apps, schema_editor):
    ChangeSet = apps.get_model("planning", "ChangeSet")
    Event = apps.get_model("planning", "ChangeSetEvent")
    rounds = {r.pk: r for r in ChangeSet.objects.filter(undoes__isnull=False)}
    last = {}
    for r in rounds.values():
        depth, at = 1, r.undoes_id
        while at in rounds:
            depth, at = depth + 1, rounds[at].undoes_id
        origin = ChangeSet.objects.get(pk=at)
        r.origin_id, r.redo = at, depth % 2 == 0
        r.name = f"Merge {origin.name[:108]} again" if r.redo else f"Undo {origin.name}"[:120]
        ChangeSet.objects.filter(pk=r.pk).update(
            origin_id=at, redo=r.redo, name=r.name)
        if r.state == "merged" and (at not in last or last[at].merged_at < r.merged_at):
            last[at] = r
    for at, r in last.items():
        if not r.redo:
            ChangeSet.objects.filter(pk=at).update(
                undone_at=r.merged_at, undone_by_id=r.merged_by_id)
    # Read off the rounds from here on.
    Event.objects.filter(kind="undone").delete()


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("planning", "0017_undo_merge"),
    ]

    operations = [
        migrations.AddField(
            model_name="changeset",
            name="origin",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                related_name="rounds", to="planning.changeset"),
        ),
        migrations.AddField(
            model_name="changeset",
            name="redo",
            field=models.BooleanField(db_default=False, default=False),
        ),
        migrations.AddField(
            model_name="changeset",
            name="undone_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="changeset",
            name="undone_by",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                related_name="+", to=settings.AUTH_USER_MODEL),
        ),
        migrations.RunPython(into_rounds, migrations.RunPython.noop),
    ]
