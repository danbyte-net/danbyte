import type { ReactNode } from "react"
import { Trash2 } from "lucide-react"

import type {
  CabinetDuct,
  CabinetHole,
  CabinetHoleSide,
  CabinetSizes,
  DinProfile,
} from "@/lib/api"
import { DIN_PROFILES, PROFILE_LABELS } from "@/lib/din-geometry"
import type { RailDraft } from "@/lib/din-geometry"
import {
  HOLE_SIDES,
  moveHoleTo,
  parseDuct,
  parseHole,
  turnDuct,
} from "@/lib/plate-parts"
import type { DuctDraft, HoleDraft, PartErrors } from "@/lib/plate-parts"
import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { PictureTip } from "@/components/cable-lay/picture-tip"
import type { PartRow } from "@/components/plate-editor"
import {
  DISTANCE_PICTURES,
  DUCT_PICTURES,
  SHAPE_PICTURES,
  SIDE_PICTURES,
} from "@/components/plate-pictures"

// The plate editor's lists: one row per rail, duct or hole, its inputs in
// columns and its messages under them.

interface RowsProps<D> {
  rows: PartRow<D>[]
  errors: PartErrors[]
  selected: string | null
  onSelect: (key: string) => void
  onChange: (key: string, patch: Partial<D>) => void
  onRemove: (key: string) => void
}

const GRID = {
  rail: "min-w-[35rem] grid-cols-[minmax(5rem,1fr)_6.5rem_6rem_6.5rem_6rem_2rem]",
  duct: "min-w-[45.75rem] grid-cols-[minmax(4rem,1fr)_6.75rem_repeat(5,4.75rem)_2.75rem_2rem_2rem]",
  hole: "min-w-[46rem] grid-cols-[minmax(5rem,1fr)_6rem_7.25rem_5.5rem_6rem_5.25rem_5.25rem_2rem]",
}

function Rows<D extends { label: string }>({
  kind,
  heads,
  cells,
  rows,
  errors,
  selected,
  onSelect,
  onChange,
  onRemove,
}: RowsProps<D> & {
  kind: keyof typeof GRID
  heads: ReactNode[]
  /** The inputs between the label and the bin. */
  cells: (c: Cells<D>) => ReactNode
}) {
  const grid = cn("grid items-center gap-x-2", GRID[kind])
  return (
    <div className="min-w-fit">
      <div
        className={cn(
          grid,
          "px-1.5 text-[11px] font-medium whitespace-nowrap text-muted-foreground"
        )}
      >
        {["Label", ...heads, null].map((h, i) => (
          <span key={i} className="inline-flex items-center gap-1">
            {h}
          </span>
        ))}
      </div>
      <div className="mt-1 grid gap-1">
        {rows.map((row, i) => {
          const name = `${kind[0].toUpperCase()}${kind.slice(1)} ${i + 1}`
          const wrong = errors[i]
          const messages = [
            ...new Set(Object.values(wrong).flatMap((m) => m ?? [])),
          ]
          const change = (patch: Partial<D>) => onChange(row.key, patch)
          return (
            <div
              key={row.key}
              data-row={row.key}
              data-selected={selected === row.key || undefined}
              className={cn(
                "rounded-md px-1.5 py-1",
                selected === row.key && "bg-muted/60"
              )}
              onFocus={() => onSelect(row.key)}
            >
              <div className={grid}>
                <Input
                  aria-label={`${name} label`}
                  aria-invalid={wrong.label?.length ? true : undefined}
                  value={row.label}
                  onChange={(e) =>
                    change({ label: e.target.value } as Partial<D>)
                  }
                  className="h-8"
                />
                {cells({ row, name, wrong, change })}
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  aria-label={`Remove ${kind} ${i + 1}`}
                  onClick={() => onRemove(row.key)}
                  className="h-7 w-7 text-muted-foreground hover:text-destructive"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </Button>
              </div>
              {messages.length > 0 && (
                <div className="mt-1 grid gap-0.5">
                  {messages.map((m) => (
                    <p key={m} className="text-[11px] text-destructive">
                      {m}
                    </p>
                  ))}
                </div>
              )}
            </div>
          )
        })}
      </div>
    </div>
  )
}

interface Cells<D> {
  row: PartRow<D>
  name: string
  wrong: PartErrors
  change: (patch: Partial<D>) => void
}

/** One number of a row, in mm. */
function Num<D>({
  cell: { row, name, wrong, change },
  field,
  word,
  disabled,
}: {
  cell: Cells<D>
  field: keyof D & string
  word: string
  disabled?: boolean
}) {
  return (
    <Input
      type="number"
      inputMode="decimal"
      step="0.1"
      aria-label={`${name} ${word}`}
      aria-invalid={wrong[field]?.length ? true : undefined}
      disabled={disabled}
      value={disabled ? "" : String(row[field])}
      onChange={(e) =>
        change({ [field]: e.target.value } as unknown as Partial<D>)
      }
      className="num h-8"
    />
  )
}

