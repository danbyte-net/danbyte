"""Change set URLs - mounted at /api/change-sets/ by api/api_urls.py."""
from __future__ import annotations

from rest_framework.routers import SimpleRouter

from .change_set_api import ChangeSetViewSet

router = SimpleRouter()
router.register(r"change-sets", ChangeSetViewSet, basename="change-set")

urlpatterns = router.urls
