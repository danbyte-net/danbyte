import type { NeighborPrefill } from "@/lib/api"
import { useDcimChoices } from "@/lib/use-dcim-choices"
import {
  FormCheckbox,
  FormCombobox,
  FormSection,
  FormText,
} from "@/components/forms"

/** What the device form sends beside the device for a neighbour (#581). */
export interface NeighborConnection {
  address: string
  port: string
  cable: boolean
  cable_type: string
}

export function startConnection(p: NeighborPrefill): NeighborConnection {
  return { address: p.address, port: p.port, cable: p.cable, cable_type: "" }
}

/** The device form's Connection card: the address the neighbour answers on,
 * its port, and the cable to the switch that reports it. */
export function NeighborConnectionSection({
  switchName,
  prefill,
  value,
  onChange,
  canCable,
  errors,
}: {
  /** The switch, or the unknown box, that reports it. */
  switchName: string
  prefill: NeighborPrefill
  value: NeighborConnection
  onChange: (v: NeighborConnection) => void
  canCable: boolean
  errors: Record<string, string>
}) {
  const choices = useDcimChoices()
  const set = (patch: Partial<NeighborConnection>) =>
    onChange({ ...value, ...patch })
  const cable = value.cable && canCable
  return (
    <FormSection title="Connection" card>
      <div className="grid gap-3 @md:grid-cols-2">
        <FormText
          label="Port on this device"
          value={value.port}
          onChange={(port) => set({ port })}
          required={cable}
          mono
          info="Used if the device type brings it, added if not."
          error={errors.port}
        />
        <FormText
          label={`Port on ${switchName}`}
          value={prefill.local_port.name}
          onChange={() => {}}
          disabled
          mono
          hint={
            prefill.local_port.exists || !prefill.cable
              ? undefined
              : "Will be added"
          }
        />
      </div>
      <FormCheckbox
        label="Add the cable"
        checked={cable}
        onChange={(v) => set({ cable: v })}
        disabled={!prefill.cable || !canCable}
        hint={
          prefill.cable_note ||
          (canCable ? undefined : "You may not add cables.")
        }
      />
      {errors.cable && (
        <p className="text-xs text-destructive">{errors.cable}</p>
      )}
      <div className="grid gap-3 @md:grid-cols-2">
        <FormCombobox
          label="Cable type"
          hint="optional"
          value={value.cable_type || null}
          onChange={(v) => set({ cable_type: v ?? "" })}
          options={choices.cable_types}
          noneLabel="No type"
          placeholder="Select a type…"
          searchPlaceholder="Search types…"
          emptyText="No types."
          disabled={!cable}
          error={errors.cable_type}
        />
        <FormText
          label="Primary IP"
          value={value.address}
          onChange={(address) => set({ address })}
          mono
          hint={prefill.address_note || "optional"}
          error={errors.address}
        />
      </div>
    </FormSection>
  )
}
