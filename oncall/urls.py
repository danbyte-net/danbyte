"""On-call, mounted under ``/api/oncall/``."""
from django.urls import path
from rest_framework.routers import SimpleRouter

from . import alerts_api, api, feed, handover_api, links, open_work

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
    path("deliveries/", alerts_api.deliveries, name="oncall-deliveries"),
    path("alerts/", alerts_api.alerts, name="oncall-alerts"),
    path("work/", open_work.work, name="oncall-work"),
    path("work/alerts/", open_work.work_alerts, name="oncall-work-alerts"),
    path("acknowledge/look/", links.look, name="oncall-link-look"),
    path("acknowledge/", links.acknowledge, name="oncall-link-acknowledge"),
    path("hand-overs/", handover_api.hand_overs, name="oncall-hand-overs"),
    path("hand-overs/<uuid:pk>/", handover_api.withdraw, name="oncall-hand-over-withdraw"),
    path("hand-overs/<uuid:pk>/answer/", handover_api.answer, name="oncall-hand-over-answer"),
    path("hand-overs/<uuid:pk>/back/", handover_api.back, name="oncall-back"),
    path("hand-over-link/look/", links.hand_over_look, name="oncall-hand-over-link-look"),
    path("hand-over-link/", links.hand_over_answer, name="oncall-hand-over-link"),
    path("calendar-link/", feed.own_link, name="oncall-calendar-link"),
    path("calendar.ics", feed.calendar_ics, name="oncall-calendar-ics"),
    *router.urls,
]
