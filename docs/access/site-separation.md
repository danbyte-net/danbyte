---
icon: lucide/building-2
---

# Site separation

For one tenant with many sites, each with its own IT staff. Site separation makes a site almost a tenant of its own for the people who work there, while head office sees and changes everything.

You don't need it to keep local IT to its own site. [Permissions](../features/permissions.md#site-roles-local-it-in-one-click) do that. To show only one site in the lists, use the [working site](working-site.md).

## Turn it on

Under [**Settings → Sites & people → Site separation**](../reference/app-settings.md#people-separation), for all tenants or for one. Turning it off again brings everything back as it was.

It is for people whose rights to change things are all limited to sites. Others notice nothing.

## What it changes {#what-it-changes}

| | Off | On |
|---|---|---|
| Site in a form | Every site can be picked. A wrong one is refused | Only your own. With one site, it is filled in |
| Device types, tags, roles, statuses and other catalogs | The same for all | [Each site can have its own](local-catalogs.md) |
| What you can **see** at other sites | Decided by your permissions | The same |

!!! note "It doesn't hide other sites"
    Give somebody the role **Site viewer**, or tick **Can only see their own sites** for an editor, when they shouldn't see the rest.

What you can't see is never named elsewhere either. A cable or an application flow to another site then says **Hidden**, and numbers only count what you can see. When you change a list that also has rows of another site, such as the ports of an Ethernet segment, those rows stay.

Something without a site, such as a large prefix for the whole company, can be seen by all and changed only by head office.

## New prefixes {#creating-prefixes-your-space-or-a-fresh-one}

A site editor can make a prefix

- inside a prefix that already belongs to the site, or
- anywhere that nothing uses, for example `192.168.50.0/24` for a lab.

A prefix that overlaps the common space or another site's is refused.

## Work between sites {#links-between-sites}

- **A cable to another site:** [propose it](../features/planning/changes.md#links-between-sites). Somebody at the other site, or at head office, accepts.
- **Equipment to another site:** make a [delivery](../features/deliveries.md). To require rights at the other site, turn off **Every site can send to every other site** under [**Settings → Sites & people → Deliveries**](../reference/app-settings.md#people-deliveries).

## Names of colleagues {#names-of-colleagues}

**Users can see the names of**, on the same card, is **Everyone in the tenant** or **Users of the same site**. It works without site separation too.

With the second, people from other sites are **Another user**, without picture or address. These names are always shown:

- people at head office, and yourself,
- people you share a task, a change set or a delivery with,
- contacts of your site.

Administrators, people with rights in the whole tenant, and those with *view* on users see every name.

The change log keeps every name. Danbyte can't hide a name that somebody types in a note, nor in messages to a common channel.

## Which site something belongs to {#which-rows-belong-to-a-site}

Most things have a site of their own. Others follow what they belong to:

| | Follows |
|---|---|
| IP address | Its own site, else its prefix's |
| Service, NAT rule, stack, disk, config, sensor | Its device or VM |
| IP range, DHCP scope, reservation, lease | Its prefix |
| Cable | Both ends. A right limited to sites covers it only when both are there |
| VLAN group | Its site, else its cluster's |
| End of a circuit, tunnel or L2VPN | The device or VM it is on. The circuit itself is for all |
| Power feed, cooling feed | Its panel or source |
| Check, policy, alert rule, silence | What it is for |
| Document, contact, planned change | What it is on |

These have no site, and a right limited to sites can't change them: tenants, export templates, webhooks, model packs, and connections to other systems. A right limited to tenants can't make new tenants.

## Settings of a site

With **Site administrators can change settings of their site** on, a site's editors can give the site its own [mail server](../features/email.md). Alerts about the site then use it.

How it works inside: [Users and permissions: how it works](../architecture/access.md#site-separation).
