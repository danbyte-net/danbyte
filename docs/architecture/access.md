---
icon: lucide/shield
---

# Users and permissions: how it works

The code behind [permissions](../features/permissions.md), [sign-in](../features/sign-in.md), [single sign-on](../features/sso.md) and [site separation](../access/site-separation.md). Most of it is in `auth_api/`.

| File | What it does |
|---|---|
| `rbac.py` | Works out what a user may do, and limits querysets |
| `drf.py` | Joins it to the viewsets |
| `site_paths.py` | Which site a row belongs to |
| `people_scope.py` | Whose names a person sees |
| `prove.py` | *Confirm it's you* |
| `sso.py`, `saml.py`, `ldap.py` | Sign-in through others |
| `superuser_guard.py` | Who can give the right to make superusers |
| `site_access.py` | Local IT per site |
| `working_site.py` | The site filter of the lists |

## Permissions

There are only grants, no denials. What a user may do with a type is the union of every enabled permission they hold, directly or through a group, in the active tenant. Superusers bypass it.

- `restrict_queryset()` limits a list to the rows somebody may see. It must run before any filter that uses an id from the request.
- `can_act_on()` checks one object. After a write, the saved object is checked again and rolled back if it is out of bounds. That covers a device that is moved to another site.
- `RBACViewSetMixin` gives both to a viewset. New endpoints are closed by default.
- Extra verbs such as *reveal*, *connect* and *deploy* are never implied by *change*.

