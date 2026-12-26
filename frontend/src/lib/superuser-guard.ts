import type { ObjectPermission, RBACGroup } from "@/lib/api"

/** What the server refuses to somebody who can't make superusers
 * (auth_api/superuser_guard.py), said beside the control. */
export const VERB_LOCKED = "Only someone with this right can give it to others."
export const ACCOUNT_LOCKED =
  "This user can make superusers. Only someone who has that right can change these."
export const SERVER_LOCKED =
  "Superusers sign in through this. Only someone who can make superusers can change it."
export const GROUP_LOCKED = "Can make superusers"
export const HOLDERS_LOCKED =
  "This permission can make superusers. Only someone who has that right can add people."

/** A group picker's option. One that can make superusers can't be picked,
 * unless it was before (`had`) or the person may give that right. */
export function groupOption(
  g: RBACGroup,
  mayGive: boolean,
  had: readonly number[] = []
): { value: number; label: string; hint?: string; disabled?: boolean } {
  const locked = !!g.can_make_superusers && !mayGive && !had.includes(g.id)
  return {
    value: g.id,
    label: g.name,
    ...(locked ? { hint: GROUP_LOCKED, disabled: true } : {}),
  }
}

/** Whether a saved permission can make superusers. */
export const makesSuperusers = (p?: ObjectPermission): boolean =>
  !!p &&
  p.object_types.includes("user") &&
  p.actions.includes("grant_superuser")
