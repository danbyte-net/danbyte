import { useCallback, useDeferredValue, useMemo, useRef, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useBlocker } from "@tanstack/react-router"
import { Plus, Redo2, Trash2, Undo2 } from "lucide-react"
import { toast } from "sonner"

import { ApiError, api } from "@/lib/api"
import type { TrayTypeWritePayload } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { invalidateTrays } from "@/lib/tray-types"
import { cn } from "@/lib/utils"
import { CableList } from "@/components/cable-lay/cable-list"
import type { CableGroup, ListCable } from "@/components/cable-lay/cable-list"
import { MoveMenu } from "@/components/cable-lay/move-menu"
import { PictureRows, PictureTip } from "@/components/cable-lay/picture-tip"
import { bundleName } from "@/components/cable-lay/places"
import type { CableTarget } from "@/components/cable-lay/places"
import { SectionView } from "@/components/cable-lay/section-view"
import { useEditHistory } from "@/components/cable-lay/use-edit-history"
import { Field, FormCheckbox, FormCombobox } from "@/components/forms"
import { LeaveGuardDialog } from "@/components/leave-guard-dialog"
import { Loading } from "@/components/loading"
import { BarTip } from "@/components/map-toolbar"
import { QueryError } from "@/components/query-error"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"

import { CopyLanesDialog } from "./copy-lanes-dialog"
import {
  TRAY_SIDE_MM,
  TRAY_WIDTH_MM,
  addLane,
  bundlesOf,
  byHand,
  changedTrays,
  copyLanes,
  draftOf,
  heldOf,
  joinAll,
  lanesAt,
  layoutOf,
  moveBorder,
  moveBundle,
  nameBundle,
  othersOf,
  patchLane,
  payload,
  place,
  reach,
  removeLane,
  sameAsRun,
  setDividers,
  setSize,
  setTakes,
  setWidth,
  sizeOf,
  startFrom,
  tooFull,
} from "./lane-edit"
import type { At, LaneDraft, Scope, TrayRun } from "./lane-edit"
import { LaneFields, LaneInput, lengthError } from "./lane-fields"
import { MOVE_ROWS, SCOPE_ROWS, START_ROWS } from "./lane-pictures"
import { LaneRun } from "./lane-run"
import { SaveTrayTypeDialog } from "./save-tray-type-dialog"
import { StartFromMenu } from "./start-from-menu"
import { facesOf, sectionsOf } from "./tray-end"
import { runOfType, shapeOf } from "./tray-type-lanes"
import type { TypeShape } from "./tray-type-lanes"
import { floorPlanContentsKey } from "./use-floor-plan-data"

const SCOPES: { value: Scope; label: string }[] = [
  { value: "run", label: "Whole run" },
  { value: "onward", label: "From here on" },
  { value: "tray", label: "Only this tray" },
]

const nobody: ReadonlySet<string> = new Set()
const runKey = (tray: string) => ["tray-run", tray] as const

/** A tray's version before and after a save. */
export interface TrayVersion {
  id: string
  was: string
  now: string
}

/** The lanes of a cable tray and of the run it belongs to, over the plan.
 * Saved at once, outside the plan's draft. */
export function LaneEditorDialog({
  tray,
  planId,
  canEdit,
  onClose,
  onSaved,
}: {
  /** Null: closed. */
  tray: string | null
  planId: string
  canEdit: boolean
  onClose: () => void
  onSaved?: (trays: TrayVersion[]) => void
}) {
  const run = useQuery({
    queryKey: runKey(tray ?? ""),
    queryFn: () => api<TrayRun>(`/api/floor-plan-trays/${tray}/run/`),
    enabled: !!tray,
    // Read anew each time it is opened; not while somebody edits.
    gcTime: 0,
    staleTime: Infinity,
    refetchOnWindowFocus: false,
  })
  // What the editor holds: picked cables, which Esc lets go of first.
  const letGo = useRef<(() => boolean) | null>(null)
  return (
    <Dialog open={!!tray} onOpenChange={(o) => !o && onClose()}>
      <DialogContent
        size="6xl"
        className="flex flex-col gap-4 overflow-hidden"
        aria-describedby={undefined}
        onOpenAutoFocus={(e) => {
          // On the dialog itself, for its keys; no button looks pressed.
          e.preventDefault()
          ;(e.currentTarget as HTMLElement).focus()
        }}
        onEscapeKeyDown={(e) => {
          if (letGo.current?.()) e.preventDefault()
        }}
      >
        {run.data ? (
          <LaneEditor
            key={`${run.data.tray} ${run.data.version}`}
            run={run.data}
            planId={planId}
            canEdit={canEdit}
            letGo={letGo}
            onReload={() => void run.refetch()}
            onClose={onClose}
            onSaved={onSaved}
          />
        ) : (
          <>
            <DialogHeader>
              <DialogTitle>Lanes</DialogTitle>
            </DialogHeader>
            {run.isError ? <QueryError error={run.error} /> : <Loading />}
          </>
        )}
      </DialogContent>
    </Dialog>
  )
}

