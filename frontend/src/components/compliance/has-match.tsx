import { useRef, useState } from "react"
import { keepPreviousData, useQuery } from "@tanstack/react-query"
import { Plus, X } from "lucide-react"

import { api } from "@/lib/api"
import type { HasPart } from "@/lib/api"
import type { HasMatch, VersionCond } from "@/lib/filter-expr"
import { cn } from "@/lib/utils"
import { useDebounced } from "@/lib/use-debounced"
import { PillValues, RefPills } from "@/components/filter-expression"
import type { FieldSpec, RefInfo } from "@/components/filter-expression"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Input } from "@/components/ui/input"
import { Popover, PopoverAnchor, PopoverContent } from "@/components/ui/popover"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Textarea } from "@/components/ui/textarea"

const ANY = "any"

/** What a condition on software, a service or a port looks for: the name (or
 * port) and version first, the rest from "More". */
export function HasMatchFields({
  spec,
  match,
  types,
  refs,
  onChange,
}: {
  spec: FieldSpec | undefined
  match: HasMatch
  types?: string[]
  refs?: Record<string, RefInfo>
  onChange: (next: HasMatch) => void
}) {
  const parts = spec?.parts ?? []
  const [opened, setOpened] = useState<string[]>([])
  const set = (key: string, value: HasMatch[string] | undefined) => {
    const next = { ...match }
    if (value === undefined) delete next[key]
    else next[key] = value
    onChange(next)
  }
  const first = parts.at(0)
  const version = parts.find((p) => p.kind === "version")
  const rest = parts.filter((p) => p !== first && p !== version)
  const isShown = (p: HasPart) => p.key in match || opened.includes(p.key)
  const shown = rest.filter(isShown)
  const more = rest.filter((p) => !isShown(p))
  if (!spec || !first) return null
  const ask = { field: spec.key, types: types ?? [], match }

  return (
    <div className="space-y-1.5">
      <div className="group/version flex flex-wrap items-start gap-1.5">
        <PartControl
          part={first}
          value={match[first.key]}
          onChange={(v) => set(first.key, v)}
          ask={ask}
          refs={refs}
          className="min-w-40 flex-1"
        />
        {version && (
          <VersionFields
            part={version}
            value={match[version.key] as VersionCond | undefined}
            onChange={(v) => set(version.key, v)}
            ask={ask}
          />
        )}
        {more.length > 0 && (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="h-8 px-1.5 text-[12px] text-muted-foreground"
              >
                <Plus className="h-3 w-3" /> More
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start">
              {more.map((p) => (
                <DropdownMenuItem
                  key={p.key}
                  onSelect={() => setOpened([...opened, p.key])}
                >
                  {p.label}
                </DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>
        )}
      </div>
      {shown.map((p) => (
        <div key={p.key} className="flex items-center gap-1.5">
          <span className="w-36 shrink-0 text-[12px] whitespace-nowrap text-muted-foreground">
            {p.label}
          </span>
          <div className="min-w-0 flex-1">
            <PartControl
              part={p}
              value={match[p.key]}
              onChange={(v) => set(p.key, v)}
              ask={ask}
              refs={refs}
              className="w-full"
            />
          </div>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className="h-7 w-7 text-muted-foreground hover:text-foreground"
            aria-label={`Remove ${p.label}`}
            onClick={() => {
              setOpened(opened.filter((k) => k !== p.key))
              set(p.key, undefined)
            }}
          >
            <X className="h-3.5 w-3.5" />
          </Button>
        </div>
      ))}
    </div>
  )
}

/** The parts that are a list to type, with an example. */
const LISTS: Record<string, string> = {
  ports: "Ports, such as 23, 3389",
  vlans: "10, 20",
  networks: "10.0.10.0/24",
  speeds: "10G",
}

export interface Ask {
  field: string
  types: string[]
  match: HasMatch
}

export function PartControl({
  part,
  value,
  onChange,
  ask,
  refs,
  className,
}: {
  part: HasPart
  value: HasMatch[string] | undefined
  onChange: (v: HasMatch[string] | undefined) => void
  ask: Ask
  refs?: Record<string, RefInfo>
  className?: string
}) {
  if (part.kind === "names")
    return (
      <NamesInput
        label={part.label}
        part={part.key}
        value={(value as string[] | undefined) ?? []}
        onChange={(v) => onChange(v.length ? v : undefined)}
        ask={ask}
        className={className}
      />
    )
  if (part.kind in LISTS)
    return (
      <ListInput
        label={part.label}
        placeholder={LISTS[part.kind]}
        value={((value as (string | number)[] | undefined) ?? []).map(String)}
        onChange={(v) => onChange(v.length ? v : undefined)}
        className={className}
      />
    )
  if (part.kind === "ref" && part.ref)
    return (
      <RefPills
        source={part.ref}
        values={(value as string[] | undefined) ?? []}
        onChange={(v) => onChange(v.length ? v : undefined)}
        refs={refs}
      />
    )
  if (part.kind === "choices")
    return (
      <PillValues
        values={(value as string[] | undefined) ?? []}
        onChange={(v) => onChange(v.length ? v : undefined)}
        options={part.choices}
        noun={part.label.toLowerCase()}
      />
    )
  if (part.kind === "bool" || part.kind === "choice") {
    const options =
      part.kind === "bool"
        ? [
            { value: "true", label: "Yes" },
            { value: "false", label: "No" },
          ]
        : part.choices
    return (
      <Select
        value={value === undefined ? undefined : String(value)}
        onValueChange={(v) => onChange(part.kind === "bool" ? v === "true" : v)}
      >
        <SelectTrigger
          size="sm"
          className="w-auto min-w-32 text-[12px]"
          aria-label={part.label}
        >
          <SelectValue placeholder="Pick…" />
        </SelectTrigger>
        <SelectContent>
          {options.map((o) => (
            <SelectItem key={o.value} value={o.value}>
              {o.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    )
  }
  if (part.kind === "days")
    return (
      <div className="flex items-center gap-1.5 text-[12px]">
        <Input
          type="number"
          min={1}
          max={365}
          value={value === undefined ? "" : String(value)}
          onChange={(e) =>
            onChange(e.target.value ? Number(e.target.value) : undefined)
          }
          aria-label={part.label}
          className="h-8 w-20 text-[12px]"
        />
        days
      </div>
    )
  return (
    <Input
      value={(value as string | undefined) ?? ""}
      onChange={(e) => onChange(e.target.value || undefined)}
      aria-label={part.label}
      className="h-8 w-full text-[12px]"
    />
  )
}

const split = (text: string) =>
  text
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean)

/** Several values in one input, comma-separated. */
function ListInput({
  label,
  placeholder,
  value,
  onChange,
  className,
}: {
  label: string
  placeholder: string
  value: string[]
  onChange: (v: string[]) => void
  className?: string
}) {
  const [text, setText] = useState(value.join(", "))
  return (
    <Input
      value={text}
      onChange={(e) => {
        setText(e.target.value)
        onChange(split(e.target.value))
      }}
      placeholder={placeholder}
      aria-label={label}
      className={cn("h-8 text-[12px]", className)}
    />
  )
}

interface Counted {
  value: string
  hosts: number
}

/** What is installed now, asked of the server while a list is open. */
function useInstalled(ask: Ask, extra: Record<string, unknown>, on: boolean) {
  const key = useDebounced(
    JSON.stringify({
      object_types: ask.types,
      field: ask.field,
      match: { ...ask.match, version: undefined },
      ...extra,
    }),
    250
  )
  return useQuery({
    queryKey: ["compliance-installed", key],
    queryFn: () =>
      api<{ results: Counted[] }>("/api/compliance/installed/", {
        method: "POST",
        body: key,
      }),
    enabled: on,
    staleTime: 60_000,
    placeholderData: keepPreviousData,
  })
}

const hostsText = (n: number) =>
  `${n.toLocaleString()} ${n === 1 ? "host" : "hosts"}`

/** An input that offers what is there, each with its number of hosts. Anything
 * else can be typed. */
function Suggest({
  value,
  onChange,
  onPick,
  options,
  onOpen,
  label,
  placeholder,
  className,
  listClassName = "w-[28rem]",
  wraps = false,
}: {
  /** Grows with what is in it, for a list. */
  wraps?: boolean
  listClassName?: string
  value: string
  onChange: (v: string) => void
  onPick: (v: string) => void
  options: Counted[]
  onOpen: (open: boolean) => void
  label: string
  placeholder: string
  className?: string
}) {
  const [open, setOpenState] = useState(false)
  const anchor = useRef<HTMLDivElement>(null)
  const setOpen = (o: boolean) => {
    setOpenState(o)
    onOpen(o)
  }
  const Box: React.ElementType = wraps ? Textarea : Input
  return (
    <Popover open={open && options.length > 0} onOpenChange={setOpen}>
      <PopoverAnchor asChild>
        <div ref={anchor} className={className}>
          <Box
            value={value}
            onChange={(
              e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>
            ) => {
              onChange(e.target.value.replaceAll("\n", " "))
              setOpen(true)
            }}
            onFocus={() => setOpen(true)}
            onKeyDown={(e: React.KeyboardEvent) => {
              if (wraps && e.key === "Enter") e.preventDefault()
              if (e.key === "Escape" || e.key === "Tab") setOpen(false)
            }}
            placeholder={placeholder}
            aria-label={label}
            autoComplete="off"
            className={
              wraps
                ? "min-h-8 resize-none py-1.5 text-[12px] md:text-[12px]"
                : "h-8 w-full text-[12px]"
            }
          />
        </div>
      </PopoverAnchor>
      <PopoverContent
        align="start"
        className={cn("block max-h-64 overflow-y-auto p-1", listClassName)}
        onOpenAutoFocus={(e) => e.preventDefault()}
        onInteractOutside={(e) => {
          if (anchor.current?.contains(e.target as Node)) e.preventDefault()
        }}
      >
        {options.map((o) => (
          <button
            key={o.value}
            type="button"
            className="flex w-full items-baseline gap-3 rounded-md px-2 py-1 text-left text-[12px] hover:bg-accent"
            onClick={() => {
              onPick(o.value)
              setOpen(false)
            }}
          >
            <span className="min-w-0 flex-1 truncate">
              {o.value || "No version"}
            </span>
            <span className="shrink-0 text-muted-foreground">
              {hostsText(o.hosts)}
            </span>
          </button>
        ))}
      </PopoverContent>
    </Popover>
  )
}

/** Names with the ones that are installed to pick from. */
export function NamesInput({
  label,
  part,
  value,
  onChange,
  ask,
  className,
}: {
  label: string
  part: string
  value: string[]
  onChange: (v: string[]) => void
  ask: Ask
  className?: string
}) {
  const [text, setText] = useState(value.join(", "))
  const [open, setOpen] = useState(false)
  // The name being typed is the one behind the last comma.
  const at = text.lastIndexOf(",") + 1
  const typed = text.slice(at).trim()
  const q = useInstalled(
    { ...ask, match: { ...ask.match, [part]: undefined as never } },
    { search: typed.replaceAll("*", "") },
    open
  )
  const write = (t: string) => {
    setText(t)
    onChange(split(t))
  }
  return (
    <Suggest
      value={text}
      onChange={write}
      onPick={(name) =>
        write(`${text.slice(0, at)}${at ? " " : ""}${name}`.trim())
      }
      options={q.data?.results ?? []}
      onOpen={setOpen}
      label={label}
      placeholder={
        ask.field === "windows_role"
          ? "Name, such as Web Server (IIS)"
          : ask.field === "antivirus"
            ? "Any antivirus"
            : ask.field === "interface"
              ? "Gi1/0/1, or Gi1/0/*"
              : "Name, such as TeamViewer*"
      }
      className={className}
      wraps
    />
  )
}

/** How a version is compared, and with what; offers the ones that are installed. */
export function VersionFields({
  part,
  value,
  onChange,
  ask,
  required = false,
}: {
  part: HasPart
  value: VersionCond | undefined
  onChange: (v: VersionCond | undefined) => void
  ask: Ask
  /** No "Any version". */
  required?: boolean
}) {
  const [open, setOpen] = useState(false)
  const q = useInstalled(ask, {}, open)
  const options = (q.data?.results ?? []).filter((o) => o.value)
  const cmp = value?.cmp ?? ANY
  const input = (key: "value" | "to", label: string) => (
    <Suggest
      value={value?.[key] ?? ""}
      onChange={(v) => onChange({ ...value!, [key]: v })}
      onPick={(v) => onChange({ ...value!, [key]: v })}
      options={options}
      onOpen={setOpen}
      label={label}
      placeholder="11"
      className="w-24"
      listClassName="w-52"
    />
  )
  const hint = value ? versionHint(value) : ""
  return (
    <>
      <Select
        value={cmp}
        onValueChange={(v) =>
          onChange(
            v === ANY
              ? undefined
              : v === "unknown"
                ? { cmp: v }
                : { ...value, cmp: v }
          )
        }
      >
        <SelectTrigger
          size="sm"
          className="w-36 text-[12px]"
          aria-label="Version"
        >
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {!required && <SelectItem value={ANY}>Any version</SelectItem>}
          {part.choices.map((c) => (
            <SelectItem key={c.value} value={c.value}>
              {VERSION_LABELS[c.value] ?? c.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      {value && cmp !== "unknown" && input("value", "Version number")}
      {cmp === "between" && (
        <>
          <span className="text-[12px]">and</span>
          {input("to", "Last version")}
        </>
      )}
      {hint && (
        <p className="hidden basis-full text-[12px] text-muted-foreground group-focus-within/version:block">
          {hint}
        </p>
      )}
    </>
  )
}

const VERSION_LABELS: Record<string, string> = {
  is: "Version is",
  is_not: "Version is not",
  lt: "Older than",
  lte: "This or older",
  gt: "Newer than",
  gte: "This or newer",
  between: "Between",
  unknown: "Version unknown",
}

/** "Matches 11.4, not 12.0": how far a version as written reaches. */
export function versionHint({ cmp, value = "", to = "" }: VersionCond): string {
  const step = (v: string, by: number) => {
    const parts = v.split(".").map(Number)
    parts[parts.length - 1] += by
    return parts[parts.length - 1] < 0 ? "" : parts.join(".")
  }
  const plain = (v: string) => /^\d{1,9}(\.\d{1,9})*$/.test(v)
  if (!plain(value) || (cmp === "between" && !plain(to))) return ""
  const inside = `${value}.4`
  const next = `${step(value, 1)}.0`
  const before = step(value, -1)
  switch (cmp) {
    case "is":
    case "lte":
      return `Matches ${inside}, not ${next}.`
    case "is_not":
    case "gt":
      return `Matches ${next}, not ${inside}.`
    case "lt":
      return before ? `Matches ${before}.4, not ${value}.0.` : ""
    case "gte":
      return before
        ? `Matches ${inside}, not ${before}.4.`
        : `Matches ${inside}.`
    case "between":
      return `Matches ${to}.4, not ${step(to, 1)}.0.`
  }
  return ""
}
