from django.apps import AppConfig


class AuthApiConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "auth_api"

    def ready(self):
        from django.contrib.auth import get_user_model
        from django.contrib.auth.signals import user_logged_in

        from .working_site import on_login

        # A new session settles its working site at sign-in (working_site).
        user_logged_in.connect(on_login, dispatch_uid="auth-working-site-at-login")
        from django.db.models.signals import m2m_changed, post_delete, post_save, pre_delete

        from core.effective_settings import forget_separation
        from core.models import DeploymentSettings, TenantSettings

        from .last_seen import connect_signals

        connect_signals()
        # Register the drf-spectacular auth extension for our token scheme.
        from . import schema  # noqa: F401
        from .grant_scope import on_site_delete, on_tenant_delete
        from .models import ObjectPermission
        from .rbac import invalidate_request_cache

        # A grant, its scope or a user's groups changing mid-request must not
        # be answered from the per-request RBAC memo - nor the site-separation
        # flag it keeps, when either settings row changes.
        for sig in (post_save, post_delete):
            sig.connect(invalidate_request_cache, sender=ObjectPermission,
                        dispatch_uid=f"rbac-memo-{sig}")
            for settings_model in (DeploymentSettings, TenantSettings):
                sig.connect(forget_separation, sender=settings_model,
                            dispatch_uid=f"rbac-memo-separation-{settings_model.__name__}-{sig}")
        for through in (ObjectPermission.users.through, ObjectPermission.groups.through,
                        ObjectPermission.tenants.through, ObjectPermission.sites.through,
                        get_user_model().groups.through):
            m2m_changed.connect(invalidate_request_cache, sender=through,
                                dispatch_uid=f"rbac-memo-m2m-{through.__name__}")

        # An empty site or tenant limit means "all": deleting the last one
        # must not widen the grant.
        pre_delete.connect(on_site_delete, sender="api.Site",
                           dispatch_uid="grant-scope-site")
        pre_delete.connect(on_tenant_delete, sender="core.Tenant",
                           dispatch_uid="grant-scope-tenant")
