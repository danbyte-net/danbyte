import { createContext, useContext, useState } from "react"
import type { ComponentProps } from "react"
import { Link } from "@tanstack/react-router"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import {
  DndContext,
  KeyboardSensor,
  PointerSensor,
  closestCenter,
  useSensor,
  useSensors,
} from "@dnd-kit/core"
import {
  SortableContext,
  arrayMove,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable"
import { CSS } from "@dnd-kit/utilities"
import { GripVertical } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { Paginated } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { RULE_PROBLEM, ruleMatchText } from "@/lib/problems"
import type { ProblemRule } from "@/lib/problems"
import { objCan, useMe } from "@/lib/use-me"
import { ColorBadge } from "@/components/cells/color-badge"
import { dash } from "@/components/cells/dash"
import { useWhyWrite } from "@/components/change-sets/write-gate"
import { ConfirmDialog } from "@/components/confirm-dialog"
import { RowActions } from "@/components/row-actions"
import { Badge } from "@/components/ui/badge"
import { SimpleTable } from "@/components/ui/simple-table"
import type { SimpleColumn } from "@/components/ui/simple-table"
import { TableRow } from "@/components/ui/table"
import { cn } from "@/lib/utils"
import { problemKey, useRefreshProblems } from "./use-problems"

/** The rules, in the order they are tried. `team`: only its own, on the page
 * of the team; the order is then one of all rules and stays as it is. */
export function RuleList({
  rules,
  team,
}: {
  rules: ProblemRule[]
  team?: string
}) {
  const { canDo } = useMe()
  const canChange = canDo("problemrule", "change")
  const canDelete = canDo("problemrule", "delete")
  const [deleting, setDeleting] = useState<ProblemRule | null>(null)
  const refresh = useRefreshProblems()
  const qc = useQueryClient()
  const whyNot = useWhyWrite("POST /api/problems/rules/order/")
  const sortable = !team && canChange && !whyNot && rules.length > 1
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, {
      coordinateGetter: sortableKeyboardCoordinates,
    })
  )

  const order = useMutation({
    mutationFn: (next: ProblemRule[]) =>
      api<unknown>("/api/problems/rules/order/", {
        method: "POST",
        body: JSON.stringify({ ids: next.map((r) => r.id) }),
      }),
    // The row stays where it was dropped while it is saved.
    onMutate: (next) =>
      qc.setQueryData<Paginated<ProblemRule>>(
        problemKey("rules", ""),
        (old) => old && { ...old, results: next }
      ),
    onError: (e) => apiErrorToast(e),
    onSettled: () => refresh(),
  })
  const remove = useMutation({
    mutationFn: (id: string) =>
      api<void>(`/api/problems/rules/${id}/`, { method: "DELETE" }),
    onSuccess: () => {
      toast.success("Rule deleted")
      setDeleting(null)
      void refresh()
    },
    onError: (e) => apiErrorToast(e),
  })

  const columns: SimpleColumn<ProblemRule>[] = [
    ...(team
      ? []
      : [
          {
            id: "place",
            header: "",
            className: "w-px pr-0",
            cell: (r: ProblemRule, i: number) => (
              <span className="flex items-center gap-1.5">
                {sortable && <Grip name={r.name} />}
                <span className="num text-muted-foreground">{i + 1}</span>
              </span>
            ),
          },
        ]),
    {
      id: "name",
      header: "Rule",
      cell: (r) => (
        <span className="inline-flex items-center gap-1.5">
          {objCan(r, "change", canChange) ? (
            <Link
              to="/monitoring/problems/rules/$id/edit"
              params={{ id: r.id }}
              className="link font-medium"
            >
              {r.name}
            </Link>
          ) : (
            <span className="font-medium">{r.name}</span>
          )}
          {!r.enabled && <Badge variant="secondary">Off</Badge>}
          {r.enabled && r.problem && (
            <Badge variant="destructive">{RULE_PROBLEM[r.problem]}</Badge>
          )}
        </span>
      ),
    },
    {
      id: "match",
      header: "Responsible for",
      flex: true,
      className: "min-w-48",
      cell: (r) => (
        <span className="whitespace-normal">{ruleMatchText(r) || dash}</span>
      ),
    },
    ...(team
      ? []
      : [
          {
            id: "team",
            header: "Goes to",
            cell: (r: ProblemRule) =>
              r.team ? (
                <Link
                  to="/monitoring/on-call/$id"
                  params={{ id: r.team.id }}
                  className="inline-flex"
                >
                  <ColorBadge name={r.team.name} color={r.team.color} />
                </Link>
              ) : (
                dash
              ),
          },
        ]),
    {
      id: "actions",
      header: "",
      align: "right",
      cell: (r) => (
        <RowActions
          editTo={
            objCan(r, "change", canChange)
              ? "/monitoring/problems/rules/$id/edit"
              : undefined
          }
          editParams={{ id: r.id }}
          onDelete={
            objCan(r, "delete", canDelete) ? () => setDeleting(r) : undefined
          }
          removes="DELETE /api/problems/rules/{}/"
        />
      ),
    },
  ]

  const table = (
    <SimpleTable
      data={rules}
      getRowKey={(r) => r.id}
      empty="No rules."
      columns={columns}
      Row={sortable ? SortableRow : undefined}
    />
  )
  return (
    <>
      {sortable ? (
        <DndContext
          sensors={sensors}
          collisionDetection={closestCenter}
          onDragEnd={({ active, over }) => {
            if (!over || active.id === over.id) return
            const at = (id: unknown) => rules.findIndex((r) => r.id === id)
            order.mutate(arrayMove(rules, at(active.id), at(over.id)))
          }}
        >
          <SortableContext
            items={rules.map((r) => r.id)}
            strategy={verticalListSortingStrategy}
          >
            {table}
          </SortableContext>
        </DndContext>
      ) : (
        table
      )}
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        title={`Delete the rule ${deleting?.name}?`}
        description="Objects that no other rule matches can't be reported any more. Open problems stay."
        pending={remove.isPending}
        writes="DELETE /api/problems/rules/{}/"
        onConfirm={() => deleting && remove.mutate(deleting.id)}
      />
    </>
  )
}

const Handle = createContext<Pick<
  ReturnType<typeof useSortable>,
  "attributes" | "listeners"
> | null>(null)

function SortableRow({
  "data-key": id,
  className,
  ...props
}: ComponentProps<typeof TableRow> & { "data-key"?: string }) {
  const s = useSortable({ id: id ?? "" })
  return (
    <Handle.Provider value={s}>
      <TableRow
        ref={s.setNodeRef}
        style={{
          transform: CSS.Translate.toString(s.transform),
          transition: s.transition,
        }}
        className={cn(
          className,
          s.isDragging && "relative z-10 bg-background opacity-80"
        )}
        {...props}
      />
    </Handle.Provider>
  )
}

function Grip({ name }: { name: string }) {
  const s = useContext(Handle)
  return (
    <button
      type="button"
      {...s?.attributes}
      {...s?.listeners}
      aria-label={`Move ${name}`}
      className="cursor-grab touch-none text-muted-foreground"
    >
      <GripVertical className="h-3.5 w-3.5" />
    </button>
  )
}
