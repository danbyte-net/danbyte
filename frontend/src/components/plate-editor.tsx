import { useRef, useState } from "react"
import type { ReactNode } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Plus } from "lucide-react"
import { toast } from "sonner"

import { ApiError, itemErrors, savePlate } from "@/lib/api"
import type {
  CabinetDuct,
  CabinetHole,
  CabinetSizes,
  Device,
  DinRail,
  PlateWrite,
} from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { invalidateCabinetViews, plateSize } from "@/lib/cabinets"
import {
  deviceBody,
  newRail,
  parseRailDraft,
  railErrors,
} from "@/lib/din-geometry"
import type { RailDraft, RailGeometry } from "@/lib/din-geometry"
import {
  dragHole,
  ductDraft,
  ductErrors,
  ductRect,
  hasErrors,
  holeDraft,
  holeErrors,
  newDuct,
  newHole,
  parseDuct,
  parseHole,
  placeDuct,
  railRect,
} from "@/lib/plate-parts"
import type { PartErrors, PlateBody } from "@/lib/plate-parts"
import { invalidateObjectQueries } from "@/lib/save-object"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { CabinetElevation } from "@/components/cabinet-elevation"
import { DuctRows, HoleRows, RailRows } from "@/components/plate-rows"
import { SegmentedTabs } from "@/components/segmented-tabs"

// The plate builder (#277), for a cabinet and a cabinet type alike: its DIN
// rails, wiring ducts and cable holes, one row each, beside the plate drawn to
// scale, where each can also be dragged or nudged. The server's rules run as
// you type (lib/din-geometry.ts, lib/plate-parts.ts), and Save writes each set
// that changed as a whole - kept rows by id, new ones without, and any left
// out removed.

/** What is fixed in a cabinet, as the editor and the drawings take it. */
export interface PlateParts {
  rails: DinRail[]
  ducts: CabinetDuct[]
  holes: CabinetHole[]
}

export interface PlateEditorProps extends PlateParts {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** The parent's detail endpoint: `/api/cabinets/<id>/` or
   * `/api/cabinet-types/<id>/`. */
  endpoint: string
  /** A cabinet type keeps its sets as templates, under their own names. */
  template?: boolean
  title: string
  /** The plate, and the box around it. */
  sizes: CabinetSizes
  /** The devices on a cabinet's rails: a duct can't lie over them. */
  devices?: Device[]
  /** The tab it opens on. */
  startOn?: PartKind
}

export type PartKind = "rails" | "ducts" | "holes"
const KINDS: PartKind[] = ["rails", "ducts", "holes"]
const TEMPLATE_KEYS = {
  rails: "rail_templates",
  ducts: "duct_templates",
  holes: "hole_templates",
} as const
const WORDS = {
  rails: { one: "rail", title: "Rails" },
  ducts: { one: "duct", title: "Ducts" },
  holes: { one: "hole", title: "Holes" },
} as const

/** A row of the editor: what was typed, under the saved part's id, or a local
 * key while it is new. */
export type PartRow<D> = D & { key: string; id?: string }

interface Parsed<G> {
  part: G | null
  errors: PartErrors
}

const draftOfRail = (r: RailGeometry): RailDraft => ({
  label: r.label,
  profile: r.profile,
  x_mm: String(r.x_mm),
  y_mm: String(r.y_mm),
  length_mm: String(r.length_mm),
})
const parseRail = (d: RailDraft): Parsed<RailGeometry> => {
  const { rail, errors } = parseRailDraft(d)
  return { part: rail, errors }
}

