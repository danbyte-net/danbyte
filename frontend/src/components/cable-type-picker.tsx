import { useState } from "react"
import { keepPreviousData, useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { CableTypeChoice, TerminationInput } from "@/lib/api"
import { useDebounced } from "@/lib/use-debounced"
import { useMe } from "@/lib/use-me"
import { ColorSwatch } from "@/components/color-swatch"
import { Field } from "@/components/forms"
import { Combobox } from "@/components/ui/combobox"

/**
 * One field for a cable's type, color and length: "cat6a blue 2" finds the
 * Cat6A patch, blue, 2 m. The server matches every word against name, maker,
 * part number, medium, color and length (api/cable_types.py); the last used
 * come first.
 */
export function CableTypePicker({
  value,
  onPick,
  ports,
  hint,
  error,
}: {
  value: { id: string; name: string } | null
  onPick: (choice: CableTypeChoice | null) => void
  /** The cable's ports so far: a type local to a site none of them is at
   * is not offered. */
  ports?: readonly TerminationInput[]
  hint?: string
  error?: string
}) {
  const { canDo } = useMe()
  const canView = canDo("cabletype", "view")
  const [open, setOpen] = useState(false)
  const [typed, setTyped] = useState("")
  const text = useDebounced(typed, 120)
  const at = (ports ?? []).map((p) => `${p.kind}:${p.id}`)
  const query = useQuery({
    queryKey: ["cable-type-search", text.trim(), at],
    queryFn: ({ signal }) =>
      api<{ results: CableTypeChoice[] }>(
        `/api/cable-types/search/?${new URLSearchParams([["q", text], ...at.map((p) => ["port", p])])}`,
        { signal }
      ),
    enabled: open && canView,
    placeholderData: keepPreviousData,
  })
  const choices = query.data?.results ?? []
  if (!canView && !value) return null

  return (
    <Field label="Cable type" hint={hint} error={error}>
      <Combobox
        value={value?.id ?? null}
        valueLabel={value?.name}
        onChange={(id) =>
          onPick(id ? (choices.find((c) => c.id === id) ?? null) : null)
        }
        options={choices.map((c) => ({
          value: c.id,
          label: c.label,
          hint: [c.manufacturer, c.part_number].filter(Boolean).join(" · "),
          leading: c.color ? <ColorSwatch color={c.color} /> : undefined,
          // Headings only while nothing is typed: then the last used lead.
          group:
            typed || !choices[0].recent
              ? undefined
              : c.recent
                ? "Last used"
                : "All",
        }))}
        noneLabel="No cable type"
        placeholder="Name, color and length"
        searchPlaceholder="cat6a blue 2"
        emptyText={typed ? "Nothing fits." : "No cable types yet."}
        disabled={!canView}
        onOpenChange={setOpen}
        onSearchChange={setTyped}
        loading={typed !== text || query.isFetching}
      />
    </Field>
  )
}
