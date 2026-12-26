"""On-call, mounted under ``/api/oncall/``."""
from django.urls import path
from rest_framework.routers import SimpleRouter

from . import api

router = SimpleRouter()
router.register(r"teams", api.TeamViewSet, basename="oncall-team")
router.register(r"rotations", api.RotationViewSet, basename="oncall-rotation")
router.register(r"shifts", api.ShiftViewSet, basename="oncall-shift")
router.register(r"absences", api.AbsenceViewSet, basename="oncall-absence")

urlpatterns = [
    path("people/", api.people, name="oncall-people"),
    path("schedule/", api.schedule, name="oncall-schedule"),
    path("gaps/", api.gaps, name="oncall-gaps"),
    path("current/", api.current, name="oncall-current"),
    *router.urls,
]
