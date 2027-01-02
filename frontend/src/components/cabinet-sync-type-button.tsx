import { useState } from "react"
import type { ReactNode } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { RefreshCw } from "lucide-react"
import { toast } from "sonner"

import { syncCabinetFromType } from "@/lib/api"
import type {
  Cabinet,
  CabinetSizes,
  CabinetSyncChanges,
  CabinetSyncDiff,
  DinProfile,
} from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { cabinetTypeLabel, invalidateCabinetViews } from "@/lib/cabinets"
import { PROFILE_LABELS } from "@/lib/din-geometry"
import { invalidateObjectQueries } from "@/lib/save-object"
import { useMe } from "@/lib/use-me"
import { OutsideSet } from "@/components/change-sets/outside-set"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { DropdownMenuItem } from "@/components/ui/dropdown-menu"

const SIZE_LABEL: Record<keyof CabinetSizes, string> = {
  inner_width_mm: "Plate width",
  inner_height_mm: "Plate height",
  outer_width_mm: "Outer width",
  outer_height_mm: "Outer height",
  outer_depth_mm: "Outer depth",
}

type SetKind = "rails" | "ducts" | "holes"
type Kind = "sizes" | SetKind
type Value = number | string | boolean | null

/** The sets a type gives its cabinets, and what each field of one is called. */
const SETS: { kind: SetKind; title: string; fields: Record<string, string> }[] =
  [
    {
      kind: "rails",
      title: "Rails",
      fields: {
        profile: "profile",
        x_mm: "left end",
        y_mm: "centreline",
        length_mm: "length",
      },
    },
    {
      kind: "ducts",
      title: "Ducts",
      fields: {
        orientation: "direction",
        x_mm: "left",
        y_mm: "top",
        length_mm: "length",
        width_mm: "width",
        depth_mm: "depth",
        slotted: "slotted",
        lid: "lid",
      },
    },
    {
      kind: "holes",
      title: "Holes",
      fields: {
        side: "side",
        shape: "shape",
        along_mm: "along",
        across_mm: "across",
        width_mm: "width",
        height_mm: "height",
      },
    },
  ]

const mm = (v: Value) => (v == null ? "-" : `${v} mm`)

const shown = (field: string, v: Value) =>
  typeof v === "boolean"
    ? v
      ? "Yes"
      : "No"
    : field.endsWith("_mm")
      ? mm(v)
      : field === "profile"
        ? ((PROFILE_LABELS[v as DinProfile] as string | undefined) ?? String(v))
        : String(v ?? "-").replace(/^./, (c) => c.toUpperCase())

/**
 * Re-align a cabinet with its type - the cabinet twin of the rack's Sync
 * type. Dry run first: the dialog shows the sizes that differ and the rails,
 * ducts and holes the type would add or move before anything is written. Any
 * the type does not name are reported and left alone; a sync never removes one. A
 * move the devices on a rail would not survive is listed as blocked, with
 * the reason, and skipped.
 */