/** One choice of a row; with pictures, each beside its choice in the menu. */
function Pick<V extends string>({
  value,
  label,
  options,
  pictures,
  onChange,
}: {
  value: V
  label: string
  options: readonly { value: V; label: string }[]
  pictures?: Record<V, ReactNode>
  onChange: (v: V) => void
}) {
  return (
    <Select value={value} onValueChange={(v) => onChange(v as V)}>
      <SelectTrigger size="sm" aria-label={label}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {options.map((o) => (
          <SelectItem key={o.value} value={o.value} aside={pictures?.[o.value]}>
            {o.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}

const PROFILE_OPTIONS = DIN_PROFILES.map((p: DinProfile) => ({
  value: p,
  label: PROFILE_LABELS[p],
}))

export function RailRows(props: RowsProps<RailDraft>) {
  return (
    <Rows
      {...props}
      kind="rail"
      heads={["Profile", "Left end (mm)", "Centreline (mm)", "Length (mm)"]}
      cells={(c) => (
        <>
          <Pick
            value={c.row.profile}
            label={`${c.name} profile`}
            options={PROFILE_OPTIONS}
            onChange={(profile) => c.change({ profile })}
          />
          <Num cell={c} field="x_mm" word="left end" />
          <Num cell={c} field="y_mm" word="centreline" />
          <Num cell={c} field="length_mm" word="length" />
        </>
      )}
    />
  )
}

const WAYS: { value: CabinetDuct["orientation"]; label: string }[] = [
  { value: "horizontal", label: "Horizontal" },
  { value: "vertical", label: "Vertical" },
]

export function DuctRows({
  sizes,
  ...props
}: RowsProps<DuctDraft> & { sizes: CabinetSizes }) {
  return (
    <Rows
      {...props}
      kind="duct"
      heads={[
        "Direction",
        "Left (mm)",
        "Top (mm)",
        "Length (mm)",
        "Width (mm)",
        "Depth (mm)",
        "Slotted",
        "Lid",
      ]}
      cells={(c) => (
        <>
          <Pick
            value={c.row.orientation}
            label={`${c.name} direction`}
            options={WAYS}
            pictures={DUCT_PICTURES}
            onChange={(orientation) => {
              const { part } = parseDuct(c.row)
              if (!part) return c.change({ orientation })
              const to = turnDuct(part, sizes)
              c.change({
                orientation,
                x_mm: String(to.x_mm),
                y_mm: String(to.y_mm),
                length_mm: String(to.length_mm),
              })
            }}
          />
          <Num cell={c} field="x_mm" word="left" />
          <Num cell={c} field="y_mm" word="top" />
          <Num cell={c} field="length_mm" word="length" />
          <Num cell={c} field="width_mm" word="width" />
          <Num cell={c} field="depth_mm" word="depth" />
          <Checkbox
            aria-label={`${c.name} slotted`}
            checked={c.row.slotted}
            onCheckedChange={(v) => c.change({ slotted: !!v })}
          />
          <Checkbox
            aria-label={`${c.name} lid`}
            checked={c.row.lid}
            onCheckedChange={(v) => c.change({ lid: !!v })}
          />
        </>
      )}
    />
  )
}

const SHAPES: { value: CabinetHole["shape"]; label: string }[] = [
  { value: "round", label: "Round" },
  { value: "rectangular", label: "Rectangular" },
]

export function HoleRows({
  sizes,
  ...props
}: RowsProps<HoleDraft> & { sizes: CabinetSizes }) {
  return (
    <Rows
      {...props}
      kind="hole"
      heads={[
        "Side",
        "Shape",
        "Along (mm)",
        <>
          Across (mm)
          <PictureTip
            rows={DISTANCE_PICTURES}
            note="To the middle of the hole, on the outside of the cabinet. Left and right are as seen from the front."
          />
        </>,
        "Width (mm)",
        "Height (mm)",
      ]}
      cells={(c) => (
        <>
          <Pick<CabinetHoleSide>
            value={c.row.side}
            label={`${c.name} side`}
            options={HOLE_SIDES}
            pictures={SIDE_PICTURES}
            onChange={(side) => {
              const { part } = parseHole(c.row)
              if (!part) return c.change({ side })
              const to = moveHoleTo(part, side, sizes)
              c.change({
                side,
                along_mm: String(to.along_mm),
                across_mm: String(to.across_mm),
              })
            }}
          />
          <Pick
            value={c.row.shape}
            label={`${c.name} shape`}
            options={SHAPES}
            pictures={SHAPE_PICTURES}
            onChange={(shape) =>
              c.change({
                shape,
                height_mm: c.row.height_mm || c.row.width_mm,
              })
            }
          />
          <Num cell={c} field="along_mm" word="along" />
          <Num cell={c} field="across_mm" word="across" />
          <Num cell={c} field="width_mm" word="width" />
          <Num
            cell={c}
            field="height_mm"
            word="height"
            disabled={c.row.shape === "round"}
          />
        </>
      )}
    />
  )
}
