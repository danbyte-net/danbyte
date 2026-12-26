import { WriteGate } from "@/components/change-sets/write-gate"
import { Link, useNavigate } from "@tanstack/react-router"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { ArrowLeft, ChevronDown, Plus } from "lucide-react"
import { useState } from "react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { FloorPlan, FloorPlanStack } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useDateFormat } from "@/lib/datetime"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import {
  BarTip,
  MAP_HEADER,
  MAP_HEADER_CONTROLS,
} from "@/components/map-toolbar"
import { SegmentedTabs } from "@/components/segmented-tabs"

import {
  AddFloorDialog,
  ManageFloorsDialog,
  MergeStacksDialog,
  RenameStackDialog,
} from "./floor-dialogs"
import { AlignFloorsDialog } from "./align-floors-dialog"
import { FloorSwitcher } from "./floor-switcher"
import {
  capturedLabel,
  ExpandPlanDialog,
  RefreshMapDialog,
} from "./plan-map-dialogs"
import { isLiveView, snapshotLabel } from "./snapshot"
import { UnlinkViewDialog } from "./snapshot-dialogs"

type Open =
  | "add"
  | "manage"
  | "align"
  | "merge"
  | "rename"
  | "unlink"
  | "refresh-map"
  | "expand"
  | null

/** The editor's header: which floor plan, which floor, View or Edit, 2D or
 * 3D. */
export function PlanHeader({
  plan,
  stack,
  isDirty,
  canEdit,
  canAdd,
  view3d,
  editing = false,
  onEditingChange,
}: {
  plan: FloorPlan
  /** The floor plan this plan is a floor of, with its floors in order. */
  stack: FloorPlanStack | undefined
  isDirty: boolean
  /** May change floor plans: offers Edit. */
  canEdit: boolean
  /** May add floors and floor plans (clone, split). */
  canAdd: boolean
  view3d: boolean
  /** Edit is on. */
  editing?: boolean
  onEditingChange?: (editing: boolean) => void
}) {
  const nav = useNavigate()
  const qc = useQueryClient()
  const [open, setOpen] = useState<Open>(null)
  const floors = stack?.floors ?? []
  // An aligned floor plan picks its level in the canvas (LevelPanel).
  const aligned = !!stack?.aligned && plan.kind !== "view"
  const levels = floors.filter((f) => f.kind !== "view").length
  // Switching floors keeps the 2D/3D choice; the floor itself is the URL.
  const goFloor = (id: string) =>
    nav({
      to: "/floorplans/$id",
      params: { id },
      search: view3d ? { viz: "3d" as const } : {},
    })
  // Clone this floor: a copy with everything drawn on it, as a floor plan
  // of its own.
  const clone = useMutation({
    mutationFn: () =>
      api<FloorPlan>(`/api/floor-plans/${plan.id}/clone/`, { method: "POST" }),
    onSuccess: (created) => {
      void qc.invalidateQueries({ queryKey: ["floor-plan-stacks"] })
      toast.success(`Cloned as ${created.name}`)
      void nav({ to: "/floorplans/$id", params: { id: created.id } })
    },
    onError: (e) => apiErrorToast(e),
  })
  const title = stack?.name ?? plan.stack?.name ?? plan.name
  const menu = canEdit && stack
  const view = isLiveView(plan)
  // A plan made from the Site map: its map can be refreshed and grown.
  const geo = !view && plan.geo ? plan.geo : null
  return (
    <header className={MAP_HEADER}>
      <BarTip tip="Floor plans">
        <Button variant="ghost" size="icon-sm" asChild className="-ml-2">
          <Link to="/floorplans" aria-label="Floor plans">
            <ArrowLeft />
          </Link>
        </Button>
      </BarTip>
      <div className="min-w-0">
        {menu ? (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <button
                type="button"
                className="-mx-1 flex max-w-full items-center gap-1 rounded-md px-1 text-left hover:bg-muted/60"
              >
                <h1 className="truncate text-base font-semibold">{title}</h1>
                <ChevronDown className="size-3.5 shrink-0 text-muted-foreground" />
              </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start">
              <DropdownMenuItem
                writes="POST /api/floor-plan-stacks/{}/floors/"
                onSelect={() => setOpen("manage")}
              >
                Manage floors…
              </DropdownMenuItem>
              {levels > 1 && (
                <DropdownMenuItem
                  writes="POST /api/floor-plan-stacks/{}/floors/"
                  disabled={isDirty}
                  onSelect={() => setOpen("align")}
                >
                  Align floors…
                </DropdownMenuItem>
              )}
              <DropdownMenuItem
                writes="POST /api/floor-plan-stacks/{}/floors/"
                onSelect={() => setOpen("merge")}
              >
                Merge floor plans…
              </DropdownMenuItem>
              <DropdownMenuItem
                writes="POST /api/floor-plan-stacks/{}/floors/"
                onSelect={() => setOpen("rename")}
              >
                Edit…
              </DropdownMenuItem>
              {view && (
                <DropdownMenuItem
                  writes="POST /api/floor-plan-stacks/{}/floors/"
                  onSelect={() => setOpen("unlink")}
                >
                  Unlink…
                </DropdownMenuItem>
              )}
              {geo && (
                <>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem
                    writes="POST /api/floor-plan-stacks/{}/floors/"
                    onSelect={() => setOpen("refresh-map")}
                  >
                    Refresh map…
                  </DropdownMenuItem>
                  {/* Expand moves what is drawn: save the edits in hand
                      first. */}
                  <DropdownMenuItem
                    writes="POST /api/floor-plan-stacks/{}/floors/"
                    disabled={isDirty}
                    onSelect={() => setOpen("expand")}
                  >
                    Expand…
                  </DropdownMenuItem>
                </>
              )}
              {canAdd && (
                <>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem
                    writes="POST /api/floor-plans/{}/clone/"
                    disabled={clone.isPending}
                    onSelect={() => clone.mutate()}
                  >
                    Clone this floor
                  </DropdownMenuItem>
                </>
              )}
            </DropdownMenuContent>
          </DropdownMenu>
        ) : (
          <h1 className="truncate text-base font-semibold">{title}</h1>
        )}
        <p className="truncate text-[11px] text-muted-foreground">
          {plan.site.name} · {plan.location && <>{plan.location.name} · </>}
          <span className="num">
            {plan.grid_width}×{plan.grid_height}
          </span>{" "}
          cells
          {geo?.captured_at && <CapturedNote geo={geo} />}
        </p>
      </div>
      {plan.snapshot && <SnapshotChip plan={plan} />}
      {isDirty && <Badge variant="secondary">Edited</Badge>}
      {(floors.length > 1 || (canAdd && stack)) && (
        <div className="ml-4 flex min-w-0 items-center gap-1">
          {floors.length > 1 && !aligned && (
            // Unsaved edits on a switch are the leave guard's to confirm.
            <FloorSwitcher
              floors={floors}
              value={plan.id}
              onChange={(id) => id !== plan.id && goFloor(id)}
            />
          )}
          {canAdd && stack && (
            <BarTip tip="Add floor">
              <Button
                writes="POST /api/floor-plan-stacks/{}/floors/"
                variant="ghost"
                size="icon-sm"
                aria-label="Add floor"
                onClick={() => setOpen("add")}
              >
                <Plus className="size-3.5" />
              </Button>
            </BarTip>
          )}
        </div>
      )}
      <div className={MAP_HEADER_CONTROLS}>
        {canEdit && !view3d && onEditingChange && (
          <WriteGate writes="PATCH /api/floor-plans/{}/">
            <SegmentedTabs<"view" | "edit">
              value={editing ? "edit" : "view"}
              onValueChange={(v) => onEditingChange(v === "edit")}
              items={[
                { value: "view", label: "View" },
                { value: "edit", label: "Edit" },
              ]}
            />
          </WriteGate>
        )}
        <SegmentedViz plan={plan} view3d={view3d} />
      </div>
      {stack && (
        <>
          <AddFloorDialog
            open={open === "add"}
            onOpenChange={(o) => setOpen(o ? "add" : null)}
            stack={stack}
            current={plan}
            onAdded={(p) => goFloor(p.id)}
          />
          <AlignFloorsDialog
            open={open === "align"}
            onOpenChange={(o) => setOpen(o ? "align" : null)}
            stack={stack}
            currentId={plan.id}
          />
          <ManageFloorsDialog
            open={open === "manage"}
            onOpenChange={(o) => setOpen(o ? "manage" : null)}
            stack={stack}
            currentId={plan.id}
          />
          <MergeStacksDialog
            open={open === "merge"}
            onOpenChange={(o) => setOpen(o ? "merge" : null)}
            stack={stack}
          />
          <RenameStackDialog
            open={open === "rename"}
            onOpenChange={(o) => setOpen(o ? "rename" : null)}
            stack={stack}
          />
          {view && (
            <UnlinkViewDialog
              plan={plan}
              open={open === "unlink"}
              onOpenChange={(o) => setOpen(o ? "unlink" : null)}
            />
          )}
          {geo && (
            <>
              <RefreshMapDialog
                plan={plan}
                open={open === "refresh-map"}
                onOpenChange={(o) => setOpen(o ? "refresh-map" : null)}
              />
              <ExpandPlanDialog
                plan={plan}
                open={open === "expand"}
                onOpenChange={(o) => setOpen(o ? "expand" : null)}
              />
            </>
          )}
        </>
      )}
    </header>
  )
}

