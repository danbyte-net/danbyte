import { useNavigate } from "@tanstack/react-router"

import { SegmentedTabs } from "@/components/segmented-tabs"

// Organization > Planning: Planned, Boards and Calendar side by side
// (docs/features/planning.md).

export type PlanningView = "planned" | "boards" | "calendar"

const TO: Record<PlanningView, string> = {
  planned: "/planning",
  boards: "/planning/boards",
  calendar: "/planning/calendar",
}

export function PlanningNav({ value }: { value: PlanningView }) {
  const nav = useNavigate()
  return (
    <SegmentedTabs<PlanningView>
      label="Planning views"
      value={value}
      onValueChange={(v) => void nav({ to: TO[v] } as never)}
      items={[
        { value: "planned", label: "Planned" },
        { value: "boards", label: "Boards" },
        { value: "calendar", label: "Calendar" },
      ]}
    />
  )
}
