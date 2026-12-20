/**
 * What a planned change is stored with, asked when the form in plan mode is
 * saved: a title, a date and a responsible person, all optional, and a task
 * to add it to - also optional.
 *
 * `askPlanDetails` is called from `useSaveObject`, which is a plain async
 * function, so the dialog lives in one host mounted at the root and the two
 * meet through this small store. It imports no UI, so the save helper does
 * not pull the forms package (which imports the helper) into a cycle.
 */

export interface PlanDetails {
  title: string
  plannedFor: string
  responsible: number | null
  taskId: string | null
  boardId: string | null
}

export interface PendingPlanDetails {
  defaults: Partial<PlanDetails>
  count: number
  resolve: (d: PlanDetails | null) => void
}

let pending: PendingPlanDetails | null = null
const listeners = new Set<() => void>()

function set(next: PendingPlanDetails | null) {
  pending = next
  listeners.forEach((l) => l())
}

/** Ask for the details; null when the dialog is closed without saving. */
export function askPlanDetails(
  defaults: Partial<PlanDetails>,
  count = 1
): Promise<PlanDetails | null> {
  pending?.resolve(null)
  return new Promise((resolve) => set({ defaults, count, resolve }))
}

export function subscribePlanDetails(l: () => void) {
  listeners.add(l)
  return () => {
    listeners.delete(l)
  }
}

export function pendingPlanDetails(): PendingPlanDetails | null {
  return pending
}

/** Settle the open ask: the details, or null when closed without saving. */
export function settlePlanDetails(d: PlanDetails | null) {
  const p = pending
  set(null)
  p?.resolve(d)
}
