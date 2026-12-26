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

`_get_active_tenant(request)` takes the one in the session if it is active and the user may use it, else the first they have. If that one is being deleted, the answer is a 409, [see below](#deleting-in-the-background). In a job, give the tenant along and check it again: it can have been turned off since.

## Deleting a tenant {#deleting}

Objects have `on_delete=CASCADE` for the tenant, but catalogs such as statuses, roles, VRFs and sites have `PROTECT`, so that no single line can take a customer away. The delete goes through these in order, in one transaction. Where a row protects its parent of the same model, such as a device profile, the lowest level goes first.

Tables with more than 2,000 rows of the tenant are emptied in chunks before that (`CHUNK` in `core/tenant_delete.py`), because Django holds what it deletes in memory. It is still one transaction.

The files that the deleted rows name go after the commit (`core/stored_files.py`), so a delete that fails keeps them. A file that a row of any tenant still names stays, and nothing outside `MEDIA_ROOT` is touched. A file that can't be deleted is written to the log. A model with a new `FileField` is covered without more code. A file that is only named somewhere else, such as in a JSON field, is not.

### In the background {#deleting-in-the-background}

A request is cut off after 60 seconds. Above 10,000 rows (`LARGE` in `core/tenant_delete_run.py`, about four seconds), `DELETE /api/tenants/<id>/` therefore starts a [background run](import-export.md#limits-and-runs) and answers `202` with `run`. Asked again meanwhile, it answers with the same run. `bulk-delete` answers with `deleted`, `runs` and `failed`, with a run for each large tenant.

The run belongs to no tenant (`BackgroundRun.tenant` is empty), because its own goes. Who started it sees it, and administrators of the installation. A token of the tenant that goes can start the run, but gets `401` from then on, because the tenant is closed. Follow the run with a person's session.

**The lock** is `core/tenant_lock.py`. Starting sets `deleting_at` and turns `is_active` off, which closes the tenant for all that leaves out inactive ones: the switcher, API tokens, Outposts, syncs. Added to that:

- `_get_active_tenant` answers `409` with the code `tenant_deleting`. It doesn't take the next tenant, because what somebody is typing would be saved there. Only what is in `_OPEN` works without a tenant.
- `jobs/gate.py` is the job class of all queues. It doesn't run a job that has the tenant's id among its arguments.
- Periodic jobs that go over all tenants use `leave_out()`. They would wait for the rows that the run holds, and the checks of all others with them. Use it in a new one too.

**Rights** are checked again when the job begins: the person, their API token, that they still reach the tenant, and *delete* on tenants in the tenant that goes.

**All or nothing.** If the run fails, is cancelled or loses its worker, PostgreSQL undoes everything. `ended()` opens the tenant again in the transaction that closes the run. An error stops the run at once, and the worker's log has the reason. A run whose worker died starts over by itself, at most three times. Every minute, a tenant that is closed without a run is opened again.

**What comes in meanwhile** is deleted with the rest. The row of the tenant is only locked at the end, for about a second, after PostgreSQL has checked all references. A row that points at something already gone makes the run start over, at most three times.

Measured with 12,500 devices, 300,000 interfaces and 485,000 packages: 81 seconds, 46 of them for checking the references, and 414 MB of memory, of which 206 MB is Danbyte itself.

Tests: `core/tests_tenant_delete_run.py`, and `tests_tenant_delete*` in `api/`.

### Whose rights count {#rights}

Elsewhere the row belongs to the active tenant, so the right is asked there. A tenant is a row that people see from another tenant, so `TenantViewSet` asks `rbac.writable_tenants(user, tenants, action, token)`: the grants that apply in each tenant that is written, with their constraints. The background run asks the same again, and `permissions` on each row gives the page the same answer.

- `asks_per_tenant` lists the actions that ask this way. A new action that writes is not in it, and then also needs the right in the active tenant.
- A request with an API token writes only the token's tenant, a superuser's too. It can still add a tenant when its user may.
- `add` has no tenant to ask in. It takes a grant without a limit to tenants (`ORG_WIDE_WRITES`), which is the same in every tenant.
- After a save the grant must still cover the tenant, as for all other types. Otherwise nothing is saved.
- `bulk-update` saves all or nothing and names the ones refused (`403`). `bulk-delete` puts them in `failed` and deletes the others, or answers `403` when none is allowed.

Tests: `api/tests_tenant_rights.py`.

### Tenant groups

`TenantGroup` belongs to the organization and not to a tenant. It can't be its own parent. A name without Latin letters gets the slug `group`, `group-2` and so on.
