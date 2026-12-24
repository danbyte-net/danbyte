---
icon: lucide/users-round
---

# Local IT per site

When each site has its own IT staff, Danbyte can make a group for every site at once. Its members can change everything at their site. You then add the people.

If one team runs everything, you don't need this. Use the groups [Administrator, Operator and Read-only](../features/permissions.md#built-in-roles).
{ #one-it-team }

## Make the groups

1. Open **Sites** and press **Set up local IT**. The [first-time setup](../features/onboarding.md) has the same as a step.
2. Tick the sites, and choose whether local IT can see **All sites** or **Only their own**.
3. Tick **Head office group** if some people should be able to change every site.
4. Look at the list of what will be made, and press **Create groups**.
5. Add people under **Admin → Access → Users**, or [from your directory](#from-ad-or-sso).

![Six sites are ticked. Below is the list of groups that will be made](../assets/admin/local-it.png){ width="420" }

It needs an administrator of the installation who may add groups. When you add a site later, tick **Create a local IT group** on its form.

| Group | What its members can do |
|---|---|
| *Site* IT | Change everything at that site, as a [site editor](../features/permissions.md#site-roles-local-it-in-one-click) |
| Head office | The same at every site, also those added later. Not users, permissions or the sites themselves |

They are ordinary groups. Rename them, change their permissions or delete them as you like. If a name is taken, the tenant's name is added to it.

## People from AD or SSO {#from-ad-or-sso}

1. Open the site and go to its **Access** tab.
2. Under **Directory groups**, press **Add mapping**.
3. Pick the source and the group in Danbyte, and type the group's name in the directory, such as `CN=AD-Site-North-IT,OU=Groups,DC=example,DC=com`.

At each sign-in people get the groups that theirs lead to, and lose the others. A group that isn't in the sign-in gives nothing. A tenant's own directory can only fill groups that stay within that tenant.

## Later

- **Run it again** when you have new sites. Only missing groups are made. It doesn't change the ones you have.
- **A site gets another name:** the group keeps its old name.
- **A site is deleted:** the right to it goes too. The group and its members stay.
- Local IT sees the names of everybody in the tenant. You can [limit that](site-separation.md#names-of-colleagues).
- [Site separation](site-separation.md) isn't needed for this. A group can't change other sites without it either.

How it works inside: [Users and permissions: how it works](../architecture/access.md#local-it).