/** One set's rows, with the server's answer to the last save. */
function useRows<G extends { label: string }, D extends { label: string }>(
  kind: PartKind,
  saved: (G & { id: string })[],
  draftOf: (g: G) => D,
  parse: (d: D) => Parsed<G>
) {
  const [rows, setRows] = useState<PartRow<D>[]>(() =>
    saved.map((p) => ({ ...draftOf(p), key: p.id, id: p.id }))
  )
  const [server, setServer] = useState<Record<string, PartErrors>>({})
  const nextKey = useRef(0)
  const body = (list: PartRow<D>[]) =>
    list.map((r) => {
      const { part } = parse(r)
      return { ...(r.id ? { id: r.id } : {}), ...(part as G) }
    })
  const [initial] = useState(() => JSON.stringify(body(rows)))

  const parsed = rows.map(parse)
  const labels = rows.map((r) => r.label)
  const forget = (key: string) =>
    setServer((s) =>
      Object.fromEntries(Object.entries(s).filter(([k]) => k !== key))
    )
  return {
    kind,
    rows,
    labels,
    /** The rows whose numbers read, for the other sets to mind. */
    parts: parsed.flatMap((p, i) =>
      p.part ? [{ ...p.part, key: rows[i].key, id: rows[i].id }] : []
    ),
    /** Each row's own errors, then the set's rules over the rows that are
     * fine - the order the server runs them in. */
    check: (rules: (parts: G[]) => PartErrors[]) => {
      const errors = parsed.map((p) => ({ ...p.errors }))
      const fine = parsed.flatMap((p, i) =>
        p.part && !hasErrors(p.errors) ? [{ i, part: p.part }] : []
      )
      rules(fine.map((f) => f.part)).forEach((e, j) => {
        errors[fine[j].i] = merged(errors[fine[j].i], e)
      })
      return errors
    },
    server,
    setServer,
    update: (key: string, patch: Partial<D>) => {
      setRows((rs) => rs.map((r) => (r.key === key ? { ...r, ...patch } : r)))
      forget(key)
    },
    remove: (key: string) => {
      setRows((rs) => rs.filter((r) => r.key !== key))
      forget(key)
    },
    add: (part: G) => {
      nextKey.current += 1
      const key = `new-${kind}-${nextKey.current}`
      setRows((rs) => [...rs, { ...draftOf(part), key }])
      return key
    },
    body: () => body(rows),
    changed: () =>
      parsed.some((p) => !p.part) || JSON.stringify(body(rows)) !== initial,
  }
}

export function PlateEditor(props: PlateEditorProps) {
  // Mounted per opening, so each one starts from the plate as it is.
  if (!props.open) return null
  return <PlateEditorDialog {...props} />
}

