"""Deliveries API URLs - mounted under /api/deliveries/ by api/api_urls.py."""
from __future__ import annotations

from django.urls import path
from rest_framework.routers import SimpleRouter

from .api import DeliveryViewSet, site_contacts

router = SimpleRouter()
router.register(r"", DeliveryViewSet, basename="delivery")

urlpatterns = [
    path("contacts/<uuid:site_id>/", site_contacts, name="delivery-site-contacts"),
    *router.urls,
]
