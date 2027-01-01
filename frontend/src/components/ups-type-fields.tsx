import { Plus, X } from "lucide-react"

import {
  CHEMISTRIES,
  DEVICE_KINDS,
  MODULE_KINDS,
  PHASES,
  deviceUpsDraft,
} from "@/lib/ups"
import type {
  BatteryDraft,
  DeviceUpsDraft,
  ModuleUpsDraft,
  RuntimeDraft,
} from "@/lib/ups"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Field, FormSection, FormSelect, FormText } from "@/components/forms"

function NumberText({
  label,
  value,
  onChange,
  info,
}: {
  label: string
  value: string
  onChange: (v: string) => void
  info?: string
}) {
  return (
    <FormText
      label={label}
      type="number"
      min={0}
      step={0.01}
      value={value}
      onChange={onChange}
      info={info}
    />
  )
}

function BatteryFields({
  value,
  onChange,
}: {
  value: BatteryDraft
  onChange: (patch: Partial<BatteryDraft>) => void
}) {
  return (
    <div className="grid gap-3 @md:grid-cols-3">
      <NumberText
        label="Energy (Wh)"
        value={value.wh}
        onChange={(wh) => onChange({ wh })}
      />
      <FormSelect
        label="Battery type"
        value={value.chemistry || null}
        onChange={(v) => onChange({ chemistry: v ?? "" })}
        noneLabel="Not recorded"
        placeholder="Not recorded"
        options={CHEMISTRIES}
      />
      <NumberText
        label="Life (years)"
        value={value.life_years}
        onChange={(life_years) => onChange({ life_years })}
        info="How long the maker says it lasts. A fitted battery module gets its Replace by date from this."
      />
    </div>
  )
}

/** The maker's runtime table: loads down, numbers of battery strings across. */
function RuntimeTable({
  value,
  onChange,
}: {
  value: RuntimeDraft
  onChange: (next: RuntimeDraft) => void
}) {
  const { strings, rows } = value
  const addStrings = () => {
    const next = Math.max(0, ...strings.map(Number).filter(Number.isFinite)) + 1
    onChange({
      strings: [...strings, String(next)],
      rows: (rows.length ? rows : [{ kw: "", minutes: [] }]).map((r) => ({
        ...r,
        minutes: [...r.minutes, ""],
      })),
    })
  }
  const cols = {
    gridTemplateColumns: `7rem repeat(${strings.length}, minmax(5rem, 7rem)) 2.25rem`,
  }
  return (
    <Field
      label="Runtime"
      group
      info="Minutes at each load, from the maker's table. A string is one set of batteries that works together."
    >
      <div className="grid gap-2">
        {strings.length > 0 && (
          <div className="grid gap-1.5 overflow-x-auto p-0.5">
            <div className="grid items-center gap-1.5" style={cols}>
              <span className="text-xs text-muted-foreground">Load (kW)</span>
              {strings.map((s, c) => (
                <span key={c} className="flex items-center gap-1 text-xs">
                  <Input
                    type="number"
                    min={1}
                    className="h-7 w-12"
                    aria-label={`Strings in column ${c + 1}`}
                    value={s}
                    onChange={(e) =>
                      onChange({
                        rows,
                        strings: strings.map((x, k) =>
                          k === c ? e.target.value : x
                        ),
                      })
                    }
                  />
                  <span className="text-muted-foreground">
                    {s === "1" ? "string" : "strings"}
                  </span>
                  <button
                    type="button"
                    aria-label={`Remove column ${c + 1}`}
                    className="text-muted-foreground hover:text-foreground"
                    onClick={() =>
                      onChange({
                        strings: strings.filter((_, k) => k !== c),
                        rows: rows.map((r) => ({
                          ...r,
                          minutes: r.minutes.filter((_, k) => k !== c),
                        })),
                      })
                    }
                  >
                    <X className="size-3" />
                  </button>
                </span>
              ))}
              <span />
            </div>
            {rows.map((row, i) => {
              const set = (next: typeof row) =>
                onChange({
                  strings,
                  rows: rows.map((r, k) => (k === i ? next : r)),
                })
              return (
                <div key={i} className="grid items-center gap-1.5" style={cols}>
                  <Input
                    type="number"
                    min={0}
                    step="any"
                    className="h-8"
                    aria-label={`Load in row ${i + 1}`}
                    value={row.kw}
                    onChange={(e) => set({ ...row, kw: e.target.value })}
                  />
                  {strings.map((s, c) => (
                    <Input
                      key={c}
                      type="number"
                      min={0}
                      step="any"
                      className="h-8"
                      placeholder="min"
                      aria-label={`Minutes in row ${i + 1}, strings ${s}`}
                      value={row.minutes[c] ?? ""}
                      onChange={(e) =>
                        set({
                          ...row,
                          minutes: strings.map((_, k) =>
                            k === c ? e.target.value : (row.minutes[k] ?? "")
                          ),
                        })
                      }
                    />
                  ))}
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    className="size-8"
                    aria-label={`Remove row ${i + 1}`}
                    onClick={() =>
                      onChange({
                        strings,
                        rows: rows.filter((_, k) => k !== i),
                      })
                    }
                  >
                    <X />
                  </Button>
                </div>
              )
            })}
          </div>
        )}
        <div className="flex gap-2">
          {strings.length > 0 && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() =>
                onChange({
                  strings,
                  rows: [...rows, { kw: "", minutes: strings.map(() => "") }],
                })
              }
            >
              <Plus />
              Add load
            </Button>
          )}
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={addStrings}
          >
            <Plus />
            {strings.length ? "Add strings" : "Add runtime table"}
          </Button>
        </div>
      </div>
    </Field>
  )
}