export function useCabinetSyncType(cabinet: Cabinet) {
  const qc = useQueryClient()
  const { canDo } = useMe()
  const [diff, setDiff] = useState<CabinetSyncDiff | null>(null)
  const [off, setOff] = useState<ReadonlySet<Kind>>(new Set())

  const check = useMutation({
    mutationFn: () => syncCabinetFromType(cabinet.id),
    onSuccess: (r) => {
      setOff(new Set())
      setDiff(r.diff)
    },
    onError: (err) => apiErrorToast(err),
  })

  const apply = useMutation({
    mutationFn: (parts: Record<Kind, boolean>) =>
      syncCabinetFromType(cabinet.id, { apply: true, ...parts }),
    onSuccess: (_r, parts) => {
      invalidateCabinetViews(qc)
      invalidateObjectQueries(qc, cabinet.id)
      const sized = parts.sizes ? Object.keys(diff?.sizes ?? {}).length : 0
      const sets = SETS.flatMap(({ kind }) =>
        parts[kind] && diff?.[kind] ? [diff[kind]] : []
      )
      const added = sets.flatMap((p) => p.add)
      const moved = sets.flatMap((p) => p.update.map((u) => u.label))
      const done = [
        added.length ? `added ${added.join(", ")}` : "",
        moved.length ? `moved ${moved.join(", ")}` : "",
        sized ? `${sized} size${sized === 1 ? "" : "s"}` : "",
      ].filter(Boolean)
      toast.success(
        done.length ? `Synced - ${done.join(" · ")}` : "Nothing to change"
      )
      setDiff(null)
    },
    onError: (err) => apiErrorToast(err),
  })

  if (!cabinet.cabinet_type || !canDo("cabinet", "change"))
    return { item: null, dialog: null }

  const sizes = Object.entries(diff?.sizes ?? {}) as [
    keyof CabinetSizes,
    { cabinet: number | null; type: number | null },
  ][]
  const sets = SETS.map((s) => ({
    ...s,
    add: diff?.[s.kind]?.add ?? [],
    update: diff?.[s.kind]?.update ?? [],
    blocked: diff?.[s.kind]?.blocked ?? [],
    extra: diff?.[s.kind]?.extra ?? [],
  }))
  const blocked = sets.flatMap((s) => s.blocked.map((b) => ({ ...b, set: s })))
  const extra = sets.flatMap((s) => s.extra)
  const hasSizes = sizes.length > 0
  const differ: Kind[] = [
    ...(hasSizes ? ["sizes" as const] : []),
    ...sets
      .filter((s) => s.add.length > 0 || s.update.length > 0)
      .map((s) => s.kind),
  ]
  // Nothing to apply - which is not the same as matching the type while a
  // blocked move is outstanding.
  const inStep = differ.length === 0
  // More than one part differs: each can be left out.
  const pick = differ.length > 1
  const isOn = (k: Kind) => differ.includes(k) && (!pick || !off.has(k))
  const tick = (k: Kind) =>
    pick
      ? {
          checked: !off.has(k),
          onCheckedChange: (v: boolean) =>
            setOff((o) => {
              const next = new Set(o)
              if (v) next.delete(k)
              else next.add(k)
              return next
            }),
        }
      : {}
  /** The fields that differ, each on its line. */
  const changesOf = (
    label: string,
    fields: Record<string, string>,
    changes: CabinetSyncChanges,
    kept?: boolean
  ) =>
    Object.entries(fields).flatMap(([field, name]) =>
      field in changes
        ? [
            <Change
              key={`${label}-${field}`}
              label={`${label} ${name}`}
              from={shown(field, changes[field].cabinet)}
              to={shown(field, changes[field].type)}
              kept={kept}
            />,
          ]
        : []
    )

  const close = () => {
    if (!apply.isPending) setDiff(null)
  }

  // The item goes in the detail header's More menu (#507); the dialog
  // outside it, as the menu unmounts its items when it closes.
  const item = (
    <OutsideSet what="A sync from the type" className="block [&>*]:w-full">
      {(blocked) => (
        <DropdownMenuItem
          disabled={blocked || check.isPending}
          onSelect={() => check.mutate()}
        >
          <RefreshCw className="h-3.5 w-3.5" />
          {check.isPending ? "Checking…" : "Sync from type"}
        </DropdownMenuItem>
      )}
    </OutsideSet>
  )
  const dialog = (
    <Dialog open={!!diff} onOpenChange={(o) => !o && close()}>
      <DialogContent size="lg">
        <DialogHeader>
          <DialogTitle>
            Sync with {cabinetTypeLabel(cabinet.cabinet_type)}
          </DialogTitle>
        </DialogHeader>

        <div className="grid gap-4 text-sm">
          {inStep && blocked.length === 0 && (
            <p className="text-muted-foreground">
              This cabinet matches its type.
            </p>
          )}

          {hasSizes && (
            <Part title="Sizes" {...tick("sizes")}>
              {sizes.map(([field, v]) => (
                <Change
                  key={field}
                  label={SIZE_LABEL[field]}
                  from={mm(v.cabinet)}
                  to={mm(v.type)}
                />
              ))}
            </Part>
          )}

          {sets.map(
            ({ kind, title, fields, add, update }) =>
              differ.includes(kind) && (
                <Part key={kind} title={title} {...tick(kind)}>
                  {add.length > 0 && (
                    <div className="flex items-baseline gap-2">
                      <span className="min-w-28 text-muted-foreground">
                        Add
                      </span>
                      <span>{add.join(", ")}</span>
                    </div>
                  )}
                  {update.flatMap((u) => changesOf(u.label, fields, u.changes))}
                </Part>
              )
          )}

          {blocked.length > 0 && (
            <Part title="Blocked, kept">
              {blocked.map((b) => (
                <div
                  key={`${b.set.kind}-${b.label}`}
                  data-blocked={b.label}
                  className="grid"
                >
                  {Object.keys(b.changes).length > 0
                    ? changesOf(b.label, b.set.fields, b.changes, true)
                    : b.label}
                  <p className="text-xs text-amber-700 dark:text-amber-400">
                    {b.reason}
                  </p>
                </div>
              ))}
            </Part>
          )}

          {extra.length > 0 && (
            <Part title="Not on the type, kept">
              <span>{extra.join(", ")}</span>
            </Part>
          )}
        </div>

        <DialogFooter>
          <Button variant="ghost" onClick={close} disabled={apply.isPending}>
            {inStep ? "Close" : "Cancel"}
          </Button>
          {!inStep && (
            <Button
              disabled={apply.isPending || !differ.some(isOn)}
              onClick={() =>
                apply.mutate({
                  sizes: isOn("sizes"),
                  rails: isOn("rails"),
                  ducts: isOn("ducts"),
                  holes: isOn("holes"),
                })
              }
            >
              {apply.isPending ? "Applying…" : "Apply"}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
  return { item, dialog }
}

/** One part of the difference, under its heading; with `checked`, the
 * heading carries the box that leaves the part out. */
function Part({
  title,
  checked,
  onCheckedChange,
  children,
}: {
  title: string
  checked?: boolean
  onCheckedChange?: (v: boolean) => void
  children: ReactNode
}) {
  const heading = (
    <span className="text-[10px] font-medium tracking-[0.08em] whitespace-nowrap text-muted-foreground uppercase">
      {title}
    </span>
  )
  return (
    <div className="grid gap-1">
      {checked === undefined ? (
        heading
      ) : (
        <label className="flex cursor-pointer items-center gap-2">
          <Checkbox
            checked={checked}
            onCheckedChange={(v) => onCheckedChange?.(!!v)}
            aria-label={`Apply ${title.toLowerCase()}`}
          />
          {heading}
        </label>
      )}
      {children}
    </div>
  )
}

/** "Plate width   500 mm → 525 mm", the old value struck through - or,
 * `kept`, the old value standing and the type's muted. */
function Change({
  label,
  from,
  to,
  kept,
}: {
  label: string
  from: string
  to: string
  kept?: boolean
}) {
  return (
    <div className="flex items-baseline gap-2">
      <span className="min-w-28 whitespace-nowrap text-muted-foreground">
        {label}
      </span>
      <span className={kept ? "num" : "num text-muted-foreground line-through"}>
        {from}
      </span>
      <span className={kept ? "num text-muted-foreground" : "num"}>→ {to}</span>
    </div>
  )
}
