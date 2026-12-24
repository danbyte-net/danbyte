---
icon: lucide/users
---

# Tenants and VRFs: how it works

What keeps the data of tenants apart, and how the same network can exist twice.

## Tenants {#tenant}

`core.Tenant` is the hard border: one for each customer, or one in all for a company. Its parent is `core.Organization`. Every object has `tenant`, and every queryset is limited to it before anything from the request is used. Objects of several tenants are never shown together, so no list has a column for it.

The tenant of a browser is in `request.session["current_tenant_id"]`. An API token has its own.

## VRFs {#vrf}

A VRF (`api.VRF`) is a routing table in a tenant. Two prefixes with the same network in different VRFs are both valid. `NULL` is the global table.

## Ids in a request {#relations-in-api-writes}

An id in a request is never proof that the object belongs to the caller. Every relation that can be written goes through `TenantScopedPrimaryKeyRelatedField` in `api/serializers.py`. With `TenantScopedModelSerializer`, a serializer has it for all its relations.

It only finds rows of the active tenant: directly, through a parent (`_PARENT_TENANT_PATH`, such as an interface through its device), or through a connection (`_TENANT_Q`, for synced scopes and zones). With site separation, somebody limited to sites also only finds rows of those sites and common ones.

Another tenant's id, another site's and one that doesn't exist all give the same 400, so the answer tells nothing. The checks of permissions still run after it.

`api/tests_isolation_relations.py` goes through every serializer and fails when a relation isn't scoped. The few exceptions are in `ALLOWED_UNSCOPED`, each with its reason.

## Networks that exist twice

### Only the prefix has one {#the-prefix-owns-the-routing-context}

The VRF of an address and of a range is copied from its prefix, so that a list can filter on it without a join. Saving an address or range copies it again, and moving a prefix moves all that is in it, in one update. An address therefore can't be in another VRF than its prefix.

A sync works the same way. It looks for a prefix that has the address, and the VRF follows. What can be set is in which VRFs it looks (`api/vrf_placement.py`).
{ #placing-addresses-that-arrive-from-outside }

### Unique, also without a VRF {#the-uniqueness-trick}

```python
UniqueConstraint(
    fields=["tenant", "vrf", "cidr"],
    nulls_distinct=False,          # PostgreSQL 15 or later
    name="uniq_prefix_tenant_vrf_cidr",
)
```

For PostgreSQL, two `NULL` aren't the same. Without `nulls_distinct=False`, the same prefix could be in the global table many times. Addresses have the same rule.

## Finding the tenant of a request {#resolution}

`_get_active_tenant(request)` takes the one in the session if it is active and the user may use it, else the first they have. In a job, give the tenant along and check it again: it can have been turned off since.

## Deleting a tenant {#deleting}

Objects have `on_delete=CASCADE` for the tenant, but catalogs such as statuses, roles, VRFs and sites have `PROTECT`, so that no single line can take a customer away. The delete goes through these in order, in one transaction. Where a row protects its parent of the same model, such as a device profile, the lowest level goes first.

The files that the deleted rows name go after the commit (`core/stored_files.py`), so a delete that fails keeps them. A file that a row of any tenant still names stays, and nothing outside `MEDIA_ROOT` is touched. A file that can't be deleted is written to the log. A model with a new `FileField` is covered without more code. A file that is only named somewhere else, such as in a JSON field, is not.

`TenantGroup` belongs to the organization and not to a tenant. It can't be its own parent. A name without Latin letters gets the slug `group`, `group-2` and so on.
