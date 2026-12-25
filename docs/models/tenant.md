---
icon: lucide/users
---

# Tenants

A tenant is a world of its own: its sites, addresses, devices and settings are never mixed with those of another. A company mostly has one. A service provider has one for each customer.

If you only want to separate the sites of one company, use [Permissions](../features/permissions.md#site-roles-local-it-in-one-click) or [Site separation](../access/site-separation.md).

## Add a tenant {#fields}

1. Open **Organization → Tenants** and add one.
2. Type the name. The short name (**Slug**) is made from it.
3. Pick a color, so that you see at once in which tenant you are.
4. Save, and give people access under [**Admin → Access**](../features/permissions.md#which-tenants).

You need *add* on tenants, without a limit to tenants. Everybody switches between theirs at the top of the menu.

### Who can change or delete one {#rights}

You need *change* or *delete* on tenants **in that tenant**. It doesn't matter which tenant you work in at the moment. If you may delete tenants in one but only read in another, you can't delete the other.

An API token changes and deletes only the tenant it is made for.

### Its picture {#picture}

A superuser can give a tenant a picture, such as a logo: open the tenant, **Edit**, **Picture → Upload**. It takes the place of the letter in the menu, and everybody in the tenant sees it. PNG, JPEG, GIF or WebP, up to 5 MB.

A logo is never cut. One with a see-through background gets a white or a dark one, whichever it reads on.

## Put tenants in groups {#tenant-groups}

With many customers, make groups on the same page, such as *Customers → Large*, and pick the **Tenant group** on the tenant. Deleting a group keeps its tenants. You need *add*, *change* or *delete* on tenant groups.

## Stop using a tenant

Turn off **Active** on its form. It is then hidden, its API tokens and Outposts are refused, and nothing is synced. All its data stays, and turning it on again brings everything back.

## Delete a tenant {#deleting-a-tenant}

!!! danger "Everything in it is deleted for good"
    Prefixes, devices, sites, circuits, results of checks and the change log, and the files: documents, pictures, 3D models and floor plans. Make a [backup](../getting-started/backup-restore.md) first, or turn the tenant off instead.

Danbyte shows how much there is, and asks you to type the name. A small tenant is gone at once. A large one takes some minutes, and you see how far it is. You can close the window: a notification tells you when it is done. To look again, click **Progress** at the tenant in the list.

Until then, the tenant says *Being deleted*:

- Nobody can work in it. Whoever is in it is told so and chooses another tenant.
- Its API tokens, Outposts, checks and syncs stop.
- You can still **Cancel**. Nothing is deleted then, and everybody can go on.

Danbyte deletes all of it or nothing. If it doesn't work, you are told why, the tenant is back as it was, and you can start again. A file that another tenant uses too stays.

## Many at once {#bulk-actions}

Tick tenants to change the group or turn them on or off, or to delete them. Large ones are deleted one after another. If one can't be deleted, the others still are, and Danbyte says why.

**Edit** and **Delete** are off while you have ticked a tenant that you may not change or delete. Point at the button to see which.

How it works inside: [Tenants and VRFs: how it works](../architecture/tenant-vrf.md).
