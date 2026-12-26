import { useEffect, useRef } from "react"
import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { UserPrefsResponse } from "@/lib/use-user-prefs"

// The few preferences that shape the first thing drawn - the menu's style and
// spacing, how lists show their filters - as this browser last saw them, so a page
// never opens one way and turns into the other when the preferences arrive.

const KEY = "danbyte-first-paint"
const KEEP = [
  "show_filters",
  "float_filters",
  "menu_spacing",
  "menu_style",
] as const
type Kept = (typeof KEEP)[number]

function read(): Record<string, unknown> | null {
  try {
    const v: unknown = JSON.parse(localStorage.getItem(KEY) ?? "null")
    return v && typeof v === "object" ? (v as Record<string, unknown>) : null
  } catch {
    return null
  }
}

/** The preference as last seen here; undefined when it never was. */
export function seenPref(key: Kept): unknown {
  return typeof window === "undefined" ? undefined : read()?.[key]
}

/**
 * Whether the app can draw: at once for an account this browser knows, else
 * when its preferences are in. The first visit, and another person at a shared
 * computer, wait that one request on the splash.
 */
export function useFirstPaintPrefs(userId: number | null): boolean {
  const known = userId !== null && read()?.id === userId
  const q = useQuery({
    queryKey: ["user-prefs"],
    queryFn: () => api<UserPrefsResponse>("/api/me/prefs/"),
    staleTime: 60_000,
    enabled: userId !== null,
  })
  const values = q.data?.values
  useEffect(() => {
    if (userId === null || !values) return
    const next = Object.fromEntries(KEEP.map((k) => [k, values[k]]))
    try {
      localStorage.setItem(KEY, JSON.stringify({ id: userId, ...next }))
    } catch {
      /* storage blocked: every load waits for the preferences */
    }
  }, [userId, values])
  // Once drawn, it stays drawn: a menu that asks again after a failed read
  // must not bring the splash back.
  const drawn = useRef<number | null>(null)
  if (userId !== null && (known || !q.isLoading || q.failureCount > 0))
    drawn.current = userId
  return userId !== null && drawn.current === userId
}
