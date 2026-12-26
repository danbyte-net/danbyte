import { useNavigate } from "@tanstack/react-router"

import { useMe } from "@/lib/use-me"
import { SegmentedTabs } from "@/components/segmented-tabs"

// Organization > Planning: Planned, Boards, Calendar and Change sets side by
// side (docs/features/planning.md).

export type PlanningView = "planned" | "boards" | "calendar" | "sets"

const TO: Record<PlanningView, string> = {
  planned: "/planning",
  boards: "/planning/boards",
  calendar: "/planning/calendar",
  sets: "/change-sets",
}

export function PlanningNav({ value }: { value: PlanningView }) {
  const nav = useNavigate()
  const { canDo } = useMe()
  // Boards are a task view. The calendar has more than tasks on it: a site
  // role without them finds the changes at its sites there.
  const items = [
    { value: "planned" as const, label: "Planned" },
    ...(canDo("board", "view")
      ? [{ value: "boards" as const, label: "Boards" }]
      : []),
    ...(["task", "changeset", "plannedchange"].some((t) => canDo(t, "view"))
      ? [{ value: "calendar" as const, label: "Calendar" }]
      : []),
    ...(canDo("changeset", "view")
      ? [{ value: "sets" as const, label: "Change sets" }]
      : []),
  ]
  if (items.length < 2) return null
  return (
    <SegmentedTabs<PlanningView>
      label="Planning views"
      value={value}
      onValueChange={(v) => void nav({ to: TO[v] } as never)}
      items={items}
    />
  )
}
