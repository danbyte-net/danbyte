import { useState } from "react"
import { useQueries } from "@tanstack/react-query"
import { Plus, X } from "lucide-react"

import type { HasPart } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import type { BuilderOp, HasMatch, HasParts } from "@/lib/filter-expr"
import { choiceNames, interfaceSentence, isCountOp } from "@/lib/filter-expr"
import { PartControl } from "@/components/compliance/has-match"
import { refLabel } from "@/components/filter-expression"
import type { FieldSpec, RefInfo, RefRow } from "@/components/filter-expression"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Input } from "@/components/ui/input"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"

/** The parts that "untagged or tagged" is about. */
const VLANS = ["vlans", "vlan_refs"]

/** What a condition on interfaces asks: all parts are of the same interface. With
 * "every one" there are two lists, which ones and what they must have. Below it the
 * condition in words. */
export function InterfaceFields({
  spec,
  op,
  match,
  types = [],
  refs,
  onChange,
}: {
  spec: FieldSpec
  op: BuilderOp
  match: HasMatch
  types?: string[]
  refs?: Record<string, RefInfo>
  onChange: (next: HasMatch) => void
}) {
  const { must, at_least, ...which } = match
  const every = op === "every"
  const parts = spec.parts ?? []
  const shared = { spec, parts, types, refs }
  const names = useNames(parts, match, refs)
  const says = {
    ...which,
    ...(every ? { must: must ?? {} } : {}),
    ...(isCountOp(op) ? { at_least: at_least ?? 2 } : {}),
  }
  const enough = every
    ? Object.keys((must ?? {}) as HasParts).length > 0
    : Object.keys(which).length > 0
  const back = (next: HasParts): HasMatch => ({
    ...next,
    ...(must === undefined ? {} : { must }),
    ...(at_least === undefined ? {} : { at_least }),
  })

  return (
    <div className="space-y-1.5">
      {isCountOp(op) && (
        <div className="flex h-8 items-center gap-1.5 text-[12px]">
          <Input
            type="number"
            min={1}
            max={1000}
            value={at_least === undefined ? "2" : String(at_least)}
            onChange={(e) =>
              onChange({ ...match, at_least: Number(e.target.value) || "" })
            }
            aria-label="How many"
            className="h-8 w-20 text-[12px]"
          />
          interfaces with
        </div>
      )}
      {every && <Heading>Every interface with</Heading>}
      <Parts
        key={every ? "which" : "one"}
        {...shared}
        value={which as HasParts}
        first={every ? ["names"] : ["names", "link"]}
        onChange={(next) => onChange(back(next))}
      />
      {every && (
        <>
          <Heading>must have</Heading>
          <Parts
            {...shared}
            value={(must ?? {}) as HasParts}
            first={["link"]}
            onChange={(next) => onChange({ ...match, must: next })}
          />
        </>
      )}
      {enough && (
        <p className="text-[12px] text-muted-foreground">
          {interfaceSentence(
            { match: says, negated: op === "has_none" || op === "has_fewer" },
            names
          )}
          .
        </p>
      )}
    </div>
  )
}

function Heading({ children }: { children: string }) {
  return <p className="flex h-8 items-center text-[12px]">{children}</p>
}

