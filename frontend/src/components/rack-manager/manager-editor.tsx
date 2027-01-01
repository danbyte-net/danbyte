import { useCallback, useMemo, useRef, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useBlocker } from "@tanstack/react-router"
import { toast } from "sonner"

import { ApiError, api } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { CableList } from "@/components/cable-lay/cable-list"
import type { CableGroup, ListCable } from "@/components/cable-lay/cable-list"
import { Head, UndoRedo, undoKeys } from "@/components/cable-lay/editor-bar"
import { PictureTip } from "@/components/cable-lay/picture-tip"
import type { CableFace } from "@/components/cable-lay/places"
import { useEditHistory } from "@/components/cable-lay/use-edit-history"
import { WriteGate } from "@/components/change-sets/write-gate"
import { EmptyState } from "@/components/empty-state"
import { LeaveGuardDialog } from "@/components/leave-guard-dialog"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { pathwaysKey } from "@/components/rack-pathways-pane"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"

import type { Target } from "./manager-draw"
import {
  bundlesOf,
  byHand,
  canLeave,
  draftOf,
  dropOnOpening,
  endsIn,
  fullOf,
  moveBundle,
  nameBundle,
  openingOf,
  payload,
  toAutomatic,
  toInside,
  toOpening,
  toWayOut,
  wayOutOf,
} from "./manager-edit"
import type {
  ManagerCable,
  ManagerCables,
  ManagerDraft,
  WayOut,
} from "./manager-edit"
import { ARRANGE_ROWS } from "./manager-pictures"
import { ManagerView } from "./manager-view"
import { MoveCablesMenu } from "./move-cables-menu"

const nobody: ReadonlySet<string> = new Set()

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
  const [hot, setHot] = useState<string | null>(null)
  const [outdated, setOutdated] = useState(false)

  const cables = useMemo(() => new Map(m.cables.map((c) => [c.id, c])), [m])
  const faces = useMemo(
    () =>
      new Map<string, CableFace>(
        m.cables.map((c) => [
          c.id,
          {
            id: c.id,
            label: c.label,
            color: c.color || "#9ca3af",
            hidden: c.hidden,
          },
        ])
      ),
    [m]
  )
  const hand = useMemo(() => byHand(draft), [draft])
  const full = useMemo(() => fullOf(m, draft), [m, draft])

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

  const move = useCallback(
    (d: ManagerDraft, ids: readonly string[], to: Target) =>
      to.kind === "opening"
        ? dropOnOpening(m, d, ids, to.name)
        : to.bundle
          ? moveBundle(m, d, to.bundle.out, to.bundle.number, to.out)
          : // The ones that already leave there keep their bundle.
            toWayOut(
              m,
              d,
              ids.filter((id) => {
                const c = cables.get(id)
                return !!c && wayOutOf(c, d) !== to.out
              }),
              to.out,
              null
            ),
    [m, cables]
  )
  const leaveBy = (out: WayOut, bundle: number | "new" | null) => {
    const ids = [...picked]
    const stay = ids.filter((id) => !canLeave(m, draft, out)(id))
    if (stay.length) {
      const c = cables.get(stay[0])
      toast.info(
        stay.length === 1
          ? `${c?.label} can't leave there.`
          : `${stay.length} cables can't leave there.`
      )
    }
    edit((d) => toWayOut(m, d, ids, out, bundle))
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

  const labelOf = (name: string | null) =>
    m.openings.find((o) => o.name === name)?.label
  /** Its way in words: from its port to where it goes. */
  const wayOf = (c: ManagerCable) => {
    const at = c.ends.map((e) => ({
      port: [e.device, e.port].filter(Boolean).join(" "),
      gap: endsIn(c, draft).includes(e)
        ? labelOf(openingOf(c, e, draft))
        : undefined,
    }))
    const out = wayOutOf(c, draft)
    const [first, last] = [at.at(0), at.length > 1 ? at.at(-1) : undefined]
    const far = first && first.port.startsWith(c.from) ? c.to : c.from
    return [
      first?.port,
      first?.gap,
      out && m.ways_out.find((o) => o.way_out === out)?.label,
      last?.gap,
      last ? last.port : far,
    ]
      .filter(Boolean)
      .join(" → ")
  }
  const row = (id: string): ListCable[] => {
    const c = cables.get(id)
    const face = faces.get(id)
    return c && face ? [{ ...face, ends: wayOf(c), byHand: hand.has(id) }] : []
  }
  const inside = m.cables.filter((c) => !wayOutOf(c, draft))
  const groups: CableGroup[] = [
    {
      key: "in",
      bundle: null,
      place:
        inside.length < m.cables.length ? "Between the ports here" : undefined,
      cables: inside.flatMap((c) => row(c.id)),
    },
    ...m.ways_out.flatMap((o) =>
      bundlesOf(m, draft, o.way_out).map((b) => ({
        key: `${o.way_out} ${b.id ?? b.number}`,
        bundle: b,
        place: o.label,
        cables: b.cables.flatMap(row),
      }))
    ),
  ]
  const tooFull = [
    ...m.openings.map((o) => [o.name, o.label]),
    ...m.ways_out.map((o) => [o.way_out, o.label]),
  ]
    .filter(([id]) => (full.get(id) ?? 0) > 100)
    .map(([, label]) => label)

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

      <div className="-mx-6 grid min-h-0 gap-4 overflow-y-auto overscroll-contain px-6">
        <ManagerView
          m={m}
          draft={draft}
          picture={picture}
          faces={faces}
          full={full}
          picked={picked}
          hot={hot}
          readOnly={!canEdit}
          onPick={setPicked}
          onHot={setHot}
          move={move}
          onMove={(ids, to) => edit((d) => move(d, ids, to))}
        />
        <div className="grid min-w-0 content-start gap-3">
          <Head
            title={
              picked.size
                ? `${picked.size} chosen`
                : `${m.cables.length} ${m.cables.length === 1 ? "cable" : "cables"}`
            }
            info={
              tooFull.length > 0 && (
                <Badge variant="warning">Too full: {tooFull.join(", ")}</Badge>
              )
            }
            action={
              canEdit && (
                <MoveCablesMenu
                  m={m}
                  draft={draft}
                  picked={picked}
                  onOpening={(name) =>
                    edit((d) => toOpening(m, d, [...picked], name))
                  }
                  onOut={leaveBy}
                  onInside={() => edit((d) => toInside(m, d, [...picked]))}
                  onAutomatic={() =>
                    edit((d) => toAutomatic(m, d, [...picked]))
                  }
                />
              )
            }
          />
          <CableList
            groups={groups}
            picked={picked}
            hot={hot}
            readOnly={!canEdit}
            empty="No cables."
            onPick={pick}
            onHot={setHot}
            onRename={(n, text, group) =>
              edit((d) =>
                nameBundle(m, d, group.split(" ")[0] as WayOut, n, text)
              )
            }
          />
        </div>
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
              edit((d) => toAutomatic(m, d, [...hand]))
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
