import { Fragment, useState } from "react"
import { Link } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ChevronDown, ChevronRight, Pencil } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import type {
  ComplianceSeverity,
  ReadyMade,
  ReadyMadeOptions,
  ReadyMadeUse,
  TagOption,
} from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { cn } from "@/lib/utils"
import { TagBadge } from "@/components/cells/tag-badge"
import { invalidateCompliance } from "@/components/compliance/compliance-shared"
import { SEVERITIES } from "@/components/compliance/rule-form"
import { FormTags } from "@/components/forms/tags"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { ReadyMadeRow } from "@/components/tag-rules/ready-made-row"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { InfoTip } from "@/components/ui/info-tip"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"

const KEY = "tag-rules-ready-made"

const count = (n: number, one: string) =>
  `${n.toLocaleString()} ${one}${n === 1 ? "" : "s"}`

/** What was done in a row and is not saved yet. */
interface Pick {
  enabled?: boolean
  ban?: boolean
  /** Another tag than the proposed one. */
  tagId?: number
  options?: ReadyMadeOptions
}

const ASKS: Record<string, string> = {
  "use-pc-on-server": "Which roles are servers?",
  "use-remote-scada": "Which roles are SCADA?",
  "use-server-on-pc": "Which roles are PCs?",
  "use-missing": "Which program?",
  "use-old-programs": "Which versions?",
  "use-old-dotnet": "Which versions?",
}

/** Does it have all it needs, with what was chosen since? */
function isReady(use: ReadyMadeUse, o: ReadyMadeOptions | undefined): boolean {
  if (use.rule) return true
  if (!o || use.kind === "eol" || use.kind === "fixed") return !use.needs
  if (use.kind === "missing") return o.names.length > 0
  if (use.kind === "days") return !!o.days
  if (use.needs === "roles" && !o.roles.length) return false
  return use.kind === "versions"
    ? o.programs.some((k) => o.versions[k])
    : o.programs.length > 0
}