/** One list of parts, a row each. */
function Parts({
  spec,
  parts,
  value,
  first,
  types,
  refs,
  onChange,
}: {
  spec: FieldSpec
  parts: HasPart[]
  value: HasParts
  /** The rows an empty list starts with. */
  first: string[]
  types: string[]
  refs?: Record<string, RefInfo>
  onChange: (next: HasParts) => void
}) {
  const tagging = parts.find((p) => p.key === "vlan_as")
  const rows = parts.filter((p) => p !== tagging)
  // In the order they were added, so a new one doesn't land between the others.
  const [opened, setOpened] = useState<string[]>(() => {
    const has = rows.filter((p) => p.key in value).map((p) => p.key)
    return has.length ? has : first
  })
  const all = [
    ...opened,
    ...rows.filter((p) => p.key in value).map((p) => p.key),
  ]
  const shown = [...new Set(all)].flatMap(
    (key) => rows.find((p) => p.key === key) ?? []
  )
  const more = rows.filter((p) => !shown.includes(p))
  const vlanRow = shown.find((p) => VLANS.includes(p.key))

  const set = (key: string, v: HasParts[string]) => {
    const next = { ...value }
    if (v === undefined) delete next[key]
    else next[key] = v
    // Tagged or not says nothing without a VLAN.
    if (!VLANS.some((k) => k in next)) delete next.vlan_as
    onChange(next)
  }

  return (
    <div className="space-y-1.5">
      {shown.map((p, i) => (
        <div key={p.key} className="flex items-center gap-1.5">
          <span className="w-32 shrink-0 text-[12px] whitespace-nowrap text-muted-foreground">
            {p.label}
          </span>
          <div className="flex min-w-0 flex-1 items-center gap-1.5">
            <PartControl
              part={p}
              value={value[p.key]}
              onChange={(v) => set(p.key, v as HasParts[string])}
              ask={{ field: spec.key, types, match: value }}
              refs={refs}
              className={p.kind === "vlans" ? "w-32" : "w-full"}
            />
            {tagging && p === vlanRow && (
              <Tagging
                part={tagging}
                value={value.vlan_as as string | undefined}
                disabled={!VLANS.some((k) => k in value)}
                onChange={(v) => set("vlan_as", v)}
              />
            )}
          </div>
          {i === 0 ? (
            <span className="w-7 shrink-0" />
          ) : (
            <Button
              type="button"
              variant="ghost"
              size="icon"
              className="h-7 w-7 shrink-0 text-muted-foreground hover:text-foreground"
              aria-label={`Remove ${p.label}`}
              onClick={() => {
                setOpened(opened.filter((k) => k !== p.key))
                set(p.key, undefined)
              }}
            >
              <X className="h-3.5 w-3.5" />
            </Button>
          )}
        </div>
      ))}
      {more.length > 0 && (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="-ml-1.5 h-6 px-1.5 text-[12px] text-muted-foreground"
            >
              <Plus className="h-3 w-3" /> More
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start">
            {more.map((p) => (
              <DropdownMenuItem
                key={p.key}
                onSelect={() => setOpened([...shown.map((x) => x.key), p.key])}
              >
                {p.label}
              </DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
      )}
    </div>
  )
}

const EITHER = "either"

function Tagging({
  part,
  value,
  disabled,
  onChange,
}: {
  part: HasPart
  value: string | undefined
  disabled: boolean
  onChange: (v: string | undefined) => void
}) {
  return (
    <Select
      value={value ?? EITHER}
      disabled={disabled}
      onValueChange={(v) => onChange(v === EITHER ? undefined : v)}
    >
      <SelectTrigger
        size="sm"
        className="w-44 shrink-0 text-[12px]"
        aria-label={part.label}
      >
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value={EITHER}>Untagged or tagged</SelectItem>
        {part.choices.map((c) => (
          <SelectItem key={c.value} value={c.value}>
            {c.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}

/** Names for the picked rows: from the rule, or from the list their picker read. */
function useNames(
  parts: HasPart[],
  match: HasMatch,
  refs: Record<string, RefInfo> = {}
): Record<string, { name?: string | null }> {
  const sides = [match, (match.must ?? {}) as HasParts]
  const picked = parts.filter((p) => p.ref && sides.some((s) => p.key in s))
  const lists = useQueries({
    queries: picked.map((p) => ({
      queryKey: ["expr-ref-options", p.ref!.api],
      queryFn: () => apiAll<RefRow>(p.ref!.api),
      staleTime: 5 * 60_000,
    })),
  })
  const out: Record<string, { name?: string | null }> = {
    ...choiceNames(parts),
    ...refs,
  }
  for (const q of lists)
    for (const row of q.data?.results ?? [])
      out[String(row.id)] = { name: refLabel(row) }
  return out
}
