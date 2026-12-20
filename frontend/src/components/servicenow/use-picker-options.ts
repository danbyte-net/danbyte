import { useMemo } from "react"
import { useQuery } from "@tanstack/react-query"

import { apiAll } from "@/lib/api-all"
import type { ComboboxOption } from "@/components/ui/combobox"

/** A catalog as combobox options, from its `?picker=1` list. `colored` draws
 * each as its badge, as roles are everywhere. */
export function usePickerOptions(
  key: string,
  path: string,
  colored = false
): ComboboxOption[] {
  const q = useQuery({
    queryKey: [key],
    queryFn: () =>
      apiAll<{ id: string; name: string; color?: string | null }>(path),
  })
  return useMemo(
    () =>
      (q.data?.results ?? []).map((o) => ({
        value: o.id,
        label: o.name,
        ...(colored ? { color: o.color, badge: true } : {}),
      })),
    [q.data, colored]
  )
}
