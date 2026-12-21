"""Blueprints that include other blueprints (docs/features/blueprints.md#includes).

:func:`blueprints.schema.render` expands an ``include`` entry by asking a
resolver for the child's body. Two resolvers:

* :class:`Live` finds the child now: a blueprint of the tenant, by slug,
  that the caller may view, global or local to the target site (the rule
  catalog lookups follow). Its current body, or a saved version's.
* :class:`Replay` hands back the bodies a deployment stored, so Compare,
  a staged apply and later an upgrade make or read exactly what was
  reviewed, also after the child changed or was deleted. With ``check`` it
  also asks that each child is still there and viewable.

Both record what they handed out (:attr:`used`); the deployment keeps that.
Nothing here trusts an id from a body: a child is named by slug, looked up
in the active tenant only.
"""
from __future__ import annotations

from . import schema
from .models import Blueprint, BlueprintVersion

#: The most parents "Used by" lists, and the most candidates it reads.
MAX_USED_BY = 50
MAX_USED_BY_SCAN = 2000
_USED_BY_CHUNK = 200


class Live:
    """``(slug, version) -> Child`` against the database, as the caller.

    ``site``: the target site, or for a save the blueprint's own site
    (None = a global blueprint). ``any_site`` lets a child local to any site
    through (the editor's check; the save and the deploy are stricter).
    ``lookup`` (the engine's) notes each child read for the conflict token."""

    def __init__(self, request, tenant, *, site=None, any_site=False, lookup=None):
        self.request = request
        self.tenant = tenant
        self.site = site
        self.any_site = any_site
        self.lookup = lookup
        self.used: dict[tuple, dict] = {}
        self._memo: dict = {}

    def find(self, slug: str) -> Blueprint | None:
        from auth_api import rbac

        if self.tenant is None:
            return None
        qs = Blueprint.objects.filter(tenant=self.tenant, slug=slug)
        qs = rbac.restrict_queryset(qs, self.request.user, self.tenant, "blueprint", "view")
        return qs.select_related("owning_site").first()

    def check_site(self, bp: Blueprint) -> None:
        if not bp.owning_site_id or self.any_site:
            return
        if self.site is None:
            raise schema.RenderError(
                f"{bp.slug} is local to {bp.owning_site.name}; a global blueprint "
                "includes only global ones.")
        if bp.owning_site_id != self.site.pk:
            raise schema.RenderError(
                f"{bp.slug} is local to {bp.owning_site.name}; it can't be included "
                f"at {self.site.name}.")

    def __call__(self, slug, version) -> schema.Child:
        # One lookup per (slug, version), however often it is included.
        key = (slug, version)
        if key not in self._memo:
            try:
                self._memo[key] = self._resolve(slug, version)
            except schema.RenderError as exc:
                self._memo[key] = exc
        found = self._memo[key]
        if isinstance(found, schema.RenderError):
            raise schema.RenderError(str(found))
        return found

    def _resolve(self, slug, version) -> schema.Child:
        bp = self.find(slug)
        if bp is None:
            raise schema.RenderError(f"No blueprint {slug} that you can use here.")
        self.check_site(bp)
        if version is None or version == bp.version:
            number, body = bp.version, bp.body
        else:
            kept = BlueprintVersion.objects.filter(blueprint=bp, version=version).first()
            if kept is None:
                raise schema.RenderError(f"{slug} has no v{version}.")
            number, body = kept.version, kept.body
        if self.lookup is not None:
            self.lookup.note(bp)
        self.used[(slug, version)] = {
            "id": str(bp.pk), "slug": slug, "name": bp.name, "requested": version,
            "version": number, "body": body,
        }
        return schema.Child(slug=slug, name=bp.name, version=number, body=body)

    @property
    def stored(self) -> list[dict]:
        return list(self.used.values())