**All object types** leaves out users, groups and permissions. Whoever may change those can give themselves any other right, except the one to make superusers (see [below](#superusers)). So a permission has to name them. For the same reason such a permission takes no site limit and no row filter: neither narrows those types, and it would only look safer than it is.

A permission without sites means all sites. So when a site or tenant is deleted, a permission that was limited to only that one is deleted with it, and never becomes wider.

### Superusers {#superusers}

*Grant superuser* lets somebody set the flag without having it. It counts only without a limit to tenants, because superusers reach them all. With it one can change the flag on a superuser's account, but not the password or the address. Otherwise the right to remove a superuser would be the right to become one.

**The verb guards itself** (`superuser_guard.py`). A holder can make themselves a superuser, so only a holder or a superuser can give it. Otherwise a user administrator would take it in two steps. The check is on what a change does, by every way there is:

| Way | What is refused without the verb |
|---|---|
| A permission | Adding the verb, or *Users* to one that has it. New holders. Turning it on. Removing the last tenant |
| A group that gives it | A new member, a new mapping from a directory or provider, or making it a provider's default group |
| An account that has it | A new password, name, mail address or sign-in, less two-factor, a reset link, and turning it on again |
| A directory or provider that signs in superusers, or makes them | A new server, certificate, filter, search base or groups claim |

Taking the right away is always allowed, and a form that leaves it as it was can be saved.

What it doesn't stop: an administrator can still give themselves *trust* on scripts, and a trusted script can write to the database. They can also change the mail server that carries reset links. So give *Administrator* only to people you would trust with that.

**An account that is a superuser, Django staff or has the verb** is signed in by a directory only when it is marked as an LDAP account. Any other account is adopted by its name, as before. Every sign-in through a directory sets the mark. The check runs before the directory is asked.

`bulk_guards.py` refuses what would lock everybody out: your own account, the last superuser, the built-in groups, and the permissions through which you manage users.

### What isn't seen isn't named

A row that somebody may see can point to one they may not. Its name is then left out, everywhere: in the API, exports, search, the change log and in counts. Use the helpers in `api/visible_counts.py` for a number on a catalog object. A new relation needs the same care.

## Sites {#site-separation}

`SITE_PATHS` maps each type to the way to its site, such as `site` or `site|prefix__site`. A permission limited to sites filters on it. When reading, rows without a site are included, because everybody needs the common ones. When writing they aren't.

A new type that is linked to something at a site must be in `SITE_PATHS`, or in `SITE_PATH_EXEMPT` with the reason. `tests_site_paths_registry` checks it. A cable has no path of its own: `api/cable_scope.py` requires every end to be inside, before and after the change.

An IP address follows its prefix when it has no site. The site is copied to an address only if the prefix is set to do so, and an address inside another site's prefix isn't common.

**Site separation** changes only what is offered and filled in, and adds local catalogs. It doesn't change what can be read. That is on purpose: local IT can then look for a fault across sites.

**Local catalogs** have `owning_site`, and `CatalogLocalityMixin` in their viewset. With separation off, the value is kept but not used, so the switch can be turned both ways without a migration. Export templates have none, because they run with the rights of whoever renders them.

### Local IT {#local-it}

`site_access.py` makes ordinary groups and permissions, and remembers which group belongs to which site, whatever it is called later. A group somebody made by hand isn't recognised. It is all or nothing: either all groups are made or none.

### Working site {#working-site}

A filter and no protection. It runs after `restrict_queryset()` and can only hide rows. It leaves out detail pages, writes, and lists that ask about one object, so that a table on a page is never short.

## Names of people {#lists-of-people}

Everything that gives out a person asks `people_scope.py`, for whoever the request, job or mail is for. A hidden person has no id, username or picture. Filtering on one finds nothing, as if they didn't exist, or a filter could be used to test for names.

When a form is saved, `keep_hidden()` keeps the people that the user couldn't see. Lists to pick from use `/api/people/`, never `/api/users/`, which is for administrators.

**Pictures** are decoded and written again as a WebP of 256 pixels, so that nothing else in the file is kept. The number of pixels is read from the header first: at most 40 million, and 5 MB.

A person's is cut to a square. A tenant's is fitted into one (`core/pictures.py`), and `picture_ground` says whether it reads on a light or a dark tile. Its file goes only to people who may use that tenant, and to superusers.

**Last seen** is one value per person, overwritten at most once a minute and only by use of the mouse or keyboard.

## Sign-in

Local, LDAP and single sign-on all end in the same session. There is no JWT. An API token has the rights of its owner, or fewer.

At every sign-in through a directory or provider, the groups are replaced by those that the mapping gives. Only mapped groups count, so a missing one gives nothing. Superuser is the exception: a mapping can grant it but never takes it away, because a provider that leaves out the groups once would otherwise remove every administrator.

A tenant's own provider can only give groups that stay within that tenant. This is checked at each sign-in, since a group can be given more later.

### Single sign-on {#single-sign-on}

**Which account.** An account is bound to the provider's own id for the person: `sub`, or `NameID` for SAML. An e-mail address can change hands, so it is used at most once, for the first link, and only if the provider says it is verified. The first link is refused for an account that has a password, belongs to another provider, has administrator rights or can make superusers. Without this, whoever controls a provider could take over an administrator.

**OIDC** uses `state`, `nonce` and PKCE with S256. The ID token is checked against the provider's keys: issuer, audience, `azp`, nonce and expiry.

**SAML** must start at Danbyte. The assertion must be signed, and issuer, audience, recipient, `InResponseTo` and time are all required. Each request can be answered once. They are kept in the database, because the provider's answer is a POST from another site and arrives without the session cookie.

So the answer alone signs nobody in: any browser could have sent it, and somebody could be signed in to an account that isn't theirs. `sso_acs` checks it and redirects to `/api/auth/sso/<slug>/finish/` with a signed ticket that lasts two minutes. That is a normal GET of our own, so the browser sends the session cookie, and the session must have started that request. It needs no `SameSite=None` cookie, so it also works on plain http.

Metadata is read again every hour, so a new certificate at the provider doesn't stop the sign-in.

The provider's address may be private: an administrator typed it, as with LDAP. It is logged.

**Invites, codes and reset links** only go through a tenant's mail server when the account works in that tenant alone. See [Mail](tenant-settings.md#what-emails-use-which-relay).

## Confirm it's you {#prove-its-you}

A session isn't enough to read a password, since somebody can sit down at an open browser or have a copy of its cookie. Every endpoint that shows a stored secret calls `require_proof()`.

- The proof belongs to one browser session. A token, script, job or the assistant can't have one.
- The authenticator is asked for only in a session that signed in with it. Adding one takes no more than a session, so a stranger could otherwise add their own.
- A sign-in at the provider also sets a cookie. Whoever copied the session can't then start one and let the real person finish it.
- The setting changes only how often it asks. Rights, tokens, host keys and the change log are checked elsewhere.
- Nothing that needs it can wait in a change set.

A token that may read secrets goes through `require_reader()`. Without that switch it can't have one sent to a new place either. If a token changes a device's address, the accepted host key no longer counts, and no SSH login is sent until somebody accepts the new one.
