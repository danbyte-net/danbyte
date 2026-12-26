"""Change set URLs - mounted at /api/change-sets/ by api/api_urls.py."""
from __future__ import annotations

from rest_framework.routers import SimpleRouter

from .approval_api import ApprovalRuleViewSet
from .change_set_api import ChangeSetViewSet

router = SimpleRouter()
# Before the sets, or "rules" would be read as the id of one.
router.register(r"change-sets/rules", ApprovalRuleViewSet, basename="approval-rule")
router.register(r"change-sets", ChangeSetViewSet, basename="change-set")

urlpatterns = router.urls
