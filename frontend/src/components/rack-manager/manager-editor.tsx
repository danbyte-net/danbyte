import { useCallback, useMemo, useRef, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useBlocker } from "@tanstack/react-router"
import { toast } from "sonner"

import { ApiError, api } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { CableList } from "@/components/cable-lay/cable-list"
import type { CableGroup, ListCable } from "@/components/cable-lay/cable-list"
import { Head, UndoRedo, undoKeys } from "@/components/cable-lay/editor-bar"
import { MoveMenu } from "@/components/cable-lay/move-menu"
import { PictureTip } from "@/components/cable-lay/picture-tip"
import { bundleName } from "@/components/cable-lay/places"
import type { CableFace, CableTarget } from "@/components/cable-lay/places"
import { SectionView } from "@/components/cable-lay/section-view"
import { useEditHistory } from "@/components/cable-lay/use-edit-history"
import { WriteGate } from "@/components/change-sets/write-gate"
import { EmptyState } from "@/components/empty-state"
import { FillBadge } from "@/components/fill-badge"
import { LeaveGuardDialog } from "@/components/leave-guard-dialog"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { pathwaysKey } from "@/components/rack-pathways-pane"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"

import {
  PANEL_MM,
  bundlesOf,
  byHand,
  cableOf,
  canLeave,
  draftOf,
  moveBundle,
  nameBundle,
  openingOf,
  openingSections,
  outSections,
  payload,
  spotOf,
  toAutomatic,
  toOpening,
  toWayOut,
  wayOutOf,
} from "./manager-edit"
import type { ManagerCables, ManagerDraft, WayOut } from "./manager-edit"
import { ARRANGE_ROWS } from "./manager-pictures"

const nobody: ReadonlySet<string> = new Set()
/** An opening narrower than this has no room for its name (mm). */
const NAMED_MM = 40

type Part = "top" | "bottom" | "out"

/** The cables in a horizontal cable manager: the opening each goes in by,
 * the way it leaves, and its bundle. */
export function ManagerEditorDialog({
  pathway,
  picture,
  canEdit,
  onClose,
}: {
  /** The manager's row; null: closed. */
  pathway: string | null
  /** Its front. */
  picture?: string | null
  canEdit: boolean
  onClose: () => void
}) {
  const read = useQuery({
    queryKey: ["manager-cables", pathway ?? ""],
    queryFn: () => api<ManagerCables>(`/api/rack-pathways/${pathway}/cables/`),
    enabled: !!pathway,
    // Read anew each time it is opened; not while somebody edits.
    gcTime: 0,
    staleTime: Infinity,
    refetchOnWindowFocus: false,
  })
  // What the editor holds: picked cables, which Esc lets go of first.
  const letGo = useRef<(() => boolean) | null>(null)
  return (
    <Dialog open={!!pathway} onOpenChange={(o) => !o && onClose()}>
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
        {read.data?.cables.length ? (
          <ManagerEditor
            key={read.data.version}
            m={read.data}
            picture={picture ?? null}
            canEdit={canEdit}
            letGo={letGo}
            onReload={() => void read.refetch()}
            onClose={onClose}
          />
        ) : (
          <>
            <DialogHeader>
              <DialogTitle>{read.data?.label ?? "Cables"}</DialogTitle>
            </DialogHeader>
            {read.isError ? (
              <QueryError error={read.error} />
            ) : read.data ? (
              <EmptyState title="No cables through it" />
            ) : (
              <Loading />
            )}
          </>
        )}
      </DialogContent>
    </Dialog>
  )
}

