"""RBAC resolution engine - turns a user's ObjectPermissions into effective
actions + queryset constraints, scoped to the active tenant.

Grants only: a user's effective actions for an object type are
the union across every enabled permission assigned to them or one of their
groups that applies in the active tenant. ``constraints`` then limit which rows
- multiple applicable permissions OR together. Superusers bypass everything.
"""
from __future__ import annotations

import contextlib
import contextvars
import logging

from django.core.exceptions import FieldError
from django.db.models import Q

from .limits import WRONG, readable

log = logging.getLogger(__name__)


#: Types with no site of their own whose locality is every one of their ends
#: (``api.cable_scope``): a grant limited to sites reaches a row only when
#: every end is inside its sites. The helpers below hand them there.
ENDS_SCOPED = frozenset({"cable"})


def _is_super(user) -> bool:
    return bool(getattr(user, "is_authenticated", False) and user.is_superuser)


# Per-request memo for applicable_permissions(). Set by RequestCacheMiddleware
# for the duration of one HTTP request only: background jobs, management
# commands and WebSocket consumers (which keep one user object for the life of
# the socket) never see a cache, so a revoked grant can't linger there.
_request_cache: contextvars.ContextVar = contextvars.ContextVar(
    "rbac_request_cache", default=None
)


class RequestCacheMiddleware:
    """Scope the RBAC permission memo to a single request."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = _request_cache.set({})
        try:
            return self.get_response(request)
        finally:
            _request_cache.reset(token)


@contextlib.contextmanager
def short_memo():
    """The per-request memo for a short stretch of a background job - one
    batch of an import. A job must open a new one often: what a user may do
    is read once inside the block."""
    token = _request_cache.set({})
    try:
        yield
    finally:
        _request_cache.reset(token)


def invalidate_request_cache(*args, **kwargs):
    """Drop the memo when a grant or group membership changes mid-request."""
    cache = _request_cache.get()
    if cache is not None:
        cache.clear()


def request_memo() -> dict | None:
    """This request's memo, or None outside one. Besides the grants keyed
    ``(user pk, tenant pk)`` it holds the site-separation flags under
    ``"separation"`` (``core.effective_settings.separation_enabled``)."""
    return _request_cache.get()


def applicable_permissions(user, tenant):
    """Enabled ObjectPermissions that apply to ``user`` in ``tenant``.

    A permission applies if assigned to the user directly or via one of their
    groups, and either it's tenant-unscoped or the active tenant is in its set.
    """
    from .models import ObjectPermission

    if not getattr(user, "is_authenticated", False):
        return ObjectPermission.objects.none()
    # has_action/row_filter/effective_actions each call this; without the memo
    # one /api/me/ of a site-scoped user ran this query and its two prefetches
    # 53 times.
    cache = _request_cache.get()
    key = (user.pk, tenant.pk if tenant is not None else None)
    if cache is not None and key in cache:
        return list(cache[key])
    out = _applying_in(_user_permissions(user), tenant)
    if cache is not None:
        cache[key] = tuple(out)
    return out


def _user_permissions(user) -> list:
    """Every enabled ObjectPermission assigned to ``user`` or a group of
    theirs, with its tenant and site scope prefetched."""
    return list(held_by(user).prefetch_related("tenants", "sites"))


def held_by(user):
    """The enabled grants that reach ``user``, themselves or a group of theirs.
    By subqueries on the two link tables: joined, every person and every group
    on a grant multiplies its rows, on every request (#613)."""
    from django.contrib.auth import get_user_model

    from .models import ObjectPermission

    direct = ObjectPermission.users.through.objects.filter(user_id=user.pk)
    by_group = ObjectPermission.groups.through.objects.filter(
        group_id__in=get_user_model().groups.through.objects.filter(
            user_id=user.pk).values("group_id"))
    return ObjectPermission.objects.filter(enabled=True).filter(
        Q(pk__in=direct.values("objectpermission_id"))
        | Q(pk__in=by_group.values("objectpermission_id")))


def _applying_in(perms, tenant) -> list:
    """The ``perms`` that apply in ``tenant``: unscoped, or naming it."""
    out = []
    for perm in perms:
        scoped = perm.tenants.all()
        if scoped and (tenant is None or tenant.pk not in {t.pk for t in scoped}):
            continue
        out.append(perm)
    return out


def prime_permissions(user, tenants) -> None:
    """Memoise :func:`applicable_permissions` for each of ``tenants`` from one
    read of the user's grants, so a page that checks access per tenant (the
    Tenants list's counts) costs the same for one tenant as for ten. A no-op
    outside a request."""
    cache = _request_cache.get()
    if cache is None or not getattr(user, "is_authenticated", False):
        return
    perms = None
    for tenant in tenants:
        key = (user.pk, tenant.pk if tenant is not None else None)
        if key in cache:
            continue
        if perms is None:
            perms = _user_permissions(user)
        cache[key] = tuple(_applying_in(perms, tenant))


def _reaches(perm, slug: str, action: str) -> bool:
    """Whether ``perm``'s scope lets it grant ``action`` on ``slug`` at all.

    A site limit is what keeps its holder to those sites, so it never writes
    the types in SITE_LIMIT_READ_ONLY - otherwise a one-site grant on ``*``
    would rename or delete the tenant itself, cascading through every other
    site. A tenant limit likewise never writes organisation-wide types.
    """
    if action == "view":
        return True
    from .object_types import NAMED_ONLY_VERBS
    from .site_paths import ORG_WIDE_WRITES, SITE_LIMIT_READ_ONLY

    if action in NAMED_ONLY_VERBS and slug not in (perm.object_types or []):
        return False

    if slug in SITE_LIMIT_READ_ONLY and perm.sites.all():
        return False
    if action in ORG_WIDE_WRITES.get(slug, ()) and perm.tenants.all():
        return False
    return True


def effective_actions(user, tenant) -> dict[str, set[str]]:
    """``{object_type_slug: {actions}}`` granted to the user in this tenant.

    ``object_types`` may contain the wildcard ``"*"``: every registered type
    except the access types (users, groups, permissions - see
    ``object_types.ACCESS_TYPES``), which a grant reaches only by naming them.
    The built-in groups use it so new object types are covered automatically;
    the Administrator grant names the access types as well.
    """
    from .object_types import ACTIONS, NAMED_ONLY_VERBS, WILDCARD_EXCLUDED, registry_payload

    all_slugs = [e["slug"] for e in registry_payload()]
    if _is_super(user):
        return {slug: set(ACTIONS) for slug in all_slugs}
    known = set(all_slugs)
    wildcard_slugs = [s for s in all_slugs if s not in WILDCARD_EXCLUDED]
    out: dict[str, set[str]] = {}
    for perm in applicable_permissions(user, tenant):
        acts = {a for a in (perm.actions or []) if a in ACTIONS}
        types = perm.object_types or []
        slugs = {t for t in types if t in known}
        if "*" in types:
            slugs.update(wildcard_slugs)
        limited = bool(perm.sites.all() or perm.tenants.all() or acts & NAMED_ONLY_VERBS)
        for slug in slugs:
            if limited:
                granted = {a for a in acts if _reaches(perm, slug, a)}
            else:
                granted = acts
            if granted:
                out.setdefault(slug, set()).update(granted)
    return out


def has_action(user, tenant, slug: str, action: str) -> bool:
    if _is_super(user):
        return True
    return action in effective_actions(user, tenant).get(slug, set())


def has_unscoped_action(user, tenant, slug: str, action: str) -> bool:
    """Whether a grant of ``(slug, action)`` reaches the user without a site
    limit - for tenant-wide settings a site-limited editor must not change,
    whether or not ``slug`` itself is scoped by site."""
    if _is_super(user):
        return True
    return any(not perm.sites.all() for perm in _granting_perms(user, tenant, slug, action))


def limits_of(constraints) -> list[dict] | None:
    """The row limits stored on a permission: None without any, else the dicts of
    which a row matches one. A value that can't be read gives ``[]``: it matches
    no row, so a limit written wrong never opens more than was meant."""
    if constraints in (None, "", {}, []):
        return None
    if isinstance(constraints, dict):
        constraints = [constraints]
    if not isinstance(constraints, list):
        return []
    return [d for d in constraints if isinstance(d, dict) and readable(d)]


def constraints_for(user, tenant, slug: str, action: str):
    """Constraint dicts for (slug, action), or ``None`` if not granted at all.

    Returns:
      * ``None``  - the action isn't granted → deny.
      * ``[]``    - granted with no constraints → all rows.
      * ``[{…}]`` - granted; rows matching ANY dict (OR).
    """
    if _is_super(user):
        return []
    from .object_types import grant_covers

    granted = False
    dicts: list[dict] = []
    for perm in applicable_permissions(user, tenant):
        if not grant_covers(perm.object_types, slug):
            continue
        if action not in (perm.actions or []):
            continue
        if not _reaches(perm, slug, action):
            continue
        limits = limits_of(perm.constraints)
        if limits is None:
            return []  # an unconstrained grant wins → all rows
        if limits:
            granted = True
            dicts.extend(limits)
    if not granted:
        return None
    return dicts


def _granting_perms(user, tenant, slug: str, action: str):
    """Applicable permissions that grant ``(slug, action)``."""
    from .object_types import grant_covers

    out = []
    for perm in applicable_permissions(user, tenant):
        if not grant_covers(perm.object_types, slug):
            continue
        if action not in (perm.actions or []):
            continue
        if not _reaches(perm, slug, action):
            continue
        out.append(perm)
    return out


def _perm_q(perm, site_path, action="view") -> Q:
    """Row filter for one granting permission: its ``constraints`` (OR of dicts)
    AND'd with its ``sites`` scope. An empty ``Q()`` means "all rows" (the
    permission is both unconstrained and unscoped).

    NULL-site rule: site FKs are nullable on several scoped types (VLAN,
    Prefix, IPAddress) where NULL means "shared / not tied to one site". A
    site-scoped grant can *view* those shared rows - they're context everyone
    needs - but can never write them (add/change/delete stay strictly
    ``site __in`` scope; shared rows are HQ's to manage). Skipped for the
    ``site`` slug itself, whose path is ``id`` and never NULL.
    """
    limits = limits_of(perm.constraints)
    q = Q() if limits != [] else Q(pk__in=[])
    for d in limits or ():
        q |= Q(**d)
    # Site scope: only narrows types that have a site path; others ignore it.
    if site_path:
        from .site_paths import site_in_q, site_null_q

        site_ids = [s.pk for s in perm.sites.all()]
        if site_ids:
            scope_q = site_in_q(site_path, site_ids)
            if action == "view" and site_path != "id":
                scope_q |= site_null_q(site_path)
            q = q & scope_q
    return q


def _q_fits(model, q) -> bool:
    """Does this row filter compile for ``model``? One ObjectPermission may
    span several object types, so a constraint written for a sibling type
    (``site_id`` on a device+site grant) can reach a model it doesn't fit.
    That must neither 500 the check nor open rows - the caller skips the
    grant (fail closed). ``filter()`` resolves field names synchronously, so
    this never touches the database."""
    if model is None:
        return True
    try:
        model._default_manager.filter(q)
        return True
    except WRONG:
        return False


def _hidden_people_q(user, tenant, slug: str):
    """A contact linked to an account *is* that person, name and address: its
    rows are kept to the people ``user`` may see (auth_api.people_scope), in
    lists, search, exports and pickers alike. None: nothing to cut."""
    if slug != "contact":
        return None
    from .people_scope import for_viewer

    people = for_viewer(user, tenant)
    return None if people.everyone else people.contacts()


def restrict_queryset(qs, user, tenant, slug: str, action: str):
    """Filter ``qs`` to the rows the user may act on. Tenant scoping is applied
    separately (by the viewset); this adds, per granting permission, its row
    ``constraints`` AND its ``sites`` scope - OR'd across permissions. A single
    unconstrained + unscoped grant opens every row."""
    if _is_super(user):
        return qs
    if slug in ENDS_SCOPED:
        from api.cable_scope import restrict_cables

        return restrict_cables(qs, user, tenant, action)
    hidden = _hidden_people_q(user, tenant, slug)
    if hidden is not None:
        qs = qs.filter(hidden)
    perms = _granting_perms(user, tenant, slug, action)
    if not perms:
        return qs.none()  # not granted at all
    from .site_paths import site_path_for

    site_path = site_path_for(slug, tenant)
    big_q = Q()
    matched = False
    for perm in perms:
        pq = _perm_q(perm, site_path, action)
        if not pq:
            return qs  # an unconstrained, unscoped grant opens everything
        # Skip (only) the grants whose constraints don't fit this model - a
        # device-shaped constraint on a device+site grant must not take the
        # user's good site grant down with it (#125).
        if not _q_fits(qs.model, pq):
            log.warning(
                "RBAC: constraint does not fit %s - permission %s skipped",
                slug, perm.pk,
            )
            continue
        big_q |= pq
        matched = True
    if not matched:
        return qs.none()
    try:
        return qs.filter(big_q)
    except FieldError:
        # A malformed constraint/site path shouldn't leak data - deny.
        log.warning("RBAC: bad constraint/site on %s/%s", slug, action)
        return qs.none()


def row_filter(user, tenant, slug: str, action: str):
    """Per-object access decision for ``(slug, action)``, cacheable per request.

    Returns ``None`` (not granted → deny), ``True`` (all rows → allow), or a
    ``Q`` to test a single row against. Site- *and* constraint-aware - the
    per-object companion to :func:`restrict_queryset`, so the UI Edit/Delete flag
    matches what the queryset (and the write guard) actually enforce.
    """
    if _is_super(user):
        return True
    if slug in ENDS_SCOPED:
        from api.cable_scope import cable_row_q

        return cable_row_q(user, tenant, action)
    perms = _granting_perms(user, tenant, slug, action)
    if not perms:
        return None
    hidden = _hidden_people_q(user, tenant, slug)
    from .site_paths import site_path_for

    site_path = site_path_for(slug, tenant)
    from .object_types import model_for

    model = model_for(slug)
    big_q = Q()
    matched = False
    for perm in perms:
        pq = _perm_q(perm, site_path, action)
        if not pq:
            # An unconstrained, unscoped grant → all rows.
            return True if hidden is None else hidden
        if not _q_fits(model, pq):
            log.warning(
                "RBAC: constraint does not fit %s - permission %s skipped",
                slug, perm.pk,
            )
            continue
        big_q |= pq
        matched = True
    if not matched:
        return None
    return big_q if hidden is None else big_q & hidden


def site_scope(user, tenant, slug: str, action: str):
    """The set of site ids the user is restricted to for ``(slug, action)``.

    * ``None``  - unrestricted (superuser, type has no site, or at least one
                  granting permission is site-unscoped).
    * ``set()`` - not granted at all.
    * ``{ids}`` - every granting permission is site-scoped; the union of sites.
    """
    if _is_super(user):
        return None
    if slug in ENDS_SCOPED:
        return granted_site_ids(user, tenant, slug, action)
    from .site_paths import site_path_for

    if site_path_for(slug, tenant) is None:
        return None
    perms = _granting_perms(user, tenant, slug, action)
    if not perms:
        return set()
    ids: set = set()
    for perm in perms:
        sids = {s.pk for s in perm.sites.all()}
        if not sids:
            return None  # an unscoped grant → any site
        ids |= sids
    return ids


def editable_sites(user, tenant):
    """The set of site ids ``user`` may *edit* (is a local site-editor of).

    Aggregates :func:`site_scope` for the ``change`` action across every
    site-bound object type. Returns:

    * ``None``  - may edit any site (superuser, or an unscoped change grant on
                  some site-bound type).
    * ``set()`` - edits no site (no change grant anywhere).
    * ``{ids}`` - every change grant is site-scoped; the union of those sites.

    Used to gate delegated invites: a site editor may only invite viewers to
    sites in this set.
    """
    if _is_super(user):
        return None
    from .site_paths import site_role_types

    ids: set = set()
    granted = False
    # The types a site role manages: not "site" (scopes itself), not
    # "sitesettings" (the settings-admin surface) and not the integration
    # records - holding one of those must not make someone an infrastructure
    # editor, with the delegation and create-defaulting powers that implies.
    for slug in site_role_types():
        scope = site_scope(user, tenant, slug, "change")
        if scope is None:
            return None  # an unscoped change grant → any site
        if scope:
            granted = True
            ids |= scope
    return ids if granted else set()


class ViewableRows:
    """Which rows of each type ``user`` may view, memoised for one serializer
    or one export (#413). A row that shows another row's name asks here
    before naming it. ``prime`` answers a page's ids in one query per type;
    ``may_view`` falls back to one query for an id that was not primed.
    Built on :func:`row_filter`, so it is the scope the type's own list
    enforces. An unregistered type is never hidden."""

    def __init__(self, user, tenant):
        self.user = user
        self.tenant = tenant
        self._filters: dict = {}
        self._seen: dict[str, dict] = {}

    def _filter(self, slug):
        if slug not in self._filters:
            from .object_types import is_registered

            if _is_super(self.user) or not is_registered(slug):
                self._filters[slug] = True
            else:
                self._filters[slug] = row_filter(self.user, self.tenant, slug, "view")
        return self._filters[slug]

    def sees_every(self, slug: str) -> bool:
        """Whether every row of ``slug`` is visible: nothing to hide."""
        return self._filter(slug) is True

    def prime(self, slug: str, pks) -> None:
        f = self._filter(slug)
        seen = self._seen.setdefault(slug, {})
        todo = {pk for pk in pks if pk is not None and pk not in seen}
        if not todo:
            return
        if f is True or f is None:
            seen.update(dict.fromkeys(todo, f is True))
            return
        from .object_types import model_for

        model = model_for(slug)
        try:
            ok = set(model._default_manager.filter(f, pk__in=todo).values_list("pk", flat=True))
        except FieldError:
            log.warning("RBAC: bad constraint evaluating %s visibility", slug)
            ok = set()
        for pk in todo:
            seen[pk] = pk in ok

    def may_view(self, slug: str, pk) -> bool:
        if pk is None:
            return True
        self.prime(slug, [pk])
        return self._seen[slug][pk]


def object_matches_constraints(obj, cons) -> bool:
    """Whether ``obj`` satisfies a non-empty OR-of-dicts constraint set.

    ``cons`` is the list of dicts returned by :func:`constraints_for` for the
    *constrained* case (caller has already handled ``None`` / ``[]``). One
    indexed ``pk`` lookup; a malformed constraint denies rather than opens.
    """
    q = Q()
    for d in cons:
        q |= Q(**d)
    try:
        return type(obj)._default_manager.filter(pk=obj.pk).filter(q).exists()
    except WRONG:
        log.warning("RBAC: bad constraint evaluating object access: %r", cons)
        return False


def can_act_on(user, tenant, slug: str, action: str, obj) -> bool:
    """Whether ``user`` may perform ``action`` on this *specific* ``obj``.

    Site- *and* constraint-aware - delegates to :func:`row_filter` so it
    enforces the exact same scope as ``restrict_queryset`` (an
    ``ObjectPermission`` narrowed by ``sites`` returns ``False`` for an object
    at another site, not just for a constraint mismatch). Cheap in the common
    cases - superuser, ungranted, and fully-open grants never touch the DB;
    only a scoped grant runs a single ``pk`` lookup.
    """
    if _is_super(user):
        return True
    if slug in ENDS_SCOPED:
        from api.cable_scope import can_act_on_cable

        return can_act_on_cable(user, tenant, action, obj)
    q = row_filter(user, tenant, slug, action)
    if q is None:
        return False  # not granted
    if q is True:
        return True  # granted, no row/site scope
    try:
        return type(obj)._default_manager.filter(q, pk=obj.pk).exists()
    except FieldError:
        # Belt over row_filter's per-grant fit check: never 500, never open.
        log.warning("RBAC: bad constraint evaluating %s access", slug)
        return False


def writable_tenants(user, tenants, action: str, token=None) -> set:
    """The ids of those ``tenants`` on which ``user`` may do ``action``
    (``change``, ``delete``). A tenant is written with the rights the person
    has in it, not with those of the tenant they work in; constraints count.
    A request with an API ``token`` writes only the tenant the token is for.

    Which tenants somebody reaches is not asked here
    (``permissions.user_tenants_listed``)."""
    tenants = list(tenants)
    if token is not None:
        tenants = [t for t in tenants if t.pk == getattr(token, "tenant_id", None)]
    if _is_super(user):
        return {t.pk for t in tenants}
    prime_permissions(user, tenants)
    out, asked = set(), Q(pk__in=[])
    for t in tenants:
        q = row_filter(user, t, "tenant", action)
        if q is True:
            out.add(t.pk)
        elif q is not None:
            asked |= Q(pk=t.pk) & q
    if asked != Q(pk__in=[]):
        from core.models import Tenant

        try:
            out |= set(Tenant.objects.filter(asked).values_list("pk", flat=True))
        except FieldError:
            log.warning("RBAC: bad constraint on tenant/%s", action)
    return out


def can_act_at_site(user, tenant, slug: str, action: str, obj, site_id) -> bool:
    """Whether one grant of ``(slug, action)`` both fits ``obj`` (its row
    constraints) and reaches ``site_id`` (its site limit, or none).

    For a verb whose site is not the object's own - deploying a blueprint, a
    catalog row, *at* a site. :func:`can_act_on` reads a grant's sites
    against the row's own site path, which for a global catalog entry is
    NULL and never writable; here the limit is read against the site the
    action happens at, with separation on or off."""
    if _is_super(user):
        return True
    for perm in _granting_perms(user, tenant, slug, action):
        site_ids = {s.pk for s in perm.sites.all()}
        if site_ids and site_id not in site_ids:
            continue
        cons = limits_of(perm.constraints)
        if cons is None:
            return True
        if cons and object_matches_constraints(obj, cons):
            return True
    return False


def granted_site_ids(user, tenant, slug: str, action: str):
    """The sites the grants of ``(slug, action)`` are limited to, read from
    the grants alone: ``None`` = any site, ``set()`` = not granted."""
    if _is_super(user):
        return None
    perms = _granting_perms(user, tenant, slug, action)
    if not perms:
        return set()
    ids: set = set()
    for perm in perms:
        sids = {s.pk for s in perm.sites.all()}
        if not sids:
            return None
        ids |= sids
    return ids