class Replay:
    """``(slug, version) -> Child`` from what a deployment stored.

    With ``check`` (a staged apply) each child must still be the same
    blueprint, viewable and usable at the site, as :class:`Live` asks; its
    stored body is still the one used."""

    def __init__(self, stored, *, check: Live | None = None):
        rows = (stored or {}).get("blueprints") if isinstance(stored, dict) else None
        self.rows = {(r.get("slug"), r.get("requested")): r
                     for r in (rows or []) if isinstance(r, dict)}
        self.check = check
        self.used: dict[tuple, dict] = {}
        self._memo: dict = {}

    def __call__(self, slug, version) -> schema.Child:
        key = (slug, version)
        if key not in self._memo:
            try:
                self._memo[key] = self._resolve(slug, version)
            except schema.RenderError as exc:
                self._memo[key] = exc
        found = self._memo[key]
        if isinstance(found, schema.RenderError):
            raise schema.RenderError(str(found))
        return found

    def _resolve(self, slug, version) -> schema.Child:
        row = self.rows.get((slug, version))
        if row is None:
            raise schema.RenderError(f"{slug} was not part of this deployment.")
        if self.check is not None:
            bp = self.check.find(slug)
            if bp is None or str(bp.pk) != row.get("id"):
                raise schema.RenderError(
                    f"{row.get('name') or slug} was deleted or is no longer yours to use.")
            self.check.check_site(bp)
            if self.check.lookup is not None:
                self.check.lookup.note(bp)
        self.used[(slug, version)] = row
        return schema.Child(slug=slug, name=str(row.get("name") or slug),
                            version=int(row.get("version") or 1), body=str(row.get("body") or ""))

    @property
    def stored(self) -> list[dict]:
        return list(self.used.values())


def record(resolver, steps) -> dict:
    """What a deployment keeps: the bodies used and where each include's
    steps lie (:func:`blueprints.schema.groups`)."""
    used = resolver.stored if resolver is not None else []
    if not used:
        return {}
    return {"blueprints": used, "groups": schema.groups(steps)}


def slugs_in(body: str) -> set[str]:
    """The slugs a body includes by name (a templated slug is left out)."""
    try:
        doc = schema.load(body)
    except schema.BlueprintError:
        return set()
    out = set()
    for entry in doc["objects"]:
        spec = entry.get("include") if isinstance(entry, dict) else None
        slug = spec.get("blueprint") if isinstance(spec, dict) else None
        if isinstance(slug, str) and "{{" not in slug:
            out.add(slug.strip())
    return out


def used_by(blueprint: Blueprint, queryset) -> tuple[list[Blueprint], bool]:
    """``(parents, truncated)``: the blueprints in ``queryset`` that include
    ``blueprint``. The body text narrows the candidates in the database
    (``blueprint: <slug>`` somewhere); each is then read to be sure, in
    chunks, until :data:`MAX_USED_BY` are found or :data:`MAX_USED_BY_SCAN`
    candidates were read (``truncated``)."""
    candidates = (queryset.filter(tenant_id=blueprint.tenant_id,
                                  body__regex=_mention_re(blueprint.slug))
                  .exclude(pk=blueprint.pk).select_related(None)
                  .only("id", "numid", "name", "slug", "version", "body")
                  .order_by("name", "pk"))
    found: list[Blueprint] = []
    seen = 0
    while seen < MAX_USED_BY_SCAN:
        chunk = list(candidates[seen:seen + _USED_BY_CHUNK])
        if not chunk:
            return found, False
        for bp in chunk:
            seen += 1
            if blueprint.slug in slugs_in(bp.body):
                found.append(bp)
                if len(found) >= MAX_USED_BY:
                    return found, candidates[seen:seen + 1].exists()
        if len(chunk) < _USED_BY_CHUNK:
            return found, False
    return found, candidates[seen:seen + 1].exists()


def _mention_re(slug: str) -> str:
    """A PostgreSQL regex for ``blueprint: <slug>`` as YAML may write it:
    plain or quoted, in a flow or block mapping."""
    import re

    return (r"blueprint[\s]*:[\s]*[\"']?" + re.escape(slug).replace("\\-", "-")
            + r"[\"']?[\s]*([,}\n#]|$)")


def group_of(groups: list[dict], position: int) -> dict | None:
    """The innermost include a step position lies in, or None."""
    best = None
    for g in groups or []:
        if not isinstance(g, dict):
            continue
        if g.get("start", 0) <= position <= g.get("end", -1) and (
                best is None or g.get("depth", 0) > best.get("depth", 0)):
            best = g
    return best


def public_groups(stored) -> list[dict]:
    """The include groups without the bodies, for the API."""
    if not isinstance(stored, dict):
        return []
    return [{k: g.get(k) for k in ("path", "as", "slug", "name", "version", "depth")}
            for g in stored.get("groups") or [] if isinstance(g, dict)]
