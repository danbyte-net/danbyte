"""Mounted at /api/background-runs/ from api/api_urls.py."""
from __future__ import annotations

from django.urls import path

from . import runs_api

urlpatterns = [
    path("", runs_api.run_list, name="background-runs"),
    path("<uuid:run_id>/", runs_api.run_detail, name="background-run"),
    path("<uuid:run_id>/cancel/", runs_api.run_cancel, name="background-run-cancel"),
    path("<uuid:run_id>/continue/", runs_api.run_continue, name="background-run-continue"),
    path("<uuid:run_id>/download/", runs_api.run_download, name="background-run-download"),
    path("<uuid:run_id>/failed-rows/", runs_api.run_failed_rows, name="background-run-failed"),
]
