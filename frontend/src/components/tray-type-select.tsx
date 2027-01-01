import type { TrayType } from "@/lib/api"
import { sizeText, useTrayTypes } from "@/lib/tray-types"
import { FormCombobox } from "@/components/forms"

/** The type of a cable tray. Nothing for somebody who may not view types and
 * a tray that has none. */
export function TrayTypeSelect({
  value,
  onPick,
  site,
  info,
  error,
  disabled,
}: {
  value: { id: string; name: string } | null
  onPick: (type: TrayType | null) => void
  /** Where the tray is: a type local to another site is not offered. */
  site?: string | null
  info?: React.ReactNode
  error?: string
  disabled?: boolean
}) {
  const { types, canView } = useTrayTypes({ site })
  if (!canView && !value) return null
  const listed = types.some((t) => t.id === value?.id)
  return (
    <FormCombobox
      label="Tray type"
      info={info}
      value={value?.id ?? null}
      onChange={(id) => onPick(types.find((t) => t.id === id) ?? null)}
      noneLabel="No tray type"
      placeholder="No tray type"
      emptyText="No tray types yet."
      disabled={disabled || !canView}
      options={[
        ...(value && !listed ? [{ value: value.id, label: value.name }] : []),
        ...types.map((t) => ({
          value: t.id,
          label: t.name,
          detail: t.lanes.map((l) => l.name).join(", ") || undefined,
          hint: sizeText(t) || undefined,
        })),
      ]}
      error={error}
    />
  )
}
