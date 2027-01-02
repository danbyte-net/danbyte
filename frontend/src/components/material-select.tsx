import { useQueryClient } from "@tanstack/react-query"

import type { BuildingMaterialRef } from "@/lib/api"
import { materialColor, useBuildingMaterials } from "@/lib/building-materials"
import { useMe } from "@/lib/use-me"
import { FormCombobox } from "@/components/forms"
import { QuickAddDialog } from "@/components/forms/quick-add"

/** Picks a building material, with "+" to make one there and then. */
export function MaterialSelect({
  label,
  info,
  value,
  onChange,
  noneLabel,
  error,
}: {
  label: string
  info?: React.ReactNode
  value: BuildingMaterialRef | null
  onChange: (m: BuildingMaterialRef | null) => void
  /** What no choice means here. */
  noneLabel: string
  error?: string
}) {
  const qc = useQueryClient()
  const { canDo } = useMe()
  const rows = useBuildingMaterials().data?.results ?? []
  // One the reader may not list still shows by its name.
  const all =
    value && !rows.some((m) => m.id === value.id) ? [value, ...rows] : rows
  return (
    <FormCombobox
      label={label}
      info={info}
      value={value?.id ?? null}
      onChange={(id) => onChange(all.find((m) => m.id === id) ?? null)}
      options={all.map((m) => ({
        value: m.id,
        label: m.name,
        color: materialColor("", m),
        badge: true,
      }))}
      noneLabel={noneLabel}
      placeholder={noneLabel}
      searchPlaceholder="Search materials…"
      emptyText="No materials."
      error={error}
      quickAdd={
        canDo("buildingmaterial", "add") ? (
          <QuickAddDialog
            title="New building material"
            endpoint="/api/building-materials/"
            fields={[
              { name: "name", label: "Name", required: true },
              { name: "description", label: "Description", type: "textarea" },
            ]}
            onCreated={(made) => {
              void qc.invalidateQueries({
                queryKey: ["building-materials-picker"],
              })
              void qc.invalidateQueries({ queryKey: ["building-materials"] })
              const m = made as Partial<BuildingMaterialRef> & {
                id: string
                name: string
              }
              onChange({
                id: m.id,
                name: m.name,
                texture: m.texture ?? "plain",
                color: m.color ?? "",
                thickness_mm: m.thickness_mm ?? null,
              })
            }}
          />
        ) : undefined
      }
    />
  )
}