function ManagerEditor({
  m,
  picture,
  canEdit,
  letGo,
  onReload,
  onClose,
}: {
  m: ManagerCables
  picture: string | null
  canEdit: boolean
  letGo: React.RefObject<(() => boolean) | null>
  onReload: () => void
  onClose: () => void
}) {
  const qc = useQueryClient()
  const [start] = useState(() => draftOf(m))
  const h = useEditHistory<ManagerDraft>(start)
  const { draft, edit } = h
  const [picked, setPicked] = useState<ReadonlySet<string>>(nobody)
  const [wanted, setWanted] = useState<string | null>(null)
  const [hot, setHot] = useState<string | null>(null)
  const [hotBundle, setHotBundle] = useState<string | null>(null)
  const [outdated, setOutdated] = useState(false)

  const views = useMemo(
    () => ({
      top: openingSections(m, draft, "top"),
      bottom: openingSections(m, draft, "bottom"),
      out: outSections(m, draft),
    }),
    [m, draft]
  )
  const cables = useMemo(() => new Map(m.cables.map((c) => [c.id, c])), [m])
  const faces = useMemo(() => {
    const out = new Map<string, CableFace>()
    for (const c of m.cables)
      for (const at of ["A", "B", "out"] as const)
        out.set(spotOf(c.id, at), {
          id: spotOf(c.id, at),
          label: c.label,
          color: c.color || "var(--muted-foreground)",
          hidden: c.hidden,
        })
    return out
  }, [m])
  const hand = useMemo(() => byHand(m, draft), [m, draft])

  const all = [...views.top, ...views.bottom, ...views.out]
  const current =
    all.find((s) => s.id === wanted) ?? all.find((s) => s.cables.length)
  const part: Part = views.out.some((s) => s.id === current?.id)
    ? "out"
    : views.top.some((s) => s.id === current?.id)
      ? "top"
      : "bottom"

  const dirty = useMemo(
    () =>
      draft !== start &&
      JSON.stringify(payload(m, draft)) !== JSON.stringify(payload(m, start)),
    [m, draft, start]
  )
  const dirtyNow = useRef(false)
  dirtyNow.current = dirty
  // Closing takes `arrange` off the address, so the one guard asks for every
  // way out.
  const leave = useBlocker({
    shouldBlockFn: ({ current: now, next }) =>
      dirtyNow.current &&
      (next.pathname !== now.pathname ||
        (next.search as { arrange?: string }).arrange !==
          (now.search as { arrange?: string }).arrange),
    enableBeforeUnload: () => dirtyNow.current,
    withResolver: true,
  })

  const save = useMutation({
    mutationFn: () =>
      api<ManagerCables>(`/api/rack-pathways/${m.id}/cables/`, {
        method: "PUT",
        body: JSON.stringify(payload(m, draft)),
      }),
    onSuccess: () => {
      dirtyNow.current = false
      for (const queryKey of [
        pathwaysKey({ rackId: m.rack.id }),
        ["rack-scene", m.rack.id],
        ["cable-ways"],
      ])
        void qc.invalidateQueries({ queryKey })
      toast.success("Cables saved")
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

  const drop = (spots: readonly string[], to: CableTarget) => {
    const out = views.out.find((s) => s.id === to.section)
    if (!out) edit((d) => toOpening(m, d, spots, to.section))
    else {
      const way = to.section as WayOut
      const ids = spots.map(cableOf)
      const stay = ids.filter((id) => !canLeave(m, draft, way)(id))
      if (stay.length) {
        const c = cables.get(stay[0])
        toast.info(
          stay.length === 1 && c?.label
            ? `The route of ${c.label} was set by hand. Change it on the cable.`
            : "These cables have a route set by hand. Change it on the cable."
        )
      }
      // Dropped where they are: nothing to do.
      const ring = out.rings.find((r) => r.number === to.bundle)
      const now = new Set(
        bundlesOf(m, draft, way).find((b) => b.number === ring?.number)?.cables
      )
      const moving = ids.filter((id) => !now.has(id))
      if (moving.length)
        edit((d) => toWayOut(m, d, moving, way, to.bundle ?? "new"))
    }
    setPicked(nobody)
    setWanted(to.section)
  }
  const automatic = () => {
    edit((d) =>
      part === "out"
        ? toAutomatic(m, d, [...picked].map(cableOf))
        : toOpening(m, d, [...picked], null)
    )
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
  const point = useCallback((spot: string | null) => {
    setHot(spot)
    setHotBundle(null)
  }, [])
  const choose = (id: string) => {
    if (id !== current?.id) setPicked(nobody)
    setWanted(id)
  }

  const row = (spot: string): ListCable[] => {
    const c = cables.get(cableOf(spot))
    const face = faces.get(spot)
    if (!c || !face) return []
    const end = c.ends.find((e) => spotOf(c.id, e.end) === spot)
    return [
      {
        ...face,
        ends:
          part === "out"
            ? [c.from, c.to].filter(Boolean).join(" to ")
            : [end?.device, end?.port].filter(Boolean).join(" "),
        byHand: hand.has(spot),
      },
    ]
  }
  const groups: CableGroup[] = !current
    ? []
    : part === "out"
      ? bundlesOf(m, draft, current.id as WayOut).map((b) => ({
          key: `${current.id} ${b.id ?? b.number}`,
          bundle: b,
          cables: b.cables.flatMap((c) => row(spotOf(c, "out"))),
        }))
      : [
          {
            key: current.id,
            bundle: null,
            cables: current.cables.flatMap((c) => row(c.id)),
          },
        ]
  const count = current?.cables.length ?? 0
  const places =
    part === "out"
      ? views.out.map((s) => ({
          id: s.id,
          name: s.name,
          bundles: bundlesOf(m, draft, s.id as WayOut),
        }))
      : views[part].map((s) => ({ id: s.id, name: s.name, bundles: null }))

  const pointed = hot ? cables.get(cableOf(hot)) : undefined
  const line = pointed
    ? pointed.hidden
      ? "Cable you may not view"
      : [
          pointed.label,
          [pointed.from, pointed.to].filter(Boolean).join(" to "),
          pointed.type,
          `${pointed.diameter_mm} mm`,
          // Where it goes in and out, as the drawing shows one at a time.
          [
            ...pointed.ends.flatMap(
              (e) =>
                m.openings.find((o) => o.name === openingOf(pointed, e, draft))
                  ?.label ?? []
            ),
            m.ways_out.find((o) => o.way_out === wayOutOf(pointed, draft))
              ?.label ?? "",
          ]
            .filter(Boolean)
            .join(" → "),
        ]
          .filter(Boolean)
          .join(", ")
    : (hotBundle ?? " ")

  /** The cable under the pointer, where this view shows it. */
  const hotIn = (view: Part) => {
    if (!hot) return null
    const id = cableOf(hot)
    const spots = views[view].flatMap((s) => s.cables.map((c) => c.id))
    return spots.includes(hot)
      ? hot
      : (spots.find((s) => cableOf(s) === id) ?? null)
  }
  const shared = {
    faces,
    current: current?.id ?? null,
    readOnly: !canEdit,
    onCurrent: choose,
    onPick: setPicked,
    onDropCables: drop,
  }
  const slots = (side: "top" | "bottom") => {
    const sections = views[side]
    if (!sections.length) return null
    const deep = Math.max(
      ...m.openings.filter((o) => o.side === side).map((o) => o.depth_mm)
    )
    return (
      <SectionView
        {...shared}
        label={
          side === "top" ? "Openings at the top" : "Openings at the bottom"
        }
        width={PANEL_MM}
        height={deep}
        sections={sections}
        picked={part === side ? picked : nobody}
        hot={hotIn(side)}
        apart
        unnamed={sections.some((s) => s.width < NAMED_MM)}
        onHot={point}
      />
    )
  }

  return (
    <div
      className="flex min-h-0 w-full flex-col gap-4"
      onKeyDown={undoKeys(h, canEdit, () => setPicked(nobody))}
    >
      <div className="flex min-h-7 items-center gap-2 pr-8">
        <DialogTitle className="mr-auto truncate">
          Cables in {m.label}
        </DialogTitle>
        {canEdit && (
          <>
            <PictureTip
              rows={ARRANGE_ROWS}
              note="What you don't place goes by itself: in by the opening nearest to its port."
            />
            <UndoRedo history={h} />
          </>
        )}
      </div>

      <div className="-mx-6 grid min-h-0 gap-5 overflow-y-auto overscroll-contain px-6">
        {m.openings.length > 0 && (
          <section className="grid gap-1">
            <h3 className="text-sm font-medium">Openings</h3>
            {slots("top")}
            {picture && (
              <img
                src={picture}
                alt=""
                className="mx-6 w-[calc(100%-3rem)] rounded-sm bg-zinc-950"
              />
            )}
            {slots("bottom")}
          </section>
        )}
        {views.out.length > 0 && (
          <section className="grid gap-1">
            <h3 className="text-sm font-medium">Ways out</h3>
            <SectionView
              {...shared}
              label="Ways out"
              width={m.ways_out.reduce((a, o) => a + o.width_mm, 0)}
              height={Math.max(...m.ways_out.map((o) => o.height_mm))}
              sections={views.out}
              picked={part === "out" ? picked : nobody}
              hot={hotIn("out")}
              onHot={(spot, b) => {
                setHot(spot)
                const ring =
                  b &&
                  views.out
                    .find((s) => s.id === b.section)
                    ?.rings.find((r) => r.number === b.bundle)
                setHotBundle(ring ? bundleName(ring) : null)
              }}
              onDropBundle={(from, to) => {
                const ids =
                  bundlesOf(m, draft, from.section as WayOut).find(
                    (b) => b.number === from.bundle
                  )?.cables ?? []
                const way = to.section as WayOut
                if (ids.length && !ids.some(canLeave(m, draft, way)))
                  drop(
                    ids.map((id) => spotOf(id, "out")),
                    { section: way, bundle: "new" }
                  )
                else
                  edit((d) =>
                    moveBundle(
                      m,
                      d,
                      from.section as WayOut,
                      from.bundle,
                      way,
                      to.before
                    )
                  )
                setPicked(nobody)
                setWanted(to.section)
              }}
            />
          </section>
        )}
        <p className="truncate text-center text-xs text-muted-foreground">
          {line}
        </p>

        {current && (
          <div className="grid min-w-0 content-start gap-3 border-t border-border pt-4">
            <Head
              title={
                picked.size
                  ? `${picked.size} chosen`
                  : `${count} ${count === 1 ? "cable" : "cables"} in ${current.name}`
              }
              info={<FillBadge share={current.full / 100} />}
              action={
                canEdit && (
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
              readOnly={!canEdit}
              empty="No cables here."
              onPick={pick}
              onHot={point}
              onRename={(n, text) =>
                edit((d) => nameBundle(m, d, current.id as WayOut, n, text))
              }
            />
          </div>
        )}
      </div>

      {canEdit && (
        <div className="flex items-center gap-2 border-t border-border pt-4">
          <p
            className="mr-auto truncate text-[13px] text-muted-foreground"
            aria-live="polite"
          >
            {outdated && "This cable manager was changed since you opened it."}
          </p>
          <Button
            variant="outline"
            disabled={!hand.size}
            onClick={() => {
              edit((d) =>
                toAutomatic(
                  m,
                  toOpening(m, d, [...hand], null),
                  [...hand].map(cableOf)
                )
              )
              setPicked(nobody)
            }}
          >
            All automatic
          </Button>
          {outdated ? (
            <Button variant="outline" onClick={onReload}>
              Load it again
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
          <WriteGate writes="PUT /api/rack-pathways/{}/cables/">
            <Button
              disabled={!dirty || save.isPending || outdated}
              onClick={() => save.mutate()}
            >
              {save.isPending ? "Saving…" : "Save"}
            </Button>
          </WriteGate>
        </div>
      )}
      <LeaveGuardDialog
        blocker={leave}
        description="The cables have unsaved changes."
      />
    </div>
  )
}
