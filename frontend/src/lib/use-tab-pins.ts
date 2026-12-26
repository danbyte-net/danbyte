import { useMutation, useQueryClient } from "@tanstack/react-query"

import { api } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useUserPrefs } from "@/lib/use-user-prefs"
import type { UserPrefsResponse } from "@/lib/use-user-prefs"

type TabPins = Record<string, string[]>

const NONE: string[] = []

/**
 * The tabs a person keeps on the bar of one kind of detail page (#586), in
 * the order they were pinned. Stored on the account (`tab_pins` in
 * /api/me/prefs/) by route pattern, so it covers every object of the type.
 */
export function useTabPins(page: string | null) {
  const qc = useQueryClient()
  const { values } = useUserPrefs()
  const all = (values.tab_pins ?? {}) as TabPins
  const pins = (page && all[page]) || NONE

  const save = useMutation({
    mutationFn: (next: TabPins) =>
      api<UserPrefsResponse>("/api/me/prefs/", {
        method: "PUT",
        body: JSON.stringify({ tab_pins: next }),
      }),
    onError: (e) => {
      apiErrorToast(e)
      void qc.invalidateQueries({ queryKey: ["user-prefs"] })
    },
  })

  const toggle = (value: string) => {
    // From the cache, not this render: two quick pins both count. Without the
    // saved pins at hand a write would drop the other pages'.
    const data = qc.getQueryData<UserPrefsResponse>(["user-prefs"])
    if (!page || !data) return
    const now = (data.values.tab_pins ?? {}) as TabPins
    const mine = now[page] ?? NONE
    const next = {
      ...now,
      [page]: mine.includes(value)
        ? mine.filter((v) => v !== value)
        : [...mine, value],
    }
    qc.setQueryData<UserPrefsResponse>(["user-prefs"], {
      ...data,
      values: { ...data.values, tab_pins: next },
    })
    save.mutate(next)
  }

  return { pins, toggle }
}
