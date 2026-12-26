"""Monitoring URLs - included under ``/api/monitoring/`` from api.api_urls.

A DefaultRouter for the CRUD viewsets plus function views for per-IP actions.
"""
from __future__ import annotations

from django.urls import path
from rest_framework.routers import DefaultRouter

from .address_rows import addresses_view, board_view
from .explore_views import check_detail_view, explore_view, latency_view
from .history_views import (
    device_timeline_view,
    device_transitions_view,
    ip_latency_view,
    ip_probes_view,
    ip_timeline_view,
    ip_transitions_view,
    prefix_transitions_view,
    timeline_batch_view,
    transitions_view,
)
from .iface_live_api import interfaces_live_view
from .neighbor_api import (
    neighbor_add_view,
    neighbor_ignore_view,
    neighbor_match_view,
    neighbor_view,
    neighbors_view,
    unknown_neighbors_topology_view,
)
from .mac_api import (
    device_mac_refresh_view,
    device_macs_view,
    interface_macs_view,
    mac_refresh_run_view,
    mac_sightings_view,
)
from .maintenance_api import EventImpactViewSet, MaintenanceEventViewSet
from .root_cause_api import (
    root_cause_ack_view,
    root_cause_detail_view,
    root_causes_view,
)
from .sla_api import (
    HolidayCalendarViewSet,
    SlaAgreementViewSet,
    SlaCheckGroupViewSet,
    SlaExclusionViewSet,
    SlaMemberViewSet,
    sla_status_view,
)
from .sla_followup_api import SlaIncidentCauseViewSet, SlaIncidentFollowUpViewSet
from .sla_schedule_api import SlaReportScheduleViewSet
from .sla_template_api import SlaTemplateViewSet
from .snmp_bulk import bulk_mac_refresh_view, bulk_poll_view, bulk_run_view, bulk_sync_view
from .viewsets import (
    AcmeOrderViewSet,
    AlertRuleViewSet,
    PortUtilizationRuleViewSet,
    CertificateAssignmentViewSet,
    CertificateBindingViewSet,
    CertificateRequestViewSet,
    CertificateViewSet,
    ConnectProtocolViewSet,
    DeviceCredentialViewSet,
    SharedCredentialViewSet,
    IssuerViewSet,
    SSHHostKeyViewSet,
    CheckAssignmentViewSet,
    CheckTemplateViewSet,
    MonitoringDenySubnetViewSet,
    MonitoringEngineViewSet,
    MonitoringPolicyViewSet,
    MonitoringProfileViewSet,
    NotificationChannelViewSet,
    NotificationSubscriptionViewSet,
    notifications_me,
    notifications_subscribe,
    notifications_unsubscribe,
    notifications_watch,
    notifications_watch_state,
    notifications_unwatch,
    OutpostReleaseViewSet,
    SilenceViewSet,
    SnmpProfileViewSet,
    SnmpSensorViewSet,
    WatchedEndpointViewSet,
)
from .views import (
    vc_snmp_drift_view,
    vc_snmp_poll_view,
    vc_snmp_sync_view,
    alert_ack_view,
    alerts_view,
    bulk_check_now_view,
    bulk_discover_view,
    device_flapping_clear_view,
    flapping_clear_view,
    flapping_view,
    ip_flapping_clear_view,
    ip_exclude_view,
    ip_reset_availability_view,
    bulk_status_view,
    check_now_view,
    check_run_view,
    checks_list_view,
    device_checks_view,
    device_snmp_drift_view,
    device_snmp_sync_view,
    snmp_drift_list_view,
    snmp_topology_ghosts_view,
    materialize_cable_view,
    device_snmp_poll_view,
    device_oid_walk_view,
    device_sensor_poll_view,
    snmp_interface_link_view,
    device_redfish_view,
    device_redfish_poll_view,
    device_snmp_reconcile_view,
    device_snmp_utilization_view,
    device_snmp_view,
    vm_snmp_view,
    vm_snmp_poll_view,
    vm_snmp_utilization_view,
    discover_run_view,
    snmp_binding_view,
    snmp_profile_options_view,
    snmp_vrf_binding_view,
    ip_checks_view,
    ip_history_view,
    ip_uptime_view,
    prefix_checks_view,
    prefix_discover_view,
    prefix_discovery_view,
    engine_binding_view,
    engine_health_view,
    check_kinds_view,
    engine_kinds_view,
    settings_view,
    stats_view,
    status_labels_view,
)

