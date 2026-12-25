import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { Me, ObjectPerms, RBACAction } from "@/lib/api"
import { keptFor } from "@/lib/kept-here"
import { setPeoplePages } from "@/lib/people-pages"
import { setCapacityThresholds } from "@/lib/rack-capacity"
import { browserZone } from "@/lib/zones"

/**
 * Resolve whether the user may `change`/`delete` a *specific* object, preferring
 * the API's constraint-aware per-object `permissions` flag when the serializer
 * provides it (Prefix, Device, IPAddress), and falling back to the type-level
 * `canDo` result otherwise. Use this for Edit/Delete affordances on those rows
 * so a user constrained out of one row hides its button even when they hold the
 * type-level grant.
 */
export function objCan(
  obj: { permissions?: ObjectPerms } | null | undefined,
  action: "change" | "delete" | "add_child",
  fallback: boolean
): boolean {
  return obj?.permissions?.[action] ?? fallback
}

const ANON: Me = { is_authenticated: false, perms: [], permissions: {} }

// Current user's identity + effective permissions. Cached for the session -
// permissions only change on an admin edit, which the user won't see mid-page
// anyway. Anonymous callers resolve to ANON (200 from the backend), never an
// error, so consumers can read `.perms` unconditionally.
/** Are all of this person's write grants limited to sites other than this? */
export function writesOnlyElsewhere(
  editableSites: "all" | string[] | undefined,
  siteId: string
): boolean {
  return (
    Array.isArray(editableSites) &&
    editableSites.length > 0 &&
    !editableSites.includes(siteId)
  )
}

export function useMe() {
  const q = useQuery({
    queryKey: ["me"],
    queryFn: async () => {
      const me = await api<Me>("/api/me/", {
        // Times are shown in the zone of the person's computer
        // (auth_api.user_prefs.note_browser_timezone).
        headers: { "X-Danbyte-Timezone": browserZone() },
      })
      // The rack capacity levels are read by pure helpers on every surface;
      // set them before anything that colours a rack renders.
      setCapacityThresholds(me.capacity_thresholds)
      setPeoplePages(!!me.people_pages)
      keptFor(me.id, me.active_tenant?.id)
      return me
    },
    staleTime: 5 * 60_000,
  })
  const me = q.data ?? ANON
  const canDo = (objectType: string, action: RBACAction) =>
    !!me.is_superuser ||
    (me.permissions?.[objectType]?.includes(action) ?? false)
  return {
    me,
    isLoading: q.isLoading,
    /** Legacy convenience: does the user hold a flat permission slug? */
    /** `users.manage` also comes from a permission on users (as `canManage`),
     * which is no slug: the menu asks it here. */
    can: (perm: string) =>
      me.perms.includes(perm) ||
      (perm === "users.manage" && !!me.can_manage_users),
    /** Fine-grained: may the user perform `action` on `objectType`?
     * Superusers and the new RBAC map both resolve here. */
    canDo,
    /** Can manage users/groups/permissions + this tenant's settings. */
    canManage: !!me.can_manage_users || me.perms.includes("users.manage"),
    /** Can edit deployment-wide settings (global email/LDAP, updates) - a
     * tenant-narrowed admin grant does NOT qualify. */
    canManageDeployment: !!me.can_manage_deployment,
    /** May grant or revoke superuser status. Gates the Superuser checkbox -
     * without it the server silently strips the flag anyway. */
    canGrantSuperuser: !!me.can_grant_superuser,
    /** The install's display name - shown in the sidebar header, browser title,
     * and login pages. Set under Settings → General; blank falls back to the
     * product name. */
    brandName: me.deployment_name?.trim() || "Danbyte",
    /** Whether to surface per-tenant human-readable numbers (numid). Defaults
     * to true unless the deployment toggle is explicitly off. */
    humanIds: me.human_ids_enabled !== false,
    /** Faceplates light up ports that are only marked connected. */
    faceplateMarkedLit: me.faceplate_mark_connected_lit === true,
    /** Rendered faceplates print the interface prefix before each port group. */
    faceplateGroupLabels: me.faceplate_group_labels === true,
    /** What every faceplate render prints inside each port marker ("" = nothing). */
    faceplatePortLabels: me.faceplate_port_labels ?? "",
    /** Text colour of those labels. */
    faceplatePortLabelColor: me.faceplate_port_label_color || "#ffffff",
    /** `canDo` for a new row at one site: false where every write grant is
     * limited to other sites. A hint only - the server decides. */
    canDoAt: (objectType: string, action: RBACAction, siteId: string) =>
      !writesOnlyElsewhere(me.editable_sites, siteId) &&
      canDo(objectType, action),
    /** May the user invite viewers to this specific site (delegation)?
     * True for admins/global editors ("all") or when the site is in their
     * delegable set. Always false when the deployment toggle is off. */
    canDelegateSite: (siteId: string) => {
      if (!me.site_delegation_enabled) return false
      const d = me.can_delegate_sites
      return d === "all" || (Array.isArray(d) && d.includes(siteId))
    },
    /** Enhanced site separation on for this tenant? When true, forms filter
     * site pickers to editableSites (see useSiteOptions). */
    siteSeparation: me.site_separation === true,
    /** Sites this user may WRITE in - "all", or a list of site ids. */
    editableSites: me.editable_sites ?? "all",
  }
}
