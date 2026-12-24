import { useMemo, useState } from "react"
import { useNavigate } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import type { ColumnDef } from "@tanstack/react-table"
import { Search } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { ComplianceSeverity, ReadyMade, ReadyMadeEntry } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { cn } from "@/lib/utils"
import { TagBadge } from "@/components/cells/tag-badge"
import { SEVERITIES } from "@/components/compliance/rule-form"
import { invalidateCompliance } from "@/components/compliance/compliance-shared"
import { DataTable } from "@/components/data-table"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"

const n = (count: number, one: string) =>
  `${count} ${one}${count === 1 ? "" : "s"}`

/** Where a name was found, in words. */
function sourceText(source: string): string {
  if (source.startsWith("winget:")) return "winget"
  if (source.startsWith("installer:")) return "the program's installer"
  if (source === "read") return "a Windows PC"
  if (source === "debian") return "Debian and Ubuntu"
  return "the IANA port list"
}

/** The list of common programs and ports, to make rules from with two ticks: tag it,
 * and not allowed. */
export function ReadyMadeRules() {
  const nav = useNavigate()
  const qc = useQueryClient()
  const q = useQuery({
    queryKey: ["tag-rules-ready-made"],
    queryFn: () => api<ReadyMade>("/api/tag-rules/ready-made/"),
    refetchOnWindowFocus: false,
  })
  const [group, setGroup] = useState("all")
  const [find, setFind] = useState("")
  const [mine, setMine] = useState(false)
  const [tag, setTag] = useState<Set<string>>(new Set())
  const [banned, setBanned] = useState<Set<string>>(new Set())
  const [severity, setSeverity] = useState<ComplianceSeverity>("warning")

  const add = useMutation({
    mutationFn: () =>
      api<{ added: number; compliance: number }>("/api/tag-rules/ready-made/", {
        method: "POST",
        body: JSON.stringify({
          items: [...new Set([...tag, ...banned])].map((key) => ({
            key,
            tag: tag.has(key),
            not_allowed: banned.has(key) ? severity : null,
          })),
        }),
      }),
    onSuccess: (d) => {
      toast.success(
        [
          d.added && `Added ${n(d.added, "tag rule")}`,
          d.compliance && `${n(d.compliance, "compliance rule")}`,
        ]
          .filter(Boolean)
          .join(" and ") || "Nothing to add"
      )
      for (const key of ["tag-rules", "tag-rules-ready-made", "tags"])
        void qc.invalidateQueries({ queryKey: [key] })
      void qc.invalidateQueries({ queryKey: ["compliance-rules"] })
      invalidateCompliance(qc)
      void nav(
        d.added
          ? { to: "/tags", search: { tab: "automatic" } as never }
          : { to: "/compliance", search: { tab: "rules" } }
      )
    },
    onError: (err) => apiErrorToast(err),
  })

  const data = q.data
  const words = find.trim().toLowerCase()
  const fits = (e: ReadyMadeEntry) =>
    (!mine || !!e.hosts) &&
    (!words ||
      e.name.toLowerCase().includes(words) ||
      e.looks_for.some((l) => l.toLowerCase().includes(words)))
  const found = (data?.entries ?? []).filter(fits)
  // What is on your hosts comes first.
  const rows = found
    .filter((e) => group === "all" || e.group === group)
    .sort((a, b) => Number(!!b.hosts) - Number(!!a.hosts))
  const columns = useMemo<ColumnDef<ReadyMadeEntry>[]>(() => {
    const toggle = (
      set: Set<string>,
      write: (s: Set<string>) => void,
      key: string
    ) => {
      const next = new Set(set)
      if (!next.delete(key)) next.add(key)
      write(next)
    }
    return [
      {
        id: "name",
        accessorKey: "name",
        header: "Name",
        cell: ({ row: { original: e } }) => (
          <span className="font-medium">{e.name}</span>
        ),
      },
      {
        id: "tag",
        header: "Tag it",
        cell: ({ row: { original: e } }) => {
          const done = e.added.includes("tag")
          return (
            <label className="inline-flex items-center gap-2">
              <Checkbox
                aria-label={`Tag ${e.name}`}
                checked={done || tag.has(e.key)}
                disabled={done || !data?.may.tag}
                onCheckedChange={() => toggle(tag, setTag, e.key)}
              />
              <TagBadge
                byRule
                tag={data?.tags[e.tag] ?? { name: e.tag, color: "" }}
              />
            </label>
          )
        },
      },
      {
        id: "banned",
        header: "Not allowed",
        cell: ({ row: { original: e } }) => {
          const done = e.added.includes("not_allowed")
          return (
            <Checkbox
              aria-label={`${e.name} is not allowed`}
              checked={done || banned.has(e.key)}
              // With its tag rule there already, the tick is on that rule's page.
              disabled={
                done || !data?.may.not_allowed || e.added.includes("tag")
              }
              onCheckedChange={() => toggle(banned, setBanned, e.key)}
            />
          )
        },
      },
      {
        id: "hosts",
        accessorFn: (e) => e.hosts ?? -1,
        header: "On your hosts",
        cell: ({ row: { original: e } }) =>
          e.hosts ? (
            <span className="num">{e.hosts.toLocaleString()}</span>
          ) : (
            <span className="text-muted-foreground">
              {e.hosts === null ? "-" : "None"}
            </span>
          ),
      },
      {
        id: "looks",
        accessorFn: (e) => e.looks_for.join(", "),
        header: "Looks for",
        cell: ({ row: { original: e } }) => (
          <div className="max-w-96 py-0.5 text-[12px] whitespace-normal text-muted-foreground">
            <div className="text-foreground">
              {e.looks_for.join(", ")}
              {e.publisher && ` by ${e.publisher}`}
            </div>
            <div>
              Name from {sourceText(e.source)}
              {!e.sure && ", likely"}
            </div>
            {e.one_user && (
              <div>Often installed for one user only, then not seen</div>
            )}
          </div>
        ),
      },
    ]
  }, [data, tag, banned])

  if (q.isError) return <QueryError error={q.error} />
  if (!data) return <Loading />
  const picked = [
    tag.size && n(tag.size, "tag rule"),
    banned.size && n(banned.size, "compliance rule"),
  ].filter(Boolean)

  return (
    <div className="space-y-4">
      <div className="flex gap-6">
        <nav aria-label="Groups" className="w-56 shrink-0 space-y-0.5">
          {[{ key: "all", label: "All" }, ...data.groups].map((g) => {
            const count =
              g.key === "all"
                ? found.length
                : found.filter((e) => e.group === g.key).length
            return (
              <button
                key={g.key}
                type="button"
                aria-pressed={group === g.key}
                onClick={() => setGroup(g.key)}
                className={cn(
                  "flex w-full items-center justify-between gap-2 rounded-md px-2 py-1 text-left text-[13px] whitespace-nowrap hover:bg-muted",
                  group === g.key && "bg-muted font-medium"
                )}
              >
                {g.label}
                <span className="num text-muted-foreground">{count}</span>
              </button>
            )
          })}
        </nav>
        <div className="min-w-0 flex-1">
          <div className="mb-3 flex flex-wrap items-center gap-4">
            <div className="relative w-64">
              <Search className="absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
              <Input
                value={find}
                onChange={(e) => setFind(e.target.value)}
                placeholder="Search programs…"
                aria-label="Search programs"
                className="h-8 pl-8 text-xs"
              />
            </div>
            <label className="inline-flex items-center gap-2 text-[13px]">
              <Checkbox
                checked={mine}
                onCheckedChange={(v) => setMine(v === true)}
              />
              Only what is on your hosts
            </label>
          </div>
          {rows.length === 0 ? (
            <EmptyState title="Nothing in the list matches." />
          ) : (
            <DataTable
              key={group}
              data={rows}
              columns={columns}
              flexColumn="looks"
              embedded
              unpaged
              pinnable={false}
            />
          )}
        </div>
      </div>
      <div className="sticky bottom-0 flex items-center justify-end gap-3 border-t border-border bg-background py-3">
        {banned.size > 0 && (
          <div className="flex items-center gap-2 text-[13px]">
            Severity
            <Select
              value={severity}
              onValueChange={(v) => setSeverity(v as ComplianceSeverity)}
            >
              <SelectTrigger className="h-8 w-32" aria-label="Severity">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {SEVERITIES.map((s) => (
                  <SelectItem key={s.value} value={s.value}>
                    {s.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        )}
        <Button
          variant="outline"
          onClick={() =>
            void nav({ to: "/tags", search: { tab: "automatic" } as never })
          }
        >
          Cancel
        </Button>
        <Button
          writes="POST /api/tag-rules/ready-made/"
          disabled={add.isPending || picked.length === 0}
          onClick={() => add.mutate()}
        >
          {add.isPending
            ? "Adding…"
            : picked.length
              ? `Add ${picked.join(" and ")}`
              : "Add rules"}
        </Button>
      </div>
    </div>
  )
}
