"""Reported problems, mounted under ``/api/problems/``."""
from django.urls import path
from rest_framework.routers import SimpleRouter

from . import api, rules_api

router = SimpleRouter()
router.register(r"rules", rules_api.RuleViewSet, basename="problem-rule")
router.register(r"", api.ProblemViewSet, basename="problem")

urlpatterns = [
    path("access/", api.my_access, name="problems-access"),
    path("for/", api.for_object, name="problems-for"),
    path("open/", api.open_objects, name="problems-open"),
    path("before/", api.problems_before, name="problems-before"),
    path("reports/", api.reports, name="problems-reports"),
    path("settings/", rules_api.settings, name="problems-settings"),
    path("uncovered/", rules_api.uncovered, name="problems-uncovered"),
    path("mine/", api.mine, name="problems-mine"),
    *[path(f"mine/<uuid:pk>/{does}/", api.mine_do, {"does": does}, name=f"problems-mine-{does}")
      for does in ("reply", "works", "reopen")],
    path("<uuid:pk>/join/", api.join, name="problem-join"),
    *router.urls,
]
