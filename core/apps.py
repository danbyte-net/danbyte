from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "core"

    def ready(self):
        from django.contrib.auth.signals import user_logged_in
        from django.db.models.signals import m2m_changed, post_migrate

        from . import (
            batch_memo,
            db_session,
            json_fields,
            reserved_ids,
            tenant_delete_run,  # noqa: F401 - registers its run
        )
        from .middleware import start_idle_window
        from .models import TaggedItem
        from .tags import forget_prefetched_tags
        from .whats_new import record_after_migrate

        # A model's JSON column takes an object or a list, not either (#643).
        json_fields.install()

        # Ids a change set gave its new objects (core.reserved_ids).
        reserved_ids.connect()
        batch_memo.connect()
        db_session.connect()

        # A new session starts its idle window at sign-in (core.middleware).
        user_logged_in.connect(start_idle_window, dispatch_uid="core-idle-window-at-login")

        # A tag write drops the row's prefetched tag list (core.tags).
        m2m_changed.connect(forget_prefetched_tags, sender=TaggedItem,
                            dispatch_uid="core-tags-forget-prefetched")

        # When each release first ran (What's new): once per release, after
        # every migrate - git, bundle, Docker and manual upgrades all run it.
        post_migrate.connect(record_after_migrate, sender=self,
                             dispatch_uid="core-whats-new-first-run")