/** The ready-made rules as a list of switches: one question, one rule each. */
export function ReadyMadeRules() {
  const qc = useQueryClient()
  const q = useQuery({
    queryKey: [KEY],
    queryFn: () => api<ReadyMade>("/api/tag-rules/ready-made/"),
    refetchOnWindowFocus: false,
  })
  const [picks, setPicks] = useState<Record<string, Pick>>({})
  const [open, setOpen] = useState<Set<string>>(new Set())
  const [severity, setSeverity] = useState<ComplianceSeverity>("warning")

  const uses = q.data?.uses ?? []
  const pickOf = (u: ReadyMadeUse): Pick => picks[u.key] ?? {}
  const isOn = (u: ReadyMadeUse) =>
    pickOf(u).enabled ?? u.rule?.enabled ?? false
  const on = uses.filter((u) => isOn(u) && !u.rule?.enabled)
  const off = uses.filter((u) => !isOn(u) && u.rule?.enabled)
  const bans = (u: ReadyMadeUse) => !!pickOf(u).ban && isOn(u)
  const banned = uses.filter(
    (u) => bans(u) && u.rule?.enabled && !u.rule.not_allowed
  )
  const changes = [...on, ...off, ...banned]

  const save = useMutation({
    mutationFn: () =>
      api<{ on: number; off: number }>("/api/tag-rules/ready-made/", {
        method: "POST",
        body: JSON.stringify({
          items: changes.map((u) => ({
            key: u.key,
            enabled: isOn(u),
            not_allowed:
              bans(u) || (u.kind === "eol" && !u.rule) ? severity : null,
            ...(u.rule
              ? {}
              : { tag_id: pickOf(u).tagId, options: pickOf(u).options }),
          })),
        }),
      }),
    onSuccess: (d) => {
      toast.success(
        [
          d.on && `Turned on ${count(d.on, "rule")}`,
          d.off && `${d.on ? "turned" : "Turned"} off ${count(d.off, "rule")}`,
        ]
          .filter(Boolean)
          .join(", ") || "Saved"
      )
      setPicks({})
      for (const key of ["tag-rules", KEY, "tags", "tags-picker"])
        void qc.invalidateQueries({ queryKey: [key] })
      void qc.invalidateQueries({ queryKey: ["compliance-rules"] })
      invalidateCompliance(qc)
    },
    onError: (err) => apiErrorToast(err),
  })

  if (q.isError) return <QueryError error={q.error} />
  if (!q.data) return <Loading />

  const set = (u: ReadyMadeUse, patch: Pick) =>
    setPicks({ ...picks, [u.key]: { ...pickOf(u), ...patch } })
  const toggle = (key: string) => {
    const next = new Set(open)
    if (!next.delete(key)) next.add(key)
    setOpen(next)
  }
  // Where a row stands follows what is saved, so it never moves under the mouse.
  const sections: {
    label: string
    link?: React.ReactNode
    rows: ReadyMadeUse[]
  }[] = [
    { label: "On your hosts now", rows: uses.filter((u) => u.hosts) },
    { label: "Nothing found", rows: uses.filter((u) => u.hosts === 0) },
    {
      label: "Not known yet: not read on any host",
      link: <Discovery />,
      rows: uses.filter((u) => u.waits === "read"),
    },
    {
      label: "Not known yet: the ports were not scanned",
      link: <Discovery />,
      rows: uses.filter((u) => u.waits === "scan"),
    },
    {
      label: "Not known yet: no platform has end-of-life data",
      rows: uses.filter((u) => u.waits === "platform"),
    },
    { label: "Needs an answer from you", rows: uses.filter((u) => u.needs) },
    {
      label: "Not known",
      rows: uses.filter((u) => u.hosts === null && !u.waits && !u.needs),
    },
  ]
  const both = on.length > 0 && off.length > 0
  const label = [
    on.length && `Turn on ${both ? on.length : count(on.length, "rule")}`,
    off.length &&
      `${both ? "turn" : "Turn"} off ${both ? off.length : count(off.length, "rule")}`,
  ]
    .filter(Boolean)
    .join(", ")

  return (
    <div className="space-y-4">
      <Table className="text-[13px]">
        <TableHeader>
          <TableRow className="hover:bg-transparent">
            <TableHead>Rule</TableHead>
            <TableHead className="w-20 text-right">Hosts</TableHead>
            <TableHead className="w-24 pl-8">Enabled</TableHead>
            <TableHead className="w-56">Tag</TableHead>
            <TableHead className="w-28">Not allowed</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {sections
            .filter((s) => s.rows.length)
            .map((s) => (
              <Fragment key={s.label}>
                <TableRow className="hover:bg-transparent">
                  <TableCell
                    colSpan={5}
                    className="pt-6 pb-2 text-xs font-medium text-muted-foreground"
                  >
                    {s.label}
                    {s.link}
                  </TableCell>
                </TableRow>
                {s.rows.map((u) => {
                  const isOpen = open.has(u.key)
                  const pick = pickOf(u)
                  const ready = isReady(u, pick.options)
                  const checked = isOn(u)
                  return (
                    <Fragment key={u.key}>
                      <TableRow className={cn(isOpen && "border-0")}>
                        <TableCell className="py-2">
                          <div className="flex items-start gap-2">
                            <button
                              type="button"
                              aria-expanded={isOpen}
                              aria-label={`Open ${u.name}`}
                              className="mt-0.5"
                              onClick={() => toggle(u.key)}
                            >
                              {isOpen ? (
                                <ChevronDown className="size-4 text-muted-foreground" />
                              ) : (
                                <ChevronRight className="size-4 text-muted-foreground" />
                              )}
                            </button>
                            <div>
                              <div className="flex items-center gap-2">
                                <button
                                  type="button"
                                  className="font-medium"
                                  onClick={() => toggle(u.key)}
                                >
                                  {u.name}
                                </button>
                                {u.info && <InfoTip>{u.info}</InfoTip>}
                                {u.rule && <RuleLink rule={u.rule} />}
                              </div>
                              <div className="text-xs text-muted-foreground">
                                {u.about}
                              </div>
                            </div>
                          </div>
                        </TableCell>
                        <TableCell className="num text-right">
                          {u.hosts ? (
                            u.hosts.toLocaleString()
                          ) : (
                            <span className="text-muted-foreground">
                              {u.hosts === 0 ? "0" : "-"}
                            </span>
                          )}
                        </TableCell>
                        {!ready ? (
                          <TableCell colSpan={3} className="pl-8">
                            {u.needs === "eol" ? (
                              <Button asChild variant="outline" size="sm">
                                <Link to="/settings/lifecycle">
                                  Turn on end-of-life data
                                </Link>
                              </Button>
                            ) : (
                              <Button
                                variant="outline"
                                size="sm"
                                disabled={!u.may}
                                onClick={() =>
                                  setOpen(new Set([...open, u.key]))
                                }
                              >
                                {ASKS[u.key] && u.needs !== "programs"
                                  ? ASKS[u.key]
                                  : "Which programs?"}
                              </Button>
                            )}
                          </TableCell>
                        ) : (
                          <>
                            <TableCell className="pl-8">
                              <Checkbox
                                aria-label={`Turn on ${u.name}`}
                                checked={checked}
                                disabled={!u.may}
                                onCheckedChange={(v) =>
                                  set(u, { enabled: v === true })
                                }
                              />
                            </TableCell>
                            <TableCell>
                              <RowTag
                                use={u}
                                chosen={pick.tagId}
                                onChange={(tagId) => set(u, { tagId })}
                              />
                            </TableCell>
                            <TableCell>
                              <Checkbox
                                aria-label={`${u.name} is not allowed`}
                                checked={
                                  u.kind === "eol"
                                    ? checked
                                    : !!u.rule?.not_allowed || bans(u)
                                }
                                // Set already: the rule's own page takes it away.
                                disabled={
                                  !checked ||
                                  !u.may ||
                                  !q.data.may_ban ||
                                  u.kind === "eol" ||
                                  !!u.rule?.not_allowed
                                }
                                onCheckedChange={(v) =>
                                  set(u, { ban: v === true })
                                }
                              />
                            </TableCell>
                          </>
                        )}
                      </TableRow>
                      {isOpen && (
                        <TableRow className="hover:bg-transparent">
                          <TableCell
                            colSpan={5}
                            className="pt-3 pb-5 pl-9 whitespace-normal"
                          >
                            <ReadyMadeRow
                              use={u}
                              options={pick.options}
                              onChange={(options) => set(u, { options })}
                            />
                          </TableCell>
                        </TableRow>
                      )}
                    </Fragment>
                  )
                })}
              </Fragment>
            ))}
        </TableBody>
      </Table>
      <div className="sticky bottom-0 flex items-center justify-end gap-3 border-t border-border bg-background py-3 text-[13px]">
        <span className="mr-auto text-muted-foreground">{offText(off)}</span>
        {uses.some((u) => bans(u) || (u.kind === "eol" && on.includes(u))) && (
          <div className="flex items-center gap-2">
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
          disabled={!changes.length}
          onClick={() => setPicks({})}
        >
          Undo
        </Button>
        <Button
          writes="POST /api/tag-rules/ready-made/"
          disabled={save.isPending || !changes.length}
          onClick={() => save.mutate()}
        >
          {save.isPending ? "Saving…" : label || "Save"}
        </Button>
      </div>
    </div>
  )
}

/** "The tag goes from 6 hosts." for what is being switched off. */
function offText(off: ReadyMadeUse[]): string {
  const gone = off.filter((u) => u.rule && !u.rule.keep && u.rule.tagged)
  const stays = off.filter((u) => u.rule?.keep && u.rule.tagged)
  const sum = (rows: ReadyMadeUse[]) =>
    rows.reduce((n, u) => n + (u.rule?.tagged ?? 0), 0)
  if (gone.length === 1)
    return `The tag ${gone[0].rule!.tags.map((t) => t.name).join(", ")} goes from ${count(sum(gone), "host")}. The rule stays.`
  if (gone.length)
    return `${sum(gone).toLocaleString()} tags go from their hosts. The rules stay.`
  if (stays.length) return "The tag stays on its hosts."
  return off.length ? "No host has its tag." : ""
}

const Discovery = () => (
  <Link
    to="/discovery"
    className="ml-2 text-foreground underline underline-offset-2"
  >
    Set it up in Discovery
  </Link>
)

function RuleLink({ rule }: { rule: NonNullable<ReadyMadeUse["rule"]> }) {
  const to = rule.kind === "tag" ? "/tag-rules/$id" : "/compliance-rules/$id"
  return (
    <span className="flex items-center gap-2 text-xs whitespace-nowrap">
      {rule.changed && <Badge variant="outline">Changed</Badge>}
      <Link
        to={to}
        params={{ id: rule.id }}
        className="text-muted-foreground underline underline-offset-2 hover:text-foreground"
      >
        {rule.changed ? rule.name : "Open rule"}
      </Link>
    </span>
  )
}

/** The rule's tags, or the one it will get, which can be changed until then. */
function RowTag({
  use,
  chosen,
  onChange,
}: {
  use: ReadyMadeUse
  chosen: number | undefined
  onChange: (id: number | undefined) => void
}) {
  const [open, setOpen] = useState(false)
  const tags = useQuery({
    queryKey: ["tags-picker"],
    queryFn: () => apiAll<TagOption>("/api/tags/"),
    staleTime: 10 * 60_000,
    enabled: open || chosen !== undefined,
  })
  if (use.rule)
    return (
      <span className="flex flex-wrap gap-1">
        {use.rule.tags.map((t) => (
          <TagBadge key={t.id} byRule tag={t} />
        ))}
      </span>
    )
  const badge = (
    <TagBadge
      byRule
      tag={tags.data?.results.find((t) => t.id === chosen) ?? use.tag}
    />
  )
  if (!use.may) return badge
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          type="button"
          aria-label={`Change the tag of ${use.name}`}
          className="group inline-flex items-center gap-1.5"
        >
          {badge}
          <Pencil className="size-3 text-muted-foreground opacity-60 group-hover:opacity-100" />
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-80">
        <FormTags
          label="Tag"
          creatable
          value={[chosen ?? use.tag.id].filter((id) => id !== undefined)}
          onChange={(ids) => {
            onChange(ids.at(-1))
            if (ids.length) setOpen(false)
          }}
        />
      </PopoverContent>
    </Popover>
  )
}
