from django.db import migrations, models


def from_the_problem(apps, _editor):
    """What was reported before: as its problem says."""
    Problem, Report, Event = (apps.get_model("problems", m) for m in (
        "Problem", "ProblemReport", "ProblemEvent"))
    mine = Problem.objects.filter(pk=models.OuterRef("problem"))
    Report.objects.update(rule=models.Subquery(mine.values("rule")),
                          team_name=models.Subquery(mine.values("team_name")))
    for e in Event.objects.filter(kind="asked", report__isnull=True):
        e.asked_of = list(Report.objects.filter(
            problem=e.problem_id, created_at__lte=e.created_at).values_list("pk", flat=True))
        e.save(update_fields=["asked_of"])


class Migration(migrations.Migration):

    dependencies = [
        ("problems", "0002_who_knows"),
    ]

    operations = [migrations.RunPython(from_the_problem, migrations.RunPython.noop)]