/** " · Map captured <date>" on a plan made from the Site map. */
function CapturedNote({ geo }: { geo: NonNullable<FloorPlan["geo"]> }) {
  const { formatDate } = useDateFormat()
  return <> · {capturedLabel(geo, formatDate)}</>
}

/** "View of HQ · Floor 2" (a live view) or "Copy of HQ · Floor 2 · <date>",
 * linking to the source. */
function SnapshotChip({ plan }: { plan: FloorPlan }) {
  const { formatDate } = useDateFormat()
  const label = snapshotLabel(plan, formatDate)
  const sourceId = plan.snapshot?.source?.id
  if (!label) return null
  return (
    <Badge variant="outline" className="shrink-0">
      {sourceId ? (
        <Link
          to="/floorplans/$id"
          params={{ id: sourceId }}
          className="hover:underline"
        >
          {label}
        </Link>
      ) : (
        label
      )}
    </Badge>
  )
}

function SegmentedViz({ plan, view3d }: { plan: FloorPlan; view3d: boolean }) {
  const nav = useNavigate()
  return (
    <SegmentedTabs<"2d" | "3d">
      value={view3d ? "3d" : "2d"}
      onValueChange={(v) =>
        nav({
          to: "/floorplans/$id",
          params: { id: plan.id },
          search: (prev) => ({
            ...prev,
            viz: v === "3d" ? ("3d" as const) : undefined,
          }),
          replace: true,
        })
      }
      items={[
        { value: "2d", label: "2D" },
        { value: "3d", label: "3D" },
      ]}
    />
  )
}