router = DefaultRouter()
router.register(r"templates", CheckTemplateViewSet, basename="check-template")
router.register(r"assignments", CheckAssignmentViewSet, basename="check-assignment")
router.register(r"profiles", MonitoringProfileViewSet, basename="monitoring-profile")
router.register(r"policies", MonitoringPolicyViewSet, basename="monitoring-policy")
router.register(r"deny-subnets", MonitoringDenySubnetViewSet, basename="monitoring-deny-subnet")
router.register(r"channels", NotificationChannelViewSet, basename="notification-channel")
router.register(
    r"subscriptions", NotificationSubscriptionViewSet,
    basename="notification-subscription",
)
router.register(r"alert-rules", AlertRuleViewSet, basename="alert-rule")
router.register(
    r"port-utilization-rules",
    PortUtilizationRuleViewSet,
    basename="port-utilization-rule",
)
router.register(r"silences", SilenceViewSet, basename="silence")
router.register(r"sla-agreements", SlaAgreementViewSet, basename="sla-agreement")
router.register(r"sla-check-groups", SlaCheckGroupViewSet, basename="sla-check-group")
router.register(r"sla-members", SlaMemberViewSet, basename="sla-member")
router.register(r"sla-exclusions", SlaExclusionViewSet, basename="sla-exclusion")
router.register(r"holiday-calendars", HolidayCalendarViewSet, basename="holiday-calendar")
router.register(r"sla-templates", SlaTemplateViewSet, basename="sla-template")
router.register(
    r"sla-report-schedules", SlaReportScheduleViewSet, basename="sla-report-schedule"
)
router.register(r"sla-incident-causes", SlaIncidentCauseViewSet, basename="sla-incident-cause")
router.register(
    r"sla-incident-follow-ups", SlaIncidentFollowUpViewSet, basename="sla-incident-follow-up"
)
router.register(
    r"maintenance-events", MaintenanceEventViewSet, basename="maintenance-event"
)
router.register(
    r"event-impacts", EventImpactViewSet, basename="event-impact"
)
router.register(r"snmp-profiles", SnmpProfileViewSet, basename="snmp-profile")
router.register(r"certificates", CertificateViewSet, basename="certificate")
router.register(
    r"certificate-bindings", CertificateBindingViewSet, basename="certificatebinding"
)
router.register(
    r"certificate-assignments",
    CertificateAssignmentViewSet,
    basename="certificateassignment",
)
router.register(
    r"certificate-requests",
    CertificateRequestViewSet,
    basename="certificaterequest",
)
router.register(r"issuers", IssuerViewSet, basename="issuer")
router.register(r"acme-orders", AcmeOrderViewSet, basename="acmeorder")
router.register(r"ssh-host-keys", SSHHostKeyViewSet, basename="ssh-host-key")
router.register(
    r"device-credentials", DeviceCredentialViewSet, basename="device-credential"
)
router.register(
    r"shared-credentials", SharedCredentialViewSet, basename="shared-credential"
)
router.register(
    r"connect-protocols", ConnectProtocolViewSet, basename="connect-protocol"
)
router.register(r"snmp-sensors", SnmpSensorViewSet, basename="snmp-sensor")
router.register(r"watched-endpoints", WatchedEndpointViewSet, basename="watched-endpoint")
router.register(r"engines", MonitoringEngineViewSet, basename="monitoring-engine")
router.register(r"outpost-releases", OutpostReleaseViewSet, basename="outpost-release")

