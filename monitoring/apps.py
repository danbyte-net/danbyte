import logging

from django.apps import AppConfig


class MonitoringConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "monitoring"
    verbose_name = "Monitoring"

    def ready(self) -> None:
        # Lock down the check engine's target policy for the CENTRAL server: a
        # tenant-defined check target that resolves to loopback/RFC1918 is an
        # SSRF vector here (unlike on an outpost, where internal monitoring is
        # the point). Opt-in via DANBYTE_CHECK_BLOCK_INTERNAL so self-hosted
        # deployments that legitimately monitor their LAN from the central box
        # keep working; the metadata endpoint is refused either way.
        from django.conf import settings

        from danbyte_checks import netguard

        netguard.configure(
            block_internal=getattr(settings, "CHECK_BLOCK_INTERNAL", False),
            allowlist=getattr(settings, "SSRF_ALLOWLIST", None),
        )

        if not settings.TERMINAL_ALLOWED_UNDERSTOOD:
            logging.getLogger(__name__).error(
                "DANBYTE_TERMINAL_ALLOWED is neither True nor False, so the SSH terminal is "
                "turned off. Correct it in .env and restart danbyte-ws and the web server.")

        # One handler per workflow signal for every external monitor; the
        # systems register what they want called (monitoring.external.hooks).
        from .external import hooks as external_hooks

        external_hooks.connect()

        # An alert acknowledged here is acknowledged in PagerDuty too (#245).
        from . import pagerduty_sync

        external_hooks.register_ack_writer(
            external_hooks.ANY, pagerduty_sync.write_back, system=pagerduty_sync.SYSTEM)

        # A deleted record's managed secret leaves the store with it (#509).
        from . import secret_refs

        secret_refs.connect()

        # What happens to a machine's logins reads on the machine's own log.
        from . import login_log

        login_log.connect()

        # A sign-in changed by somebody else locks a person's own logins.
        from . import personal_logins

        personal_logins.connect()
