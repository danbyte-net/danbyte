import { CalendarClock } from "lucide-react"

import { useMe } from "@/lib/use-me"
import { Button } from "@/components/ui/button"
import { AddTaskButton } from "./add-task"
import { usePlanFromObject } from "./plan-from-object"
import { PlannedTable, usePlanned, type PlannedParams } from "./planned-list"

// An object's Planning tab (docs/features/planning.md#planning-tab): its open
// planned changes, tasks, the delivery it is in and maintenance touching it,
// one list by date. A site's tab holds everything planned at the site.

/** What the tab asks the planned list for. */
export function objectPlannedParams(
  objectType: string,
  objectId: string
): PlannedParams {
  return objectType === "api.site"
    ? { site: objectId }
    : { object_type: objectType, object_id: objectId }
}

/** Whether the reader may see anything the tab lists. */
export function useCanViewPlanning(): boolean {
  const { canDo } = useMe()
  return (
    canDo("plannedchange", "view") ||
    canDo("task", "view") ||
    canDo("delivery", "view") ||
    canDo("maintenanceevent", "view")
  )
}

/** The tab's count: the same first page the panel reads. */
export function useObjectPlannedCount(
  objectType: string,
  objectId: string,
  enabled: boolean
): number | undefined {
  const q = usePlanned(
    objectPlannedParams(objectType, objectId),
    1,
    50,
    enabled
  )
  return q.data?.count
}

export function ObjectPlanningPanel({
  objectType,
  objectId,
}: {
  objectType: string
  objectId: string
}) {
  const plan = usePlanFromObject()
  const isSite = objectType === "api.site"
  return (
    <PlannedTable
      params={objectPlannedParams(objectType, objectId)}
      omit={isSite ? [] : ["site"]}
      selection
      tableId={isSite ? "site-planned" : "object-planned"}
      toolbar={
        <div className="ml-auto flex items-center gap-2">
          {plan.available && (
            <Button size="sm" variant="outline" onClick={plan.start}>
              <CalendarClock className="h-3.5 w-3.5" /> Plan a change
            </Button>
          )}
          <AddTaskButton link={{ objectType, id: objectId }} />
        </div>
      }
    />
  )
}
