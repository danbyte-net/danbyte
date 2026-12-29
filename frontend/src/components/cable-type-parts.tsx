import { useState } from "react"
import { Plus, Trash2 } from "lucide-react"

import {
  CABLE_COLORS,
  newPart,
  parseLengths,
  pasteParts,
  severalParts,
} from "@/lib/cable-types"
import type { PartDraft } from "@/lib/cable-types"
import { firstErrorText } from "@/lib/api"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { ColorPicker } from "@/components/ui/color-picker"
import { ColorSwatch } from "@/components/color-swatch"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Field, FormFooter, FormSelect, FormText } from "@/components/forms"
import { IconTip } from "@/components/icon-tip"
import { Input } from "@/components/ui/input"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { SimpleTable } from "@/components/ui/simple-table"

export const LENGTH_UNITS = [
  { value: "m", label: "m" },
  { value: "cm", label: "cm" },
  { value: "ft", label: "ft" },
  { value: "in", label: "in" },
]

/** The "Sold in" rows of a cable type: part number, length and color. */
export function CableTypeParts({
  value,
  onChange,
  errors,
}: {
  value: PartDraft[]
  onChange: (next: PartDraft[]) => void
  /** The server's answer per row, in order. */
  errors?: unknown[]
}) {
  const [several, setSeveral] = useState(false)
  const set = (at: number, patch: Partial<PartDraft>) =>
    onChange(value.map((p, i) => (i === at ? { ...p, ...patch } : p)))

  return (
    <div className="grid gap-3">
      {value.length > 0 && (
        <SimpleTable
          data={value}
          getRowKey={(p) => p.key}
          columns={[
            {
              id: "part_number",
              header: "Part number",
              flex: true,
              cell: (p, i) => {
                const error = firstErrorText(errors?.[i])
                return (
                  <div className="grid min-w-40 gap-1">
                    <Input
                      value={p.part_number}
                      aria-label={`Row ${i + 1} part number`}
                      aria-invalid={!!error}
                      className="h-8 font-mono text-xs"
                      onChange={(e) => set(i, { part_number: e.target.value })}
                      onPaste={(e) => {
                        const next = pasteParts(
                          value,
                          i,
                          e.clipboardData.getData("text")
                        )
                        if (!next) return
                        e.preventDefault()
                        onChange(next)
                      }}
                    />
                    {error && (
                      <p className="text-xs text-destructive">{error}</p>
                    )}
                  </div>
                )
              },
            },
            {
              id: "length",
              header: "Length",
              cell: (p, i) => (
                <div className="flex gap-1">
                  <Input
                    type="number"
                    min={0}
                    step="any"
                    value={p.length}
                    aria-label={`Row ${i + 1} length`}
                    className="h-8 w-20 text-xs"
                    onChange={(e) => set(i, { length: e.target.value })}
                  />
                  <Select
                    value={p.length_unit}
                    onValueChange={(v) => set(i, { length_unit: v })}
                  >
                    <SelectTrigger
                      size="sm"
                      className="w-16 text-xs"
                      aria-label={`Row ${i + 1} unit`}
                    >
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {LENGTH_UNITS.map((u) => (
                        <SelectItem key={u.value} value={u.value}>
                          {u.label}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
              ),
            },
            {
              id: "color",
              header: "Color",
              cell: (p, i) => (
                <div className="w-36">
                  <ColorPicker
                    value={p.color}
                    onChange={(color) => set(i, { color })}
                  />
                </div>
              ),
            },
            {
              id: "remove",
              header: "",
              align: "right",
              cell: (_, i) => (
                <IconTip label="Remove row">
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    className="h-7 w-7"
                    aria-label={`Remove row ${i + 1}`}
                    onClick={() => onChange(value.filter((__, n) => n !== i))}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </Button>
                </IconTip>
              ),
            },
          ]}
        />
      )}
      <div className="flex gap-2">
        <Button
          type="button"
          size="sm"
          variant="outline"
          onClick={() => onChange([...value, newPart()])}
        >
          <Plus className="h-3.5 w-3.5" /> Add row
        </Button>
        <Button
          type="button"
          size="sm"
          variant="outline"
          onClick={() => setSeveral(true)}
        >
          Add several
        </Button>
      </div>
      {several && (
        <SeveralDialog
          have={value}
          onAdd={(rows) => onChange([...value, ...rows])}
          onClose={() => setSeveral(false)}
        />
      )}
    </div>
  )
}

function SeveralDialog({
  have,
  onAdd,
  onClose,
}: {
  have: PartDraft[]
  onAdd: (rows: PartDraft[]) => void
  onClose: () => void
}) {
  const [text, setText] = useState("")
  const [unit, setUnit] = useState("m")
  const [colors, setColors] = useState<string[]>([])
  const rows = severalParts(parseLengths(text), unit, colors, have)

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="md">
        <DialogHeader>
          <DialogTitle>Add several</DialogTitle>
        </DialogHeader>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault()
            // A dialog's form sits inside the page's own form in React.
            e.stopPropagation()
            if (!rows.length) return
            onAdd(rows)
            onClose()
          }}
        >
          <div className="grid grid-cols-[1fr_100px] gap-3">
            <FormText
              label="Lengths"
              autoFocus
              value={text}
              onChange={setText}
              placeholder="0.5 1 2 3 5"
            />
            <FormSelect
              label="Unit"
              value={unit}
              onChange={(v) => v && setUnit(v)}
              options={LENGTH_UNITS}
            />
          </div>
          <Field label="Colors" group>
            <div className="grid grid-cols-3 gap-x-4 gap-y-2">
              {CABLE_COLORS.map((c) => (
                <label key={c.hex} className="flex items-center gap-2 text-sm">
                  <Checkbox
                    checked={colors.includes(c.hex)}
                    onCheckedChange={(on) =>
                      setColors((cur) =>
                        on
                          ? [...cur, c.hex]
                          : cur.filter((hex) => hex !== c.hex)
                      )
                    }
                  />
                  <ColorSwatch color={c.hex} />
                  {c.name}
                </label>
              ))}
            </div>
          </Field>
          <FormFooter
            onCancel={onClose}
            submitting={false}
            disabled={rows.length === 0}
            submitLabel={
              rows.length === 1 ? "Add 1 row" : `Add ${rows.length} rows`
            }
          />
        </form>
      </DialogContent>
    </Dialog>
  )
}
