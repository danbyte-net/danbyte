"""``obj.tags``: taggit's manager, plus the tags a rule set (#616).

Each tag read through an object says in ``automatic`` which rule put it there
(``TaggedItem.automatic``), or None. Such a tag comes and goes with its rule: replacing
or removing an object's tags leaves it, whichever way the write comes in - a form, the
API, an import or a sync that sends the list it knows."""
from __future__ import annotations

from django.db.models import F
from taggit.managers import _TaggableManager


class TagsManager(_TaggableManager):
    def get_queryset(self, extra_filters=None):
        tags = super().get_queryset(extra_filters)
        if (self.instance is None and not extra_filters) or not hasattr(tags, "annotate") \
                or self._cached():
            return tags
        # The same join the filter on the object uses.
        return tags.annotate(automatic=F(f"{self.through.tag_relname()}__automatic"))

    def _cached(self) -> bool:
        return self.prefetch_cache_name in getattr(
            self.instance, "_prefetched_objects_cache", {})

    def _by_rule(self) -> set[str]:
        """Names of the tags a rule set on this object."""
        return set(self.through._default_manager.filter(
            **self._lookup_kwargs(), automatic__isnull=False).values_list(
            "tag__name", flat=True))

    def remove(self, *tags):
        if tags:
            stay = self._by_rule()
            super().remove(*(t for t in tags if str(t) not in stay))

    def clear(self):
        stay = self._by_rule()
        if not stay:
            super().clear()
            return
        self.remove(*set(self.through._default_manager.filter(
            **self._lookup_kwargs()).values_list("tag__name", flat=True)) - stay)