urlpatterns = [
    # Self-service subscription management (what am I signed up for / opt in-out).
    path("notifications/me/", notifications_me, name="monitoring-notifications-me"),
    path("notifications/subscribe/", notifications_subscribe,
         name="monitoring-notifications-subscribe"),
    path("notifications/unsubscribe/", notifications_unsubscribe,
         name="monitoring-notifications-unsubscribe"),
    # Per-prefix / per-IP "Notify me" shortcut.
    path("notifications/watch-state/", notifications_watch_state,
         name="monitoring-notifications-watch-state"),
    path("notifications/watch/", notifications_watch,
         name="monitoring-notifications-watch"),
    path("notifications/unwatch/", notifications_unwatch,
         name="monitoring-notifications-unwatch"),
    path("engine-binding/<str:scope>/<uuid:object_id>/", engine_binding_view, name="monitoring-engine-binding"),
    path("engine-health/", engine_health_view, name="monitoring-engine-health"),
    path("ips/<uuid:ip_id>/checks/", ip_checks_view, name="monitoring-ip-checks"),
    path("ips/<uuid:ip_id>/history/", ip_history_view, name="monitoring-ip-history"),
    path("ips/<uuid:ip_id>/uptime/", ip_uptime_view, name="monitoring-ip-uptime"),
    path("ips/<uuid:ip_id>/transitions/", ip_transitions_view, name="monitoring-ip-transitions"),
    path("ips/<uuid:ip_id>/timeline/", ip_timeline_view, name="monitoring-ip-timeline"),
    path("ips/<uuid:ip_id>/latency/", ip_latency_view, name="monitoring-ip-latency"),
    path("ips/<uuid:ip_id>/probes/", ip_probes_view, name="monitoring-ip-probes"),
    path("ips/<uuid:ip_id>/check-now/", check_now_view, name="monitoring-check-now"),
    path("prefixes/<uuid:prefix_id>/checks/", prefix_checks_view, name="monitoring-prefix-checks"),
    path("prefixes/<uuid:prefix_id>/transitions/", prefix_transitions_view, name="monitoring-prefix-transitions"),
    path("devices/<uuid:device_id>/checks/", device_checks_view, name="monitoring-device-checks"),
    path("devices/<uuid:device_id>/transitions/", device_transitions_view, name="monitoring-device-transitions"),
    path("devices/<uuid:device_id>/timeline/", device_timeline_view, name="monitoring-device-timeline"),
    path("devices/<uuid:device_id>/snmp/", device_snmp_view, name="monitoring-device-snmp"),
    path("devices/<uuid:device_id>/snmp/utilization/", device_snmp_utilization_view, name="monitoring-device-snmp-util"),
    path("devices/<uuid:device_id>/snmp/drift/", device_snmp_drift_view, name="monitoring-device-snmp-drift"),
    path("devices/<uuid:device_id>/snmp/reconcile/", device_snmp_reconcile_view, name="monitoring-device-snmp-reconcile"),
    path("devices/<uuid:device_id>/snmp/sync/", device_snmp_sync_view, name="monitoring-device-snmp-sync"),
    path("devices/<uuid:device_id>/snmp-poll/", device_snmp_poll_view, name="monitoring-device-snmp-poll"),
    # MAC tracking (#284).
    path("devices/<uuid:device_id>/macs/", device_macs_view, name="monitoring-device-macs"),
    path("devices/<uuid:device_id>/mac-refresh/", device_mac_refresh_view,
         name="monitoring-device-mac-refresh"),
    # Live traffic from the stored SNMP samples (site map Utilization).
    path("interfaces/live/", interfaces_live_view, name="monitoring-interfaces-live"),
    path("interfaces/<uuid:interface_id>/macs/", interface_macs_view,
         name="monitoring-interface-macs"),
    path("neighbors/", neighbors_view, name="monitoring-neighbors"),
    path("neighbors/ignore/", neighbor_ignore_view, name="monitoring-neighbors-ignore"),
    path("neighbors/<uuid:neighbor_id>/", neighbor_view, name="monitoring-neighbor"),
    path("neighbors/<uuid:neighbor_id>/match/", neighbor_match_view,
         name="monitoring-neighbor-match"),
    path("neighbors/<uuid:neighbor_id>/add/", neighbor_add_view,
         name="monitoring-neighbor-add"),
    path("topology/unknown-neighbors/", unknown_neighbors_topology_view,
         name="monitoring-topology-unknown-neighbors"),
    path("mac-sightings/", mac_sightings_view, name="monitoring-mac-sightings"),
    path("mac-refresh/<str:run_id>/", mac_refresh_run_view, name="monitoring-mac-refresh-run"),
    path("virtual-chassis/<uuid:vc_id>/snmp-poll/", vc_snmp_poll_view, name="monitoring-vc-snmp-poll"),
    path("virtual-chassis/<uuid:vc_id>/snmp/drift/", vc_snmp_drift_view, name="monitoring-vc-snmp-drift"),
    path("virtual-chassis/<uuid:vc_id>/snmp/sync/", vc_snmp_sync_view, name="monitoring-vc-snmp-sync"),
    path("virtual-machines/<uuid:vm_id>/snmp/", vm_snmp_view, name="monitoring-vm-snmp"),
    path("virtual-machines/<uuid:vm_id>/snmp/utilization/", vm_snmp_utilization_view, name="monitoring-vm-snmp-util"),
    path("virtual-machines/<uuid:vm_id>/snmp-poll/", vm_snmp_poll_view, name="monitoring-vm-snmp-poll"),
    path("devices/<uuid:device_id>/sensor-poll/", device_sensor_poll_view, name="monitoring-device-sensor-poll"),
    path("devices/<uuid:device_id>/oid-walk/", device_oid_walk_view, name="monitoring-device-oid-walk"),
    path("devices/<uuid:device_id>/snmp/link-interface/", snmp_interface_link_view, name="monitoring-snmp-link-interface"),
    path("devices/<uuid:device_id>/redfish/", device_redfish_view, name="monitoring-device-redfish"),
    path("devices/<uuid:device_id>/redfish-poll/", device_redfish_poll_view, name="monitoring-device-redfish-poll"),
    path("snmp-drift/", snmp_drift_list_view, name="monitoring-snmp-drift-list"),
    # Bulk Poll / Refresh MACs / Sync from the SNMP drift page (#419).
    path("snmp-drift/bulk-poll/", bulk_poll_view, name="monitoring-snmp-bulk-poll"),
    path("snmp-drift/bulk-mac-refresh/", bulk_mac_refresh_view,
         name="monitoring-snmp-bulk-mac-refresh"),
    path("snmp-drift/bulk-sync/", bulk_sync_view, name="monitoring-snmp-bulk-sync"),
    path("snmp-drift/bulk-runs/<str:run_id>/", bulk_run_view, name="monitoring-snmp-bulk-run"),
    path("topology/ghosts/", snmp_topology_ghosts_view, name="monitoring-topology-ghosts"),
    path("topology/materialize-cable/", materialize_cable_view, name="monitoring-materialize-cable"),
    path("snmp-profile-options/", snmp_profile_options_view, name="monitoring-snmp-profile-options"),
    path("snmp-binding/<str:scope>/<uuid:object_id>/", snmp_binding_view, name="monitoring-snmp-binding"),
    path("snmp-vrf-binding/<str:scope>/<uuid:object_id>/", snmp_vrf_binding_view, name="monitoring-snmp-vrf-binding"),
    path("prefixes/<uuid:prefix_id>/discovery/", prefix_discovery_view,
         name="monitoring-prefix-discovery"),
    path("prefixes/<uuid:prefix_id>/discover/", prefix_discover_view, name="monitoring-prefix-discover"),
    path("discover-runs/<str:run_id>/", discover_run_view, name="monitoring-discover-run"),
    path("check-runs/<str:run_id>/", check_run_view, name="monitoring-check-run"),
    path("status/", bulk_status_view, name="monitoring-bulk-status"),
    path("addresses/", addresses_view, name="monitoring-addresses"),
    path("addresses/board/", board_view, name="monitoring-addresses-board"),
    path("checks/", checks_list_view, name="monitoring-checks-list"),
    path("checks/<uuid:state_id>/", check_detail_view, name="monitoring-check-detail"),
    path("explore/", explore_view, name="monitoring-explore"),
    path("latency/", latency_view, name="monitoring-latency"),
    path("sla-status/", sla_status_view, name="monitoring-sla-status"),
    path("transitions/", transitions_view, name="monitoring-transitions"),
    path("timeline/", timeline_batch_view, name="monitoring-timeline-batch"),
    path("flapping/", flapping_view, name="monitoring-flapping"),
    path("flapping/clear/", flapping_clear_view, name="monitoring-flapping-clear"),
    path("ips/<uuid:ip_id>/flapping/clear/", ip_flapping_clear_view,
         name="monitoring-ip-flapping-clear"),
    path("ips/<uuid:ip_id>/exclude/", ip_exclude_view, name="monitoring-ip-exclude"),
    path("ips/<uuid:ip_id>/reset-availability/", ip_reset_availability_view,
         name="monitoring-ip-reset-availability"),
    path("devices/<uuid:device_id>/flapping/clear/", device_flapping_clear_view,
         name="monitoring-device-flapping-clear"),
    path("alerts/", alerts_view, name="monitoring-alerts"),
    path("alerts/<uuid:alert_id>/ack/", alert_ack_view, name="monitoring-alert-ack"),
    path("root-causes/", root_causes_view, name="monitoring-root-causes"),
    path("root-causes/<uuid:incident_id>/", root_cause_detail_view,
         name="monitoring-root-cause"),
    path("root-causes/<uuid:incident_id>/ack/", root_cause_ack_view,
         name="monitoring-root-cause-ack"),
    path("bulk-check-now/", bulk_check_now_view, name="monitoring-bulk-check-now"),
    path("bulk-discover/", bulk_discover_view, name="monitoring-bulk-discover"),
    path("settings/", settings_view, name="monitoring-settings"),
    path("stats/", stats_view, name="monitoring-stats"),
    path("check-kinds/", check_kinds_view, name="monitoring-check-kinds"),
    path("engine-kinds/", engine_kinds_view, name="monitoring-engine-kinds"),
    path("status-labels/", status_labels_view, name="monitoring-status-labels"),
    *router.urls,
]