/** The size and lanes of a tray type, in the same editor. Nothing is saved
 * here: `onDone` gets them for the form of the type. */
export function TypeLanesDialog({
  shape,
  onClose,
  onDone,
}: {
  /** Null: closed. */
  shape: TypeShape | null
  onClose: () => void
  onDone: (shape: TypeShape) => void
}) {
  const letGo = useRef<(() => boolean) | null>(null)
  const run = useMemo(() => shape && runOfType(shape), [shape])
  return (
    <Dialog open={!!run} onOpenChange={(o) => !o && onClose()}>
      <DialogContent
        size="4xl"
        className="flex flex-col gap-4 overflow-hidden"
        aria-describedby={undefined}
        onOpenAutoFocus={(e) => {
          e.preventDefault()
          ;(e.currentTarget as HTMLElement).focus()
        }}
      >
        {run && (
          <LaneEditor
            run={run}
            planId=""
            canEdit
            letGo={letGo}
            onReload={() => undefined}
            onClose={onClose}
            onDone={onDone}
          />
        )}
      </DialogContent>
    </Dialog>
  )
}

function LaneEditor({
  run: loaded,
  planId,
  canEdit,
  letGo,
  onReload,
  onClose,
  onSaved,
  onDone,
}: {
  run: TrayRun
  planId: string
  canEdit: boolean
  letGo: React.RefObject<(() => boolean) | null>
  onReload: () => void
  onClose: () => void
  onSaved?: (trays: TrayVersion[]) => void
  /** For a tray type: it has no cables and is saved with its form. */
  onDone?: (shape: TypeShape) => void
}) {
  const qc = useQueryClient()
  // The run as its lanes are edited: of the tray opened, or of one picked
  // in the run that has other lanes.
  const [run, setRun] = useState(loaded)
  const [start, setStart] = useState(() => draftOf(loaded))
  const h = useEditHistory<LaneDraft>(start)
  const { draft, edit } = h
  const [tray, setTray] = useState(loaded.tray)
  const [scope, setScope] = useState<Scope>("run")
  const [wanted, setWanted] = useState<string | null>(null)
  const [added, setAdded] = useState<string | null>(null)
  const [picked, setPicked] = useState<ReadonlySet<string>>(nobody)
  const [hot, setHot] = useState<string | null>(null)
  const [hotBundle, setHotBundle] = useState<string | null>(null)
  const [copying, setCopying] = useState(false)
  const [saving, setSaving] = useState<Omit<
    TrayTypeWritePayload,
    "name"
  > | null>(null)
  const [outdated, setOutdated] = useState(false)

  const at: At = { run, tray, scope: draft.lanes.length ? scope : "run" }
  const cables = useMemo(
    () => new Map(run.cables.map((c) => [c.id, c])),
    [run.cables]
  )
  const faces = useMemo(() => facesOf(run.cables), [run.cables])
  const held = useMemo(() => heldOf(run, draft), [run, draft])
  const lanes = useMemo(() => lanesAt(draft, tray), [draft, tray])
  const laid = useMemo(
    () => layoutOf(draft, held, cables, tray),
    [draft, held, cables, tray]
  )
  const sections = useMemo(() => sectionsOf(laid, lanes), [laid, lanes])
  const lane = lanes.find((l) => l.id === wanted) ?? lanes[0]
  const hand = useMemo(() => byHand(draft, tray), [draft, tray])
  /** Who lies where on this tray now. */
  const lies = useMemo(() => {
    const out = new Map<string, CableTarget>()
    for (const [section, rows] of Object.entries(held[tray]))
      for (const b of rows)
        for (const c of b.cables)
          out.set(c, { section, bundle: b.number || null })
    return out
  }, [held, tray])

  // The other trays of the run follow a moment later, so that a drag stays
  // smooth on a long one.
  const later = useDeferredValue(draft)
  const full = useMemo(
    () => tooFull(later, heldOf(run, later), cables),
    [run, later, cables]
  )
  const changed = useMemo(
    () => (later === start ? [] : changedTrays(run, start, later)),
    [run, start, later]
  )
  const dirty = useMemo(
    () =>
      draft !== start &&
      JSON.stringify(payload(run, draft)) !==
        JSON.stringify(payload(run, start)),
    [run, start, draft]
  )
  const dirtyNow = useRef(false)
  dirtyNow.current = dirty && !onDone

  // Closing takes `lanes` off the address, so the one guard asks for every
  // way out.
  const leave = useBlocker({
    shouldBlockFn: ({ current, next }) =>
      dirtyNow.current &&
      (next.pathname !== current.pathname ||
        (next.search as { lanes?: string }).lanes !==
          (current.search as { lanes?: string }).lanes),
    enableBeforeUnload: () => dirtyNow.current,
    withResolver: true,
  })

  const save = useMutation({
    mutationFn: () =>
      api<TrayRun & { changed: number }>(
        `/api/floor-plan-trays/${run.tray}/run/`,
        { method: "PUT", body: JSON.stringify(payload(run, draft)) }
      ),
    onSuccess: (res) => {
      dirtyNow.current = false
      const was = new Map(run.trays.map((t) => [t.id, t.updated_at]))
      onSaved?.(
        res.trays.flatMap((t) => {
          const old = was.get(t.id)
          return old && t.updated_at && old !== t.updated_at
            ? [{ id: t.id, was: old, now: t.updated_at }]
            : []
        })
      )
      void qc.invalidateQueries({ queryKey: floorPlanContentsKey(planId) })
      invalidateTrays(qc)
      const n = changed.length
      toast.success(
        n === 1 ? "Lanes saved on 1 tray" : `Lanes saved on ${n} trays`
      )
      onClose()
    },
    onError: (err) => {
      if (err instanceof ApiError && err.status === 409) setOutdated(true)
      else apiErrorToast(err)
    },
  })

  letGo.current = () => {
    if (!picked.size) return false
    setPicked(nobody)
    return true
  }

  const show = (id: string) => {
    if (id in draft.trays) {
      setTray(id)
      setPicked(nobody)
      return
    }
    if (dirty) {
      toast.info("Save or reset the lanes first.")
      return
    }
    const other: TrayRun = {
      ...loaded,
      tray: id,
      lane_set: loaded.trays.find((t) => t.id === id)?.lane_set ?? null,
    }
    const d = draftOf(other)
    setRun(other)
    setStart(d)
    h.load(d)
    setTray(id)
    setPicked(nobody)
  }

  const drop = (ids: readonly string[], to: CableTarget) => {
    const moving = ids.filter((id) => {
      const now = lies.get(id)
      return now?.section !== to.section || now.bundle !== to.bundle
    })
    if (moving.length)
      edit((d) => place(d, at, held, moving, to.section, to.bundle))
    setPicked(nobody)
    setWanted(to.section)
  }
  const automatic = () => {
    edit((d) => place(d, at, held, [...picked], null))
    setPicked(nobody)
  }
  const pick = useCallback(
    (ids: readonly string[], on: boolean) =>
      setPicked((was) => {
        const next = new Set(was)
        for (const id of ids)
          if (on) next.add(id)
          else next.delete(id)
        return next
      }),
    []
  )
  const point = useCallback((id: string | null) => {
    setHot(id)
    setHotBundle(null)
  }, [])

  const add = (back?: string) => {
    const res = addLane(draft, at, laid, back)
    if (!res) return void toast.info("There is no room for another lane.")
    edit(() => res.draft)
    setWanted(res.lane)
    if (!back) setAdded(res.lane)
  }
  const remove = () => {
    const res = removeLane(draft, at, lane.id)
    if (!res) return
    edit(() => res.draft)
    setWanted(res.next)
  }

  const groups = useMemo((): CableGroup[] => {
    const row = (id: string): ListCable[] => {
      const c = cables.get(id)
      const face = faces.get(id)
      if (!c || !face) return []
      return [
        {
          ...face,
          ends: [c.from, c.to].filter(Boolean).join(" to "),
          byHand: hand.has(id),
        },
      ]
    }
    const bundled = lane.lay === "round"
    const here = held[tray][lane.id]
    const rows = here.map((b): CableGroup => ({
      key: `${lane.id} ${b.number}`,
      bundle: bundled ? b : null,
      cables: b.cables.flatMap(row),
    }))
    if (!bundled) return rows
    // A named bundle stays when it is empty.
    const all = bundlesOf(held, lane.id)
    lane.bundles.forEach((b, i) => {
      if (b.name && !all.some((x) => x.number === i + 1))
        rows.push({
          key: `${lane.id} ${i + 1}`,
          bundle: { number: i + 1, name: b.name },
          cables: [],
        })
    })
    return rows.sort(
      (a, b) => (a.bundle?.number ?? 0) - (b.bundle?.number ?? 0)
    )
  }, [cables, faces, hand, held, lane, tray])

  const places = draft.lanes.length
    ? lanes.map((l) => {
        const all = new Map(bundlesOf(held, l.id).map((b) => [b.number, b]))
        return {
          id: l.id,
          name: l.name,
          bundles:
            l.lay !== "round"
              ? null
              : Array.from(
                  {
                    length: Math.max(l.bundles.length, 0, ...all.keys()),
                  },
                  (_, i) => ({
                    number: i + 1,
                    name: l.bundles[i]?.name ?? "",
                  })
                ).filter((b) => b.name || all.has(b.number)),
        }
      })
    : []

  const [width, side] = sizeOf(draft.trays[tray])
  const own = draft.trays[tray]
  const count = groups.reduce((n, g) => n + g.cables.length, 0)
  const others = othersOf(run, draft)
  const many = loaded.trays.length > 1
  const lit = useMemo(
    () =>
      hot
        ? new Set(
            run.trays.filter((t) => t.cables.includes(hot)).map((t) => t.id)
          )
        : nobody,
    [hot, run.trays]
  )
  // What a change goes to. Without lanes there is nothing to choose yet.
  const reached = useMemo(
    () =>
      canEdit && draft.lanes.length
        ? new Set(reach({ run, tray, scope }, draft))
        : nobody,
    [canEdit, run, tray, scope, draft]
  )
  const missing = draft.lanes.filter((l) => !lanes.some((x) => x.id === l.id))
  const pointed = hot ? cables.get(hot) : undefined
  const line = pointed
    ? pointed.hidden
      ? "Cable you may not view"
      : [
          pointed.label,
          [pointed.from, pointed.to].filter(Boolean).join(" to "),
          pointed.type,
          `${pointed.diameter_mm} mm`,
        ]
          .filter(Boolean)
          .join(", ")
    : (hotBundle ?? `${width} mm wide, ${side} mm high`)
  const scopeWord = SCOPES.find((s) => s.value === at.scope)?.label
  const name = run.trays.find((t) => t.id === tray)?.name || "tray"

  const keys = (e: React.KeyboardEvent) => {
    if (!(e.ctrlKey || e.metaKey) || e.altKey) return
    if ((e.target as Element).closest("input, textarea")) return
    const key = e.key.toLowerCase()
    if (key !== "z" && key !== "y") return
    // Not the plan's own undo behind it.
    e.preventDefault()
    e.stopPropagation()
    if (!canEdit) return
    if (key === "y" || e.shiftKey) h.redo()
    else h.undo()
    setPicked(nobody)
  }

  return (
    <div className="flex min-h-0 w-full flex-col gap-4" onKeyDown={keys}>
      <div className="flex min-h-7 items-center gap-2 pr-8">
        <DialogTitle className="mr-auto truncate">
          {onDone ? "Size and lanes" : `Lanes of ${name}`}
        </DialogTitle>
        {canEdit && (
          <>
            <PictureTip
              rows={START_ROWS}
              note="Start from replaces the lanes you have, and cables moved by hand."
            />
            <StartFromMenu
              hasLanes={draft.lanes.length > 0}
              onLanes={(from) => edit((d) => copyLanes(d, from))}
              onPreset={(kind) => edit((d) => startFrom(d, tray, kind))}
              onOtherRun={() => setCopying(true)}
              onSaveType={
                onDone
                  ? undefined
                  : () => {
                      const t = run.trays.find((x) => x.id === tray)
                      setSaving({
                        ...shapeOf(draft, tray),
                        kind: t?.kind ?? "",
                        color: t?.color ?? "",
                        level: t?.level ?? "overhead",
                        capacity: t?.capacity ?? null,
                      })
                    }
              }
            />
            <BarTip tip="Undo" shortcut="Ctrl Z">
              <Button
                variant="outline"
                size="icon-sm"
                aria-label="Undo"
                disabled={!h.canUndo}
                onClick={h.undo}
              >
                <Undo2 />
              </Button>
            </BarTip>
            <BarTip tip="Redo" shortcut="Ctrl Shift Z">
              <Button
                variant="outline"
                size="icon-sm"
                aria-label="Redo"
                disabled={!h.canRedo}
                onClick={h.redo}
              >
                <Redo2 />
              </Button>
            </BarTip>
            {missing.length ? (
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button variant="outline" size="sm">
                    <Plus className="h-3.5 w-3.5" /> Add lane
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" className="w-52">
                  {missing.map((l) => (
                    <DropdownMenuItem key={l.id} onSelect={() => add(l.id)}>
                      <span className="truncate">{l.name}</span>
                    </DropdownMenuItem>
                  ))}
                  <DropdownMenuSeparator />
                  <DropdownMenuItem onSelect={() => add()}>
                    New lane
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            ) : (
              <Button variant="outline" size="sm" onClick={() => add()}>
                <Plus className="h-3.5 w-3.5" /> Add lane
              </Button>
            )}
          </>
        )}
      </div>

      <div className="-mx-6 grid min-h-0 gap-4 overflow-y-auto overscroll-contain px-6">
        {many && (
          <div className="grid grid-cols-[minmax(0,1fr)_21rem] items-center gap-6 border-b border-border pb-4">
            <LaneRun
              trays={loaded.trays}
              current={tray}
              full={full}
              lit={lit}
              reached={reached}
              onPick={show}
            />
            <div className="grid gap-3">
              <FormCombobox
                label="Tray"
                hint={
                  loaded.hidden_tray_count
                    ? `${loaded.hidden_tray_count} more you may not view`
                    : undefined
                }
                value={tray}
                options={loaded.trays.map((t) => ({
                  value: t.id,
                  label: t.name || "Tray",
                  hint: full.has(t.id)
                    ? "Too full"
                    : !(t.id in draft.trays)
                      ? "Other lanes"
                      : draft.trays[t.id].lanes.length
                        ? "Differs"
                        : undefined,
                }))}
                onChange={(id) => id && show(id)}
              />
              {canEdit && draft.lanes.length > 0 && (
                <Field
                  label="Changes apply to"
                  infoSide="left"
                  info={
                    <PictureRows
                      rows={SCOPE_ROWS}
                      note="For sizes, lanes you add or remove, and cables you move. A lane's name, how its cables lie and which go there are the same on the whole run."
                    />
                  }
                  group
                >
                  <SegmentedTabs
                    label="Changes apply to"
                    items={SCOPES}
                    value={scope}
                    onValueChange={setScope}
                  />
                </Field>
              )}
            </div>
          </div>
        )}
        {canEdit && others.length > 0 && draft.lanes.length > 0 && (
          <Notice
            text={
              others.length === 1
                ? "1 tray of this run has other lanes."
                : `${others.length} trays of this run have other lanes.`
            }
            action="Use these lanes there too"
            onAction={() => edit((d) => joinAll(run, d))}
          />
        )}
        {canEdit && own.lanes.length > 0 && (
          <Notice
            text="This tray differs from the run."
            action="Use the run's lanes again"
            onAction={() => edit((d) => sameAsRun(d, [tray]))}
          />
        )}

        <div>
          <SectionView
            label={onDone ? "The tray from its end" : `${name} from its end`}
            caption={onDone ? (s) => `${Math.round(s.width)} mm` : undefined}
            width={width}
            height={side}
            sections={sections}
            faces={faces}
            current={lane.id}
            picked={picked}
            hot={hot}
            readOnly={!canEdit || !draft.lanes.length}
            onCurrent={setWanted}
            onPick={setPicked}
            onHot={(id, b) => {
              setHot(id)
              const ring =
                b &&
                laid
                  .find((l) => l.lane === b.section)
                  ?.rings.find((r) => r.number === b.bundle)
              setHotBundle(ring ? bundleName(ring) : null)
            }}
            onBorder={(i, want, step) =>
              edit((d) => moveBorder(d, at, laid, i, want), step)
            }
            onDropCables={drop}
            onDropBundle={(from, to) => {
              edit((d) =>
                moveBundle(
                  d,
                  at,
                  held,
                  from.section,
                  from.bundle,
                  to.section,
                  to.before
                )
              )
              setPicked(nobody)
              setWanted(to.section)
            }}
          />
          <p className="mt-1.5 truncate text-center text-xs text-muted-foreground">
            {line}
          </p>
        </div>

        <div
          className={cn(
            "grid gap-8 border-t border-border pt-4",
            !onDone && "grid-cols-2"
          )}
        >
          <div className="grid content-start gap-4">
            {draft.lanes.length > 0 && (
              <>
                <Head
                  title="Lane"
                  scope={many && !lane.optional ? "Whole run" : undefined}
                  action={
                    canEdit && (
                      <Button
                        variant="ghost"
                        size="sm"
                        disabled={lanes.length < 2}
                        onClick={remove}
                      >
                        <Trash2 className="h-3.5 w-3.5" /> Remove lane
                      </Button>
                    )
                  }
                />
                <fieldset disabled={!canEdit} className="min-w-0">
                  <LaneFields
                    key={lane.id}
                    lane={lane}
                    names={draft.lanes
                      .filter((l) => l.id !== lane.id)
                      .map((l) => l.name)}
                    focusName={added === lane.id}
                    onPatch={(patch) =>
                      edit((d) => patchLane(d, lane.id, patch))
                    }
                    onTakes={(kind, on) =>
                      edit((d) => setTakes(d, lane.id, kind, on))
                    }
                  />
                </fieldset>
              </>
            )}
            <Head title="Size" scope={many ? scopeWord : undefined} />
            <fieldset
              disabled={!canEdit}
              className="grid min-w-0 grid-cols-3 gap-4"
            >
              {draft.lanes.length > 0 && (
                <LaneInput
                  label="Lane width (mm)"
                  type="number"
                  min={5}
                  max={3000}
                  disabled={lanes.length < 2}
                  value={String(
                    Math.round(laid.find((l) => l.lane === lane.id)?.width ?? 0)
                  )}
                  onCommit={(v) => {
                    const wrong = lengthError(v, 5, 3000)
                    if (!wrong)
                      edit((d) => setWidth(d, at, laid, lane.id, Number(v)))
                    return wrong
                  }}
                />
              )}
              <LaneInput
                label="Tray width (mm)"
                type="number"
                min={20}
                max={3000}
                placeholder={String(TRAY_WIDTH_MM)}
                value={own.width_mm ? String(own.width_mm) : ""}
                onCommit={(v) => {
                  const wrong = v ? lengthError(v, 20, 3000) : undefined
                  if (!wrong)
                    edit((d) =>
                      setSize(d, at, "width_mm", v ? Number(v) : null)
                    )
                  return wrong
                }}
              />
              <LaneInput
                label="Side height (mm)"
                type="number"
                min={10}
                max={1000}
                placeholder={String(TRAY_SIDE_MM)}
                value={own.side_height_mm ? String(own.side_height_mm) : ""}
                onCommit={(v) => {
                  const wrong = v ? lengthError(v, 10, 1000) : undefined
                  if (!wrong)
                    edit((d) =>
                      setSize(d, at, "side_height_mm", v ? Number(v) : null)
                    )
                  return wrong
                }}
              />
            </fieldset>
            {lanes.length > 1 && (
              <FormCheckbox
                label="Metal dividers between the lanes"
                checked={lanes.slice(1).every((l) => l.divider)}
                disabled={!canEdit}
                onChange={(on) => edit((d) => setDividers(d, on))}
              />
            )}
          </div>

          {!onDone && (
            <div className="grid min-w-0 content-start gap-3">
              <Head
                title={
                  picked.size
                    ? `${picked.size} chosen`
                    : `${count} ${count === 1 ? "cable" : "cables"} in ${draft.lanes.length ? lane.name : name}`
                }
                info={
                  canEdit &&
                  draft.lanes.length > 0 && <PictureTip rows={MOVE_ROWS} />
                }
                action={
                  canEdit &&
                  draft.lanes.length > 0 && (
                    <MoveMenu
                      places={places}
                      disabled={!picked.size}
                      onMove={(to) => drop([...picked], to)}
                      onAutomatic={automatic}
                    />
                  )
                }
              />
              <CableList
                groups={groups}
                picked={picked}
                hot={hot}
                readOnly={!canEdit || !draft.lanes.length}
                empty="No cables here."
                onPick={pick}
                onHot={point}
                onRename={(n, text) =>
                  edit((d) => nameBundle(d, held, lane.id, n, text))
                }
              />
            </div>
          )}
        </div>
      </div>
      {onDone ? (
        <div className="flex justify-end gap-2 border-t border-border pt-4">
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button
            onClick={() => {
              onDone(shapeOf(draft, tray))
              onClose()
            }}
          >
            Done
          </Button>
        </div>
      ) : (
        canEdit && (
          <div className="flex items-center gap-2 border-t border-border pt-4">
            <p
              className="mr-auto truncate text-[13px] text-muted-foreground"
              aria-live="polite"
            >
              {outdated
                ? "These trays were changed since you opened them."
                : dirty && changed.length > 0
                  ? `Changes ${changed.length} ${changed.length === 1 ? "tray" : "trays"}`
                  : ""}
            </p>
            {outdated ? (
              <Button variant="outline" onClick={onReload}>
                Load them again
              </Button>
            ) : (
              <Button
                variant="outline"
                disabled={!dirty}
                onClick={() => {
                  edit(() => start)
                  setPicked(nobody)
                }}
              >
                Reset
              </Button>
            )}
            <Button
              disabled={!dirty || save.isPending || outdated}
              onClick={() => save.mutate()}
            >
              {save.isPending ? "Saving…" : "Save"}
            </Button>
          </div>
        )
      )}

      <CopyLanesDialog
        open={copying}
        own={run.lane_set}
        onOpenChange={setCopying}
        onCopy={(from) => edit((d) => copyLanes(d, from))}
      />
      <SaveTrayTypeDialog values={saving} onClose={() => setSaving(null)} />
      <LeaveGuardDialog
        blocker={leave}
        description="These lanes have unsaved changes."
      />
    </div>
  )
}

function Head({
  title,
  scope,
  info,
  action,
}: {
  title: string
  /** An (i) after the title. */
  info?: React.ReactNode
  /** How far a change below goes, where that is not obvious. */
  scope?: string
  action?: React.ReactNode
}) {
  return (
    <div className="flex h-7 items-center gap-2">
      <h3 className="truncate text-sm font-medium">{title}</h3>
      {info}
      {scope && (
        <span className="shrink-0 text-xs whitespace-nowrap text-muted-foreground">
          {scope}
        </span>
      )}
      <div className="ml-auto shrink-0">{action}</div>
    </div>
  )
}

function Notice({
  text,
  action,
  onAction,
}: {
  text: string
  action: string
  onAction: () => void
}) {
  return (
    <div className="flex items-center gap-3 text-[13px]">
      <span>{text}</span>
      <Button variant="outline" size="sm" onClick={onAction}>
        {action}
      </Button>
    </div>
  )
}
