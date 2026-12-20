import { useState, useSyncExternalStore } from "react"
import { useQuery } from "@tanstack/react-query"

import {
  api,
  type Paginated,
  type PlanningAssignableUser,
  type PlanningTask,
} from "@/lib/api"
import { useMe } from "@/lib/use-me"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { FormCombobox, FormDate, FormText } from "@/components/forms"

import {
  subscribePlanDetails,
  pendingPlanDetails,
  settlePlanDetails,
  type PendingPlanDetails as Pending,
  type PlanDetails,
} from "./plan-details-store"

export { askPlanDetails, type PlanDetails } from "./plan-details-store"

export function PlanDetailsHost() {
  const current = useSyncExternalStore(
    subscribePlanDetails,
    pendingPlanDetails,
    () => null
  )
  if (!current) return null
  return (
    <PlanDetailsDialog
      key={String(current.count) + (current.defaults.taskId ?? "")}
      pending={current}
    />
  )
}

function PlanDetailsDialog({ pending: p }: { pending: Pending }) {
  const { me, canDo } = useMe()
  const [title, setTitle] = useState(p.defaults.title ?? "")
  const [plannedFor, setPlannedFor] = useState(p.defaults.plannedFor ?? "")
  // Undefined until chosen: then the person defaults to the planner.
  const [picked, setResponsible] = useState<number | null | undefined>(
    p.defaults.responsible
  )
  const [taskId, setTaskId] = useState<string | null>(p.defaults.taskId ?? null)
  const canTasks = canDo("task", "view")

  const people = useQuery({
    queryKey: ["planning-assignable-users"],
    queryFn: () =>
      api<{ results: PlanningAssignableUser[] }>(
        "/api/planning/assignable-users/"
      ),
    staleTime: 60_000,
  })
  const tasks = useQuery({
    queryKey: ["planning-tasks", "plan-picker"],
    queryFn: () =>
      api<Paginated<PlanningTask>>("/api/planning/tasks/?open=1&page_size=200"),
    enabled: canTasks,
    staleTime: 30_000,
  })
  const taskRows = tasks.data?.results ?? []
  const responsible =
    picked !== undefined
      ? picked
      : (people.data?.results.find((u) => u.username === me.username)?.id ??
        null)

  const finish = (d: PlanDetails | null) => {
    if (pendingPlanDetails() === p) settlePlanDetails(d)
  }
  const save = () => {
    const task = taskRows.find((t) => t.id === taskId)
    finish({
      title: title.trim(),
      plannedFor,
      responsible,
      taskId,
      boardId: task?.board ?? p.defaults.boardId ?? null,
    })
  }

  return (
    <Dialog open onOpenChange={(o) => !o && finish(null)}>
      <DialogContent size="md">
        <DialogHeader>
          <DialogTitle>
            {p.count > 1 ? `Plan ${p.count} changes` : "Plan a change"}
          </DialogTitle>
        </DialogHeader>
        <div className="grid gap-3">
          <FormText
            label="Title"
            value={title}
            onChange={setTitle}
            placeholder="optional"
            autoFocus
          />
          <FormDate label="Date" value={plannedFor} onChange={setPlannedFor} />
          <FormCombobox
            label="Responsible"
            value={responsible == null ? null : String(responsible)}
            onChange={(v) => setResponsible(v ? Number(v) : null)}
            noneLabel="Nobody"
            options={(people.data?.results ?? []).map((u) => ({
              value: String(u.id),
              label: u.display_name,
            }))}
            searchPlaceholder="Search people…"
            emptyText="Nobody found."
          />
          {canTasks && (
            <FormCombobox
              label="Task"
              value={taskId}
              onChange={setTaskId}
              noneLabel="No task"
              options={taskRows.map((t) => ({
                value: t.id,
                label: t.title,
                group: t.board_name,
              }))}
              searchPlaceholder="Search tasks…"
              emptyText="No open tasks."
            />
          )}
        </div>
        <DialogFooter>
          <Button variant="ghost" onClick={() => finish(null)}>
            Cancel
          </Button>
          <Button onClick={save}>Plan</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
