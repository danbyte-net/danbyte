import { useEffect, useRef, useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { Plus } from "lucide-react"

import { api } from "@/lib/api"
import { partKey } from "@/lib/problem-parts"
import type { PartGroup, PartOption } from "@/lib/problem-parts"
import { useDebounced } from "@/lib/use-debounced"
import { cn } from "@/lib/utils"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import { PartIcon } from "./part-icon"
import { problemKey, useMoment } from "./use-problems"

export const partsOf = (problemId: string) =>
  `/api/problems/${problemId}/parts/`

/** What the server offers for `search`: the parts of the problem's own object
 * first, and only what the reader can open. */
export function usePartGroups(endpoint: string | undefined, search: string) {
  const asked = search.trim()
  const q = useDebounced(asked, 150)
  const found = useQuery({
    queryKey: problemKey("parts", endpoint ?? "", q),
    queryFn: () =>
      api<{ groups: PartGroup[] }>(
        `${endpoint}?search=${encodeURIComponent(q)}`
      ),
    select: (d) => d.groups,
    enabled: !!endpoint,
    staleTime: 30_000,
    placeholderData: (had) => had,
  })
  // While the answer is still the one of a letter before, Enter picks nothing.
  return { ...found, settled: q === asked && !found.isPlaceholderData }
}

/** The list under a field. The focus stays in the field, which moves
 * `active`. */
export function PartOptions({
  id,
  groups,
  active,
  onPick,
}: {
  id: string
  groups: PartGroup[]
  active: number
  onPick: (p: PartOption) => void
}) {
  const moment = useMoment()
  const list = useRef<HTMLDivElement>(null)
  useEffect(() => {
    list.current
      ?.querySelector("[aria-selected=true]")
      ?.scrollIntoView({ block: "nearest" })
  }, [active])
  // A dialog keeps the wheel for itself, and this list is outside of it.
  useEffect(() => {
    const el = list.current
    const keep = (e: WheelEvent) => e.stopPropagation()
    el?.addEventListener("wheel", keep, { passive: true })
    return () => el?.removeEventListener("wheel", keep)
  }, [])
  const starts = groups.map((_, i) =>
    groups.slice(0, i).reduce((n, g) => n + g.parts.length, 0)
  )
  return (
    <div
      ref={list}
      id={id}
      role="listbox"
      aria-label="Parts"
      className="max-h-80 overflow-y-auto overscroll-contain p-1"
    >
      {groups.map((g, gi) => (
        <div key={g.title} role="group" aria-label={g.title}>
          <div className="flex justify-between px-2 pt-2 pb-1 text-xs text-muted-foreground">
            <span>{g.title}</span>
            {g.more && <span>Type to find more</span>}
          </div>
          {g.parts.map((p, pi) => {
            const n = starts[gi] + pi
            return (
              <div
                key={partKey(p)}
                id={`${id}-${n}`}
                role="option"
                aria-selected={n === active}
                className={cn(
                  "flex cursor-pointer items-center gap-2 rounded px-2 py-1 text-[13px] hover:bg-muted",
                  n === active && "bg-muted"
                )}
                onMouseDown={(e) => {
                  e.preventDefault()
                  onPick(p)
                }}
              >
                <PartIcon kind={p.object_type} />
                <span className="min-w-0 truncate">
                  {p.where && (
                    <span className="text-muted-foreground">{p.where} </span>
                  )}
                  <span className="font-medium">{p.name}</span>
                  {p.version && <span className="num"> {p.version}</span>}
                  {p.note && (
                    <span className="text-muted-foreground"> {p.note}</span>
                  )}
                </span>
                <span className="ml-auto shrink-0 text-xs text-muted-foreground">
                  {p.fact?.kind === "alert" ? (
                    <Badge variant="destructive">Open alert</Badge>
                  ) : p.fact ? (
                    <span className="num">Changed {moment(p.fact.at)}</span>
                  ) : g.title === "Elsewhere" ? (
                    p.label
                  ) : null}
                </span>
              </div>
            )
          })}
        </div>
      ))}
    </div>
  )
}

/** A button that opens the field to add one part. */
export function AddPart({
  problemId,
  not,
  onPick,
  disabled,
}: {
  problemId: string
  /** The keys of the parts that are there already. */
  not: ReadonlySet<string>
  onPick: (p: PartOption) => void
  disabled?: boolean
}) {
  const [open, setOpen] = useState(false)
  return (
    <Popover open={open} onOpenChange={setOpen} modal>
      <PopoverTrigger asChild>
        <Button type="button" size="xs" variant="outline" disabled={disabled}>
          <Plus className="h-3.5 w-3.5" /> Add part
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-[26rem] gap-0 p-0">
        <Finder
          problemId={problemId}
          not={not}
          onPick={(p) => {
            setOpen(false)
            onPick(p)
          }}
        />
      </PopoverContent>
    </Popover>
  )
}

const LIST = "add-part-options"

function Finder({
  problemId,
  not,
  onPick,
}: {
  problemId: string
  not: ReadonlySet<string>
  onPick: (p: PartOption) => void
}) {
  const [search, setSearch] = useState("")
  const [active, setActive] = useState(0)
  const q = usePartGroups(partsOf(problemId), search)
  const groups = (q.data ?? [])
    .map((g) => ({ ...g, parts: g.parts.filter((p) => !not.has(partKey(p))) }))
    .filter((g) => g.parts.length)
  const all = groups.flatMap((g) => g.parts)
  const at = Math.min(active, all.length - 1)
  return (
    <>
      <div className="border-b border-border p-2">
        <Input
          autoFocus
          role="combobox"
          aria-label="Part"
          aria-expanded
          aria-controls={LIST}
          aria-activedescendant={at >= 0 ? `${LIST}-${at}` : undefined}
          placeholder="Search a part or any object…"
          value={search}
          onChange={(e) => {
            setSearch(e.target.value)
            setActive(0)
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              // Never the form around it.
              e.preventDefault()
              if (at >= 0 && q.settled) onPick(all[at])
            } else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
              e.preventDefault()
              const by = e.key === "ArrowDown" ? 1 : all.length - 1
              if (all.length) setActive((at + by) % all.length)
            }
          }}
        />
      </div>
      {q.isLoading ? (
        <Loading />
      ) : q.isError ? (
        <QueryError error={q.error} />
      ) : all.length ? (
        <PartOptions id={LIST} groups={groups} active={at} onPick={onPick} />
      ) : (
        <p className="p-4 text-center text-[13px] text-muted-foreground">
          Nothing found.
        </p>
      )}
    </>
  )
}
