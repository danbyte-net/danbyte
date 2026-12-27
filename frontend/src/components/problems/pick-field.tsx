import { useState } from "react"

import type { Circuit, Site } from "@/lib/api"
import { KINDS, kindOf } from "@/lib/problems"
import type { ProblemKind, RulePick } from "@/lib/problems"
import { ApplicationPicker } from "@/components/application-picker"
import { PickedChip } from "@/components/cells/id-multi-select"
import { DevicePicker } from "@/components/device-picker"
import { Field, FormRow, FormSelect } from "@/components/forms"
import { ObjectPicker } from "@/components/object-picker"
import type {
  ObjectPickerProps,
  ObjectPickerSpec,
} from "@/components/object-picker"
import { StatusBadge } from "@/components/status-badge"
import { VMPicker } from "@/components/vm-picker"

const CIRCUIT: ObjectPickerSpec<Circuit, { id: string; cid: string }> = {
  noun: "circuit",
  serverSearch: true,
  pickerEndpoint: "/api/circuits/?picker=1",
  pickerQueryKey: ["circuits-picker"],
  optionLabel: (c) => c.cid,
  detailEndpoint: (id) => `/api/circuits/${id}/`,
  detailQueryKey: (id) => ["circuit", id],
  detailLabel: (c) => c.cid,
  listEndpoint: "/api/circuits/",
  searchHint: "Search circuit ID…",
  filters: [],
  columns: [
    { header: "Circuit ID", cell: (c) => c.cid },
    { header: "Provider", cell: (c) => c.provider.name },
    { header: "Status", cell: (c) => <StatusBadge status={c.status} /> },
  ],
}

const SITE: ObjectPickerSpec<Site> = {
  noun: "site",
  pickerEndpoint: "/api/sites/?picker=1",
  pickerQueryKey: ["sites-picker"],
  detailEndpoint: (id) => `/api/sites/${id}/`,
  detailQueryKey: (id) => ["site", id],
  listEndpoint: "/api/sites/",
  searchHint: "Search name…",
  filters: [],
  columns: [
    { header: "Name", cell: (s) => s.name },
    { header: "Region", cell: (s) => s.region?.name ?? "-" },
  ],
}

/** The picker of one kind of object. */
export function KindPicker({
  kind,
  ...picker
}: ObjectPickerProps & { kind: ProblemKind }) {
  switch (kind) {
    case "device":
      return <DevicePicker {...picker} />
    case "virtualmachine":
      return <VMPicker {...picker} />
    case "application":
      return <ApplicationPicker {...picker} />
    case "circuit":
      return <ObjectPicker spec={CIRCUIT} {...picker} />
    case "site":
      return <ObjectPicker spec={SITE} {...picker} />
  }
}

/** Single objects, of any kind. */
export function PickField({
  label,
  info,
  value,
  onChange,
  error,
}: {
  label: string
  info?: string
  value: Omit<RulePick, "exclude">[]
  onChange: (next: Omit<RulePick, "exclude">[]) => void
  error?: string
}) {
  const [kind, setKind] = useState<ProblemKind>("device")
  const picker: ObjectPickerProps = {
    label: kindOf(kind).one,
    labelHidden: true,
    value: null,
    onChange: () => undefined,
    placeholder: "Add…",
    excludeIds: value.map((v) => v.object_id),
    onPickMany: (items) =>
      onChange([
        ...value,
        ...items.map((i) => ({
          object_type: kind,
          object_id: i.id,
          name: i.label,
        })),
      ]),
  }
  return (
    <Field label={label} info={info} error={error} group>
      <div className="grid gap-2">
        {value.length > 0 && (
          <div className="flex flex-wrap gap-1">
            {value.map((v) => (
              <PickedChip
                key={v.object_id}
                option={{ id: v.object_id, name: v.name }}
                onRemove={() =>
                  onChange(value.filter((o) => o.object_id !== v.object_id))
                }
              />
            ))}
          </div>
        )}
        <FormRow>
          <FormSelect
            label="Kind of object"
            labelHidden
            value={kind}
            onChange={(v) => setKind((v ?? "device") as ProblemKind)}
            options={KINDS.map((k) => ({ value: k.kind, label: k.one }))}
          />
          <KindPicker kind={kind} {...picker} />
        </FormRow>
      </div>
    </Field>
  )
}