function PlateEditorDialog({
  onOpenChange,
  endpoint,
  template = false,
  title,
  sizes,
  devices = [],
  startOn = "rails",
  ...saved
}: PlateEditorProps) {
  const qc = useQueryClient()
  const width = sizes.inner_width_mm
  const height = sizes.inner_height_mm
  const [tab, setTab] = useState<PartKind>(startOn)
  const [selected, setSelected] = useState<string | null>(null)
  const [general, setGeneral] = useState<string[]>([])
  const sent = useRef<Partial<Record<PartKind, string[]>>>({})

  const rails = useRows("rails", saved.rails, draftOfRail, parseRail)
  const ducts = useRows("ducts", saved.ducts, ductDraft, parseDuct)
  const holes = useRows("holes", saved.holes, holeDraft, parseHole)
  const sets = { rails, ducts, holes }

  // The devices where their rails are in the editor: they move along.
  const bodies: PlateBody[] = devices.flatMap((d) => {
    const rail = rails.parts.find((r) => r.id && r.id === d.din_rail?.id)
    const b = rail && deviceBody(rail, d.din_offset_mm, d.device_type)
    return b
      ? [{ name: d.name, rect: { x: b.x, y: b.y, w: b.width, h: b.height } }]
      : []
  })

  const own = {
    rails: rails.check((p) => railErrors(p, width, height)),
    ducts: ducts.check((p) => ductErrors(p, sizes, rails.parts, bodies)),
    holes: holes.check((p) => holeErrors(p, sizes)),
  }
  const errors = {
    rails: withServer(rails, own.rails),
    ducts: withServer(ducts, own.ducts),
    holes: withServer(holes, own.holes),
  }
  const invalid = (kind: PartKind, key: string) =>
    hasErrors(errors[kind][sets[kind].rows.findIndex((r) => r.key === key)])
  const blocked = KINDS.some((k) => own[k].some(hasErrors))
  /** What is wrong in the lists that are not shown: a rail moved under a
   * duct is the duct's error. */
  const elsewhere = KINDS.filter((k) => k !== tab).flatMap((k) =>
    sets[k].rows.flatMap((r, i) => {
      const messages = Object.values(errors[k][i]).flatMap((m) => m ?? [])
      return messages.length
        ? [`${WORDS[k].title.slice(0, -1)} ${r.label}: ${messages.join(" ")}`]
        : []
    })
  )

  const save = useMutation({
    mutationFn: (body: PlateWrite) => savePlate<{ id: string }>(endpoint, body),
    onSuccess: (r) => {
      invalidateCabinetViews(qc)
      invalidateObjectQueries(qc, r.id)
      toast.success("Plate saved")
      onOpenChange(false)
    },
    onError: (err) => {
      const answer = readServerErrors(err, template, sent.current)
      for (const k of KINDS) sets[k].setServer(answer.byKind[k])
      setGeneral(answer.general)
      const wrong = KINDS.find((k) => Object.keys(answer.byKind[k]).length)
      if (wrong) setTab(wrong)
      if (!answer.mapped) apiErrorToast(err)
    },
  })

  const close = () => {
    if (!save.isPending) onOpenChange(false)
  }

  /** A part picked on the drawing shows its row. */
  const select = (key: string | null) => {
    setSelected(key)
    const kind = KINDS.find((k) => sets[k].rows.some((r) => r.key === key))
    if (kind) setTab(kind)
  }

  const add = () => {
    setSelected(
      tab === "rails"
        ? rails.add(
            newRail(rails.parts, width, height, { labels: rails.labels })
          )
        : tab === "ducts"
          ? ducts.add(
              newDuct(ducts.parts, sizes, rails.parts, bodies, ducts.labels)
            )
          : holes.add(newHole(holes.parts, sizes, holes.labels))
    )
  }

  const submit = () => {
    if (blocked || save.isPending) return
    // Only what changed: nothing else to check, and nothing for the change log.
    const changed = KINDS.filter((k) => sets[k].changed())
    if (changed.length === 0) {
      onOpenChange(false)
      return
    }
    sent.current = Object.fromEntries(
      changed.map((k) => [k, sets[k].rows.map((r) => r.key)])
    )
    setGeneral([])
    save.mutate(
      Object.fromEntries(
        changed.map((k) => [template ? TEMPLATE_KEYS[k] : k, sets[k].body()])
      )
    )
  }

  const rowProps = <K extends PartKind>(kind: K) => ({
    errors: errors[kind],
    selected,
    onSelect: setSelected,
    onRemove: (key: string) => {
      sets[kind].remove(key)
      if (selected === key) setSelected(null)
    },
  })
  const lists: Record<PartKind, ReactNode> = {
    rails: (
      <RailRows
        rows={rails.rows}
        onChange={rails.update}
        {...rowProps("rails")}
      />
    ),
    ducts: (
      <DuctRows
        rows={ducts.rows}
        sizes={sizes}
        onChange={ducts.update}
        {...rowProps("ducts")}
      />
    ),
    holes: (
      <HoleRows
        rows={holes.rows}
        sizes={sizes}
        onChange={holes.update}
        {...rowProps("holes")}
      />
    ),
  }

  return (
    <Dialog open onOpenChange={(o) => !o && close()}>
      <DialogContent size="6xl">
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription className="num">
            Plate {plateSize(sizes)}
          </DialogDescription>
        </DialogHeader>

        <form
          noValidate
          onSubmit={(e) => {
            e.preventDefault()
            submit()
          }}
          className="grid gap-6"
        >
          <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_20rem]">
            <div className="grid min-w-0 content-start gap-2">
              <SegmentedTabs<PartKind>
                label="Parts of the plate"
                value={tab}
                onValueChange={setTab}
                items={KINDS.map((k) => ({
                  value: k,
                  label: WORDS[k].title,
                  count: sets[k].rows.length,
                }))}
              />
              {general.length + elsewhere.length > 0 && (
                <div className="grid gap-0.5" data-testid="plate-errors">
                  {[...general, ...elsewhere].map((m) => (
                    <p key={m} className="text-[11px] text-destructive">
                      {m}
                    </p>
                  ))}
                </div>
              )}
              {sets[tab].rows.length > 0 ? (
                <div className="overflow-x-auto">{lists[tab]}</div>
              ) : (
                <p className="text-xs text-muted-foreground">
                  No {WORDS[tab].one}s yet.
                </p>
              )}
              <div>
                <Button type="button" size="sm" variant="outline" onClick={add}>
                  <Plus className="h-3.5 w-3.5" /> Add {WORDS[tab].one}
                </Button>
              </div>
            </div>

            <div className="order-first min-w-0 lg:order-none">
              <div className="rounded-lg border border-border bg-card p-3">
                <CabinetElevation
                  width={width}
                  height={height}
                  outerWidth={sizes.outer_width_mm}
                  outerHeight={sizes.outer_height_mm}
                  rails={rails.parts.map((r) => ({
                    ...r,
                    invalid: invalid("rails", r.key),
                  }))}
                  ducts={ducts.parts.map((d) => ({
                    ...d,
                    invalid: invalid("ducts", d.key),
                  }))}
                  holes={holes.parts.map((h) => ({
                    ...h,
                    invalid: invalid("holes", h.key),
                  }))}
                  selected={selected}
                  onSelect={select}
                  onMove={(key, at) =>
                    rails.update(key, {
                      x_mm: String(at.x_mm),
                      y_mm: String(at.y_mm),
                    })
                  }
                  onMoveDuct={(key, x, y, snap) => {
                    const d = ducts.parts.find((p) => p.key === key)
                    if (!d) return
                    const others = [
                      ...rails.parts.map(railRect),
                      ...bodies.map((b) => b.rect),
                      ...ducts.parts.filter((p) => p.key !== key).map(ductRect),
                    ]
                    const at = placeDuct(d, x, y, sizes, others, snap)
                    ducts.update(key, {
                      x_mm: String(at.x_mm),
                      y_mm: String(at.y_mm),
                    })
                  }}
                  onMoveHole={(key, dx, dy) => {
                    const h = holes.parts.find((p) => p.key === key)
                    if (!h) return
                    const at = dragHole(h, dx, dy, sizes)
                    holes.update(key, {
                      along_mm: String(at.along_mm),
                      across_mm: String(at.across_mm),
                    })
                  }}
                  className="max-h-[60vh]"
                >
                  {/* The devices, faint: what a duct has to clear. */}
                  {bodies.map((b) => (
                    <rect
                      key={b.name}
                      x={b.rect.x}
                      y={b.rect.y}
                      width={b.rect.w}
                      height={b.rect.h}
                      strokeWidth={1}
                      vectorEffect="non-scaling-stroke"
                      className="pointer-events-none fill-muted-foreground/10 stroke-muted-foreground/30"
                    />
                  ))}
                </CabinetElevation>
              </div>
            </div>
          </div>

          <DialogFooter>
            <Button
              type="button"
              variant="ghost"
              onClick={close}
              disabled={save.isPending}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={blocked || save.isPending}>
              {save.isPending ? "Saving…" : "Save changes"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

function merged(a: PartErrors, b: PartErrors): PartErrors {
  const out = { ...a }
  for (const [f, messages] of Object.entries(b))
    if (messages?.length)
      out[f] = [...new Set([...(out[f] ?? []), ...messages])]
  return out
}

const withServer = (
  set: { rows: { key: string }[]; server: Record<string, PartErrors> },
  own: PartErrors[]
) =>
  set.rows.map((r, i) =>
    merged(own[i], (set.server[r.key] as PartErrors | undefined) ?? {})
  )

const messagesIn = (v: unknown): string[] =>
  typeof v === "string"
    ? [v]
    : Array.isArray(v)
      ? v.flatMap(messagesIn)
      : v && typeof v === "object"
        ? Object.values(v).flatMap(messagesIn)
        : []

/** A refused save, mapped back. Errors per row land on the rows they were
 * sent as, by position; a plain message in a list (a rail that still carries
 * devices), a plate size and a `detail` are about the whole, and go above the
 * rows. `mapped` is false for an answer of any other shape. */
function readServerErrors(
  err: unknown,
  template: boolean,
  sent: Partial<Record<PartKind, string[]>>
) {
  const byKind: Record<PartKind, Record<string, PartErrors>> = {
    rails: {},
    ducts: {},
    holes: {},
  }
  const general: string[] = []
  const body = err instanceof ApiError ? err.body : null
  if (!body || typeof body !== "object" || Array.isArray(body))
    return { byKind, general, mapped: false }
  for (const [field, value] of Object.entries(body)) {
    const kind = KINDS.find((k) => field === (template ? TEMPLATE_KEYS[k] : k))
    // Per row: DRF's dict keyed by position, or a list in the order sent.
    const items = kind
      ? (itemErrors(value) ?? (Array.isArray(value) ? value : null))
      : null
    if (!kind || !items) {
      general.push(...messagesIn(value))
      continue
    }
    items.forEach((item: unknown, i) => {
      const key = sent[kind]?.[i]
      if (typeof item === "string") general.push(item)
      else if (item && typeof item === "object" && key)
        byKind[kind][key] = item as PartErrors
    })
  }
  return {
    byKind,
    general: [...new Set(general)],
    mapped:
      general.length > 0 ||
      KINDS.some((k) => Object.values(byKind[k]).some(hasErrors)),
  }
}
