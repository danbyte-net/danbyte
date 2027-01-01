---
icon: lucide/store
---

# Catalogs of one site

With [site separation](site-separation.md) on, a site can have its own device types, tags, roles and so on, beside the common ones. A site then can't change by mistake what all the others use.

It holds for device types, module types, cable types, tray types, manufacturers, platforms, device roles, device profiles, statuses, IP roles, prefix roles, tags, custom fields, VRFs, route targets, zones, label templates, blueprints and on-call teams.

| | **Global** | **Local** |
|---|---|---|
| Who can use it | All sites | One site |
| Who can change it | Head office | The site and head office |
| Who sees it | Everybody | The site and head office |

- What a site editor makes is local to the site.
- **Scope** on the form and in the list shows which it is.
- A local one can't be used at another site. Danbyte refuses it, also in imports and through the API. When you move a device, you are asked for replacements.

Export templates are always global, because a template runs with the rights of whoever uses it. A site could otherwise read others' data through it.

## Change a common one at one site

Open it and press **Make a local copy**. The site uses the copy from then on. For device types, see [Local copies](../dcim/device-catalog.md#local-copies).

## Make a local one common

Head office opens it and promotes it to **Global**. The other way is **Make local**. That is refused while other sites use it, and the dialog lists them.

What was there before this rule keeps working. The form then says *Local to* and the site.