/** The UPS card of a device type's form. */
export function DeviceUpsFields({
  value,
  onChange,
  error,
}: {
  value: DeviceUpsDraft
  onChange: (next: DeviceUpsDraft) => void
  error?: string
}) {
  const set = (patch: Partial<DeviceUpsDraft>) =>
    onChange({ ...value, ...patch })
  return (
    <FormSection title="UPS" card>
      <FormSelect
        label="Kind"
        value={value.kind || null}
        onChange={(v) =>
          v
            ? set({ kind: v as "ups" | "battery" })
            : onChange(deviceUpsDraft(null))
        }
        noneLabel="Not a UPS"
        placeholder="Not a UPS"
        options={DEVICE_KINDS}
      />
      {value.kind === "ups" && (
        <>
          <div className="grid gap-3 @md:grid-cols-3">
            <NumberText
              label="Rated (kW)"
              value={value.kw}
              onChange={(kw) => set({ kw })}
            />
            <NumberText
              label="Rated (kVA)"
              value={value.kva}
              onChange={(kva) => set({ kva })}
            />
            <NumberText
              label="Efficiency (%)"
              value={value.efficiency_pct}
              onChange={(efficiency_pct) => set({ efficiency_pct })}
            />
          </div>
          <div className="grid gap-3 @md:grid-cols-2">
            <FormSelect
              label="Input"
              value={value.phases_in || null}
              onChange={(v) => set({ phases_in: v ?? "" })}
              noneLabel="Not recorded"
              placeholder="Not recorded"
              options={PHASES}
            />
            <FormText
              label="Input voltage"
              value={value.voltage_in}
              onChange={(voltage_in) => set({ voltage_in })}
              placeholder="400 V"
            />
            <FormSelect
              label="Output"
              value={value.phases_out || null}
              onChange={(v) => set({ phases_out: v ?? "" })}
              noneLabel="Not recorded"
              placeholder="Not recorded"
              options={PHASES}
            />
            <FormText
              label="Output voltage"
              value={value.voltage_out}
              onChange={(voltage_out) => set({ voltage_out })}
              placeholder="400 V"
            />
          </div>
        </>
      )}
      {value.kind && (
        <Field
          label="Built-in battery"
          group
          info="Only a battery that is part of the unit. Batteries you can replace go in module bays, as battery modules."
        >
          <BatteryFields
            value={value.battery}
            onChange={(p) => set({ battery: { ...value.battery, ...p } })}
          />
        </Field>
      )}
      {value.kind === "ups" && (
        <RuntimeTable
          value={value.runtime}
          onChange={(runtime) => set({ runtime })}
        />
      )}
      {error && <p className="text-xs text-destructive">{error}</p>}
    </FormSection>
  )
}

/** The UPS card of a module type's form. */
export function ModuleUpsFields({
  value,
  onChange,
  error,
}: {
  value: ModuleUpsDraft
  onChange: (next: ModuleUpsDraft) => void
  error?: string
}) {
  const set = (patch: Partial<ModuleUpsDraft>) =>
    onChange({ ...value, ...patch })
  return (
    <FormSection title="UPS" card>
      <FormSelect
        label="Kind"
        value={value.kind || null}
        onChange={(v) => set({ kind: (v ?? "") as ModuleUpsDraft["kind"] })}
        noneLabel="Not for a UPS"
        placeholder="Not for a UPS"
        options={MODULE_KINDS}
      />
      {value.kind === "power" && (
        <div className="grid gap-3 @md:grid-cols-2">
          <NumberText
            label="Rated (kW)"
            value={value.kw}
            onChange={(kw) => set({ kw })}
          />
          <NumberText
            label="Rated (kVA)"
            value={value.kva}
            onChange={(kva) => set({ kva })}
          />
        </div>
      )}
      {value.kind === "battery" && (
        <BatteryFields value={value} onChange={set} />
      )}
      {error && <p className="text-xs text-destructive">{error}</p>}
    </FormSection>
  )
}
