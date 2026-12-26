"""Blueprint routes, mounted at the top of ``/api/``."""
from rest_framework.routers import SimpleRouter

from .api import BlueprintDeploymentViewSet, BlueprintViewSet

router = SimpleRouter()
router.register(r"blueprints", BlueprintViewSet, basename="blueprint")
router.register(r"blueprint-deployments", BlueprintDeploymentViewSet, basename="blueprint-deployment")

urlpatterns = router.urls
