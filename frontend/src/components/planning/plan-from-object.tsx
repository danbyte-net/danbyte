import { useNavigate, useRouterState } from "@tanstack/react-router"

import { OBJECT_DETAIL_ROUTES, objectForPath } from "@/lib/object-routes"
import { isPlanCapable, PLAN_NO_TASK } from "@/lib/save-object"
import { useMe } from "@/lib/use-me"
import { useWorkingSet } from "@/lib/change-set"

/**
 * "Plan a change" from the object's own page.
 *
 * Opens the object's edit form in plan mode. Saving asks for a title, a date,
 * a responsible person and, optionally, a task (`askPlanDetails`) - a task is
 * no longer the first question.
 *
 * Route-derived like `DetailActions`, so `DetailShell` wires it once and it
 * works on every detail page whose type is plan-capable, with no per-page props.
 */
export function usePlanFromObject() {
  const pathname = useRouterState({ select: (s) => s.location.pathname })
  const { canDo } = useMe()
  const nav = useNavigate()
  const target = objectForPath(pathname)

  // Working in a change set, every save is already a planned one.
  const collecting = !!useWorkingSet()
  const available =
    !!target &&
    !collecting &&
    isPlanCapable(target.objectType) &&
    canDo("plannedchange", "add")

  return {
    available,
    start: () => {
      if (!target) return
      void nav({
        to: `${OBJECT_DETAIL_ROUTES[target.objectType].replace("$id", target.id)}/edit`,
        search: { plan: PLAN_NO_TASK },
      } as never)
    },
  }
}
