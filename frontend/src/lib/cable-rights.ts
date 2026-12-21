import type { RBACAction } from "@/lib/api"

type CanDo = (objectType: string, action: RBACAction) => boolean

/** May start a cable here: make one, or propose one to another site
 * (docs/features/planning.md#links-between-sites). A site editor cables
 * inside their sites; their cable to another site waits for that site. */
export function canStartCable(canDo: CanDo): boolean {
  return canDo("cable", "add") || canDo("plannedchange", "add")
}

/** The cable is proposed, not made: no cable rights, only planning. */
export function proposesCable(canDo: CanDo): boolean {
  return !canDo("cable", "add") && canDo("plannedchange", "add")
}

/** Adds cables and may plan: a create refused for an end outside the
 * grant's sites can be proposed instead. */
export function mayProposeInstead(canDo: CanDo): boolean {
  return canDo("cable", "add") && canDo("plannedchange", "add")
}
