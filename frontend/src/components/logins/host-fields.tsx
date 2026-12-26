import { useQuery } from "@tanstack/react-query"

import { apiAll } from "@/lib/api-all"
import type { Named } from "@/lib/logins"
import { PickedChip } from "@/components/cells/id-multi-select"
import { DevicePicker } from "@/components/device-picker"
import { DeviceTypePicker } from "@/components/device-type-picker"
import { Field } from "@/components/forms"
import { MultiCombobox } from "@/components/ui/multi-combobox"
import { VMPicker } from "@/components/vm-picker"

// The fields that say which hosts a login is for: a personal login's "Use
// first on" and a shared login's "Hosts". What was picked stands under each.

/** What a field says once something in it was picked: it stands below. */
const MORE = "Add more"

const WHAT = {
  sites: "Sites",
  "device-roles": "Roles",
  tags: "Tags",
  platforms: "Platforms",
} as const

const without = (rows: Named[], id: string) => rows.filter((r) => r.id !== id)

/** What was picked, under its picker. */
function Chosen({
  value,
  onChange,
  colored = false,
}: {
  value: Named[]
  onChange: (v: Named[]) => void
  colored?: boolean
}) {
  if (!value.length) return null
  return (
    <div className="flex max-h-40 flex-wrap gap-1 overflow-y-auto">
      {value.map((o) => (
        <PickedChip
          key={o.id}
          option={{
            id: o.id,
            name: o.name,
            ...(colored ? { color: o.color || null } : {}),
          }}
          onRemove={() => onChange(without(value, o.id))}
        />
      ))}
    </div>
  )
}

const LONG = {
  device: { Picker: DevicePicker, label: "Devices" },
  virtualmachine: { Picker: VMPicker, label: "Virtual machines" },
  devicetype: { Picker: DeviceTypePicker, label: "Device types" },
}

/** The lists long enough for a search of their own. */
export function Searched({
  kind,
  value,
  onChange,
  placeholder,
  error,
}: {
  kind: keyof typeof LONG
  value: Named[]
  onChange: (v: Named[]) => void
  /** What an empty field says; "Pick …" without it. */
  placeholder?: string
  error?: string
}) {
  const { Picker, label } = LONG[kind]
  return (
    <div className="grid min-w-0 content-start gap-1.5">
      <Picker
        label={label}
        value={null}
        onChange={() => {}}
        placeholder={value.length ? MORE : placeholder}
        excludeIds={value.map((o) => o.id)}
        onPickMany={(items) =>
          onChange([
            ...value,
            ...items.map((o) => ({ id: o.id, name: o.label, color: "" })),
          ])
        }
        error={error}
      />
      <Chosen value={value} onChange={onChange} />
    </div>
  )
}

export function Group({
  what,
  value,
  onChange,
  placeholder,
  error,
}: {
  what: keyof typeof WHAT
  value: Named[]
  onChange: (v: Named[]) => void
  /** What an empty field says; "Pick …" without it. */
  placeholder?: string
  error?: string
}) {
  const label = WHAT[what]
  const colored = what === "tags" || what === "device-roles"
  const q = useQuery({
    queryKey: [what, "picker"],
    queryFn: () =>
      apiAll<{ id: string | number; name: string; color?: string }>(
        `/api/${what}/${what === "tags" ? "" : "?picker=1"}`
      ),
  })
  const all = (q.data?.results ?? []).map((o) => ({
    id: String(o.id),
    name: o.name,
    color: o.color ?? "",
  }))
  return (
    <div className="grid min-w-0 content-start gap-1.5">
      <Field label={label} error={error}>
        <MultiCombobox
          options={all
            .filter((o) => !value.some((v) => v.id === o.id))
            .map((o) => ({
              value: o.id,
              label: o.name,
              ...(colored ? { color: o.color || null } : {}),
            }))}
          onAdd={(picked) => {
            const chosen = new Set(picked.map((p) => p.value))
            onChange([...value, ...all.filter((o) => chosen.has(o.id))])
          }}
          placeholder={
            value.length ? MORE : (placeholder ?? `Pick ${label.toLowerCase()}`)
          }
          searchPlaceholder={`Search ${label.toLowerCase()}…`}
          emptyText={`No ${label.toLowerCase()}.`}
          loading={q.isLoading}
        />
      </Field>
      <Chosen value={value} onChange={onChange} colored={colored} />
    </div>
  )
}
