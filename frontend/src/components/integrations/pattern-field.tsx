import { useEffect, useState } from "react"
import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { VirtualizationSource } from "@/lib/api"
import { Field } from "@/components/forms"
import { SuggestInput } from "@/components/ui/suggest-input"

type Names = {
  total: number
  found: Partial<
    Record<string, { name: string; count: number; covered: boolean }[]>
  >
  matches?: { count: number; names: string[] }
}

const servers = (n: number) => `${n} server${n === 1 ? "" : "s"}`

/** A placement rule's pattern: free text that offers the names the last sync
 * found, and says what it would match right now. */
export function PatternField({
  source,
  scope,
  value,
  onChange,
  live,
  placeholder,
  info,
}: {
  source: VirtualizationSource
  scope: string
  value: string
  onChange: (v: string) => void
  /** Names read from the hypervisor just now, also those with no machine. */
  live: string[]
  placeholder?: string
  info?: string
}) {
  const url = `/api/virtualization-sources/${source.id}/names/`
  // Asked once the typing pauses.
  const [pattern, setPattern] = useState(value.trim())
  useEffect(() => {
    const later = setTimeout(() => setPattern(value.trim()), 250)
    return () => clearTimeout(later)
  }, [value])
  const key = ["virt-names", source.id, source.last_sync_at]
  const names = useQuery({ queryKey: key, queryFn: () => api<Names>(url) })
  const tried = useQuery({
    queryKey: [...key, scope, pattern],
    queryFn: () =>
      api<Names>(`${url}?${new URLSearchParams({ scope, pattern })}`),
    enabled: !!pattern,
    placeholderData: (before) => before,
  })

  const found = names.data?.found[scope] ?? []
  const known = new Set(found.map((f) => f.name))
  const notes = Object.fromEntries(
    found.map((f) => [
      f.name,
      `${servers(f.count)}${f.covered ? "" : ", no rule yet"}`,
    ])
  )
  const total = names.data?.total ?? 0
  const matches =
    value.trim() && pattern && total ? tried.data?.matches : undefined
  return (
    <Field label="Pattern" info={info}>
      <SuggestInput
        value={value}
        onChange={onChange}
        placeholder={placeholder}
        suggestions={[
          ...found.map((f) => f.name),
          ...live.filter((n) => !known.has(n)),
        ]}
        notes={notes}
      />
      {matches && (
        <p
          role="status"
          className={`mt-1 text-xs ${
            matches.count
              ? "text-muted-foreground"
              : "text-amber-700 dark:text-amber-400"
          }`}
        >
          {matches.count
            ? `Matches ${matches.count} of ${total}${
                matches.names.length
                  ? `: ${matches.names.join(", ")}${
                      matches.count > matches.names.length ? ", …" : ""
                    }`
                  : ""
              }`
            : `Matches none of the ${servers(total)}.`}
        </p>
      )}
    </Field>
  )
}
