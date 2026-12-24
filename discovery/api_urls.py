"""Discovery routes (#451 B2), mounted at ``/api/`` beside the vulnerability
routes, ahead of the main router so the per-host paths win over its detail
routes."""
from django.urls import path, re_path
from rest_framework.routers import SimpleRouter

from . import api, findings_api, programs_api, updates_api

router = SimpleRouter()
router.register(r"discovery/profiles", api.InventoryProfileViewSet,
                basename="inventoryprofile")
router.register(r"discovery/runs", api.InventoryRunViewSet, basename="inventoryrun")
router.register(r"windows-updates/(?P<key>[A-Za-z0-9.]+)/hosts",
                updates_api.WindowsUpdateHostsViewSet, basename="windowsupdatehosts")
router.register(r"program-hosts", programs_api.ProgramHostsViewSet, basename="programhosts")

urlpatterns = [
    path("discovery/status/", api.discovery_status, name="discovery-status"),
    path("discovery/deployment/", api.discovery_deployment, name="discovery-deployment"),
    path("discovery/settings/", api.discovery_settings, name="discovery-settings"),
    path("discovery/exempt/", api.discovery_exempt, name="discovery-exempt"),
    path("discovery/outposts/", api.discovery_outposts, name="discovery-outposts"),
    path("discovery/policy-scopes/", api.discovery_policy_scopes,
         name="discovery-policy-scopes"),
    path("discovery/policy-scopes/<uuid:pk>/", api.discovery_policy_scope,
         name="discovery-policy-scope"),
    path("discovery/host-keys/accept/", api.discovery_accept_host_keys,
         name="discovery-accept-host-keys"),
    path("discovery/follow/", api.discovery_follow, name="discovery-follow"),
    path("discovery/services/", findings_api.discovery_services, name="discovery-services"),
    path("discovery/findings/", findings_api.discovery_findings, name="discovery-findings"),
    path("discovery/findings/accept/", findings_api.discovery_findings_accept,
         name="discovery-findings-accept"),
    path("discovery/findings/accepted/", findings_api.discovery_findings_accepted,
         name="discovery-findings-accepted"),
    path("discovery/findings/take-back/", findings_api.discovery_findings_take_back,
         name="discovery-findings-take-back"),
    path("discovery/findings/ignore/", findings_api.discovery_findings_ignore,
         name="discovery-findings-ignore"),
    path("discovery/addresses/<uuid:pk>/device/", findings_api.discovery_address_host,
         {"kind": "device"}, name="discovery-address-device"),
    path("discovery/addresses/<uuid:pk>/virtual-machine/",
         findings_api.discovery_address_host, {"kind": "virtual-machine"},
         name="discovery-address-vm"),
    path("devices/<uuid:pk>/packages/", api.device_packages, name="device-packages"),
    path("virtual-machines/<uuid:pk>/packages/", api.virtual_machine_packages,
         name="virtual-machine-packages"),
    path("devices/<uuid:pk>/updates/", updates_api.device_updates, name="device-updates"),
    path("virtual-machines/<uuid:pk>/updates/", updates_api.virtual_machine_updates,
         name="virtual-machine-updates"),
    path("windows-updates/", updates_api.windows_update_list, name="windows-updates"),
    re_path(r"^windows-updates/(?P<key>[A-Za-z0-9.]+)/$", updates_api.windows_update,
            name="windows-update"),
    *router.urls,
]
