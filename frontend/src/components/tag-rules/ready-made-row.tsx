import { useState } from "react"
import { Link } from "@tanstack/react-router"
import { keepPreviousData, useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { ReadyMadeDetail, ReadyMadeOptions, ReadyMadeUse } from "@/lib/api"
import { useDebounced } from "@/lib/use-debounced"
import { NamesInput } from "@/components/compliance/has-match"
import { RefPills } from "@/components/filter-expression"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { InfoTip } from "@/components/ui/info-tip"
import { Input } from "@/components/ui/input"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"

const HOST_TYPES = ["device", "virtualmachine"]
const WHY = {
  supported: "Oldest still supported",
  faults: "Older ones have known faults",
  "": "",
}

/** An opened row of the ready-made rules: what it looks for, to choose from, and the
 * hosts it hits with that. Once it has a rule the choices are the rule's. */
export function ReadyMadeRow({
  use,
  options,
  onChange,
}: {
  use: ReadyMadeUse
  options: ReadyMadeOptions | undefined
  onChange: (o: ReadyMadeOptions) => void
}) {
  const [all, setAll] = useState(false)
  const sent = useDebounced(JSON.stringify(options ?? null), 300)
  const q = useQuery({
    queryKey: ["tag-rules-ready-made", use.key, sent, all, use.rule?.enabled],
    queryFn: () =>
      api<ReadyMadeDetail>(`/api/tag-rules/ready-made/${use.key}/`, {
        method: "POST",
        body: JSON.stringify({ options: JSON.parse(sent), all }),
      }),
    placeholderData: keepPreviousData,
    refetchOnWindowFocus: false,
    retry: false,
  })
  if (!q.data) return q.isError ? <QueryError error={q.error} /> : <Loading />
  const d = q.data
  const now = options ?? d.options
  const fixed = !!use.rule || !use.may
  const set = (patch: Partial<ReadyMadeOptions>) =>
    onChange({ ...now, ...patch })

  return (
    <div className="space-y-5">
      {d.place && (
        <div className="flex items-center gap-3">
          <span className="whitespace-nowrap">{d.place.name}</span>
          <div className={fixed ? "pointer-events-none" : "min-w-72"}>
            <RefPills
              source={d.place.ref}
              values={now.roles}
              refs={d.place.refs}
              onChange={(roles) => set({ roles })}
            />
          </div>
          {d.place.guessed && !options && (
            <span className="text-xs text-muted-foreground">
              Found by their name. Check them.
            </span>
          )}
        </div>
      )}
      {use.kind === "missing" && !fixed && (
        <NamesInput
          label="Program"
          part="names"
          value={now.names}
          onChange={(names) => set({ names })}
          ask={{ field: "package", types: HOST_TYPES, match: {} }}
          className="w-96"
        />
      )}
      {use.kind === "missing" && fixed && <div>{now.names.join(", ")}</div>}
      {use.kind === "days" && (
        <label className="flex items-center gap-2">
          {use.days_of} {use.days_of.endsWith("s") ? "are" : "is"} older than
          <Input
            type="number"
            min={1}
            max={365}
            value={now.days ?? ""}
            disabled={fixed}
            onChange={(e) =>
              set({ days: e.target.value ? Number(e.target.value) : null })
            }
            aria-label="Days"
            className="h-7 w-20 text-xs"
          />
          days
        </label>
      )}
      {use.kind === "versions" ? (
        <Versions d={d} now={now} fixed={fixed} set={set} />
      ) : (
        d.programs.length > 0 && (
          <Programs d={d} now={now} fixed={fixed} set={set} />
        )
      )}
      {use.rule && use.kind !== "eol" && (
        <p className="text-xs text-muted-foreground">
          Change what it looks for{" "}
          <Link
            to="/tag-rules/$id/edit"
            params={{ id: use.rule.id }}
            className="text-foreground underline underline-offset-2"
          >
            in the rule
          </Link>
          .
        </p>
      )}
      {q.isError ? (
        <QueryError error={q.error} />
      ) : (
        <Hosts
          d={d}
          waits={use.waits}
          onAll={all ? undefined : () => setAll(true)}
        />
      )}
    </div>
  )
}

interface Part {
  d: ReadyMadeDetail
  now: ReadyMadeOptions
  fixed: boolean
  set: (patch: Partial<ReadyMadeOptions>) => void
}

const ticked = (now: ReadyMadeOptions, key: string) =>
  now.programs.includes(key)
    ? now.programs.filter((k) => k !== key)
    : [...now.programs, key]

function Programs({ d, now, fixed, set }: Part) {
  return (
    <div className="grid w-fit grid-cols-3 gap-x-10 gap-y-2">
      {d.programs.map((p) => (
        <div key={p.key} className="flex items-center gap-2 whitespace-nowrap">
          <Tooltip>
            <TooltipTrigger asChild>
              <label className="flex items-center gap-2">
                <Checkbox
                  checked={now.programs.includes(p.key)}
                  disabled={fixed}
                  onCheckedChange={() => set({ programs: ticked(now, p.key) })}
                />
                {p.label}
              </label>
            </TooltipTrigger>
            <TooltipContent>Looks for {p.looks_for.join(", ")}</TooltipContent>
          </Tooltip>
          {!!p.hosts && (
            <span className="num text-muted-foreground">
              {p.hosts.toLocaleString()}
            </span>
          )}
          {p.one_user && (
            <InfoTip>
              Often installed for one user only. Then it is not seen.
            </InfoTip>
          )}
        </div>
      ))}
    </div>
  )
}

function Versions({ d, now, fixed, set }: Part) {
  return (
    <Table className="w-auto text-[13px]">
      <TableHeader>
        <TableRow className="hover:bg-transparent">
          <TableHead className="h-8">Program</TableHead>
          <TableHead className="h-8">Older than</TableHead>
          <TableHead className="h-8" />
          <TableHead className="h-8 text-right">Hosts</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {d.programs.map((p) => {
          const version = now.versions[p.key] ?? ""
          return (
            <TableRow key={p.key}>
              <TableCell className="py-1 pr-10">
                <label className="flex items-center gap-2">
                  <Checkbox
                    checked={now.programs.includes(p.key)}
                    disabled={fixed || !version}
                    onCheckedChange={() =>
                      set({ programs: ticked(now, p.key) })
                    }
                  />
                  {p.label}
                </label>
              </TableCell>
              <TableCell className="py-1">
                <Input
                  value={version}
                  disabled={fixed}
                  placeholder={p.year ? "Enter a year" : "Enter a version"}
                  aria-label={`${p.label} older than`}
                  className="h-7 w-32 text-xs"
                  onChange={(e) => {
                    const value = e.target.value
                    const has = now.programs.includes(p.key)
                    set({
                      versions: { ...now.versions, [p.key]: value },
                      // A version typed in is one that is meant.
                      programs:
                        !!value === has ? now.programs : ticked(now, p.key),
                    })
                  }}
                />
              </TableCell>
              <TableCell className="py-1 text-xs text-muted-foreground">
                {version && version === p.proposed ? WHY[p.why] : ""}
              </TableCell>
              <TableCell className="num py-1 text-right">
                {version && p.hosts !== null ? p.hosts.toLocaleString() : "-"}
              </TableCell>
            </TableRow>
          )
        })}
      </TableBody>
    </Table>
  )
}

/** The hosts it hits now, with what was found on them. */
function Hosts({
  d,
  waits,
  onAll,
}: {
  d: ReadyMadeDetail
  waits: ReadyMadeUse["waits"]
  onAll?: () => void
}) {
  if (d.error) return <p className="text-destructive">{d.error}</p>
  if (d.total === null || waits) return null
  const more = d.total - d.hosts.length
  return (
    <div>
      <div className="mb-1 flex items-center gap-2 font-medium">
        Hosts now <Badge variant="secondary">{d.total.toLocaleString()}</Badge>
      </div>
      {d.hosts.length > 0 && (
        <Table className="text-[13px]">
          <TableHeader>
            <TableRow className="hover:bg-transparent">
              <TableHead className="h-8 w-56">Host</TableHead>
              <TableHead className="h-8">Found</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {d.hosts.map((h) => (
              <TableRow key={h.id}>
                <TableCell className="py-1.5 font-medium">
                  <Link
                    to={
                      h.object_type === "device"
                        ? "/devices/$id"
                        : "/virtual-machines/$id"
                    }
                    params={{ id: h.id }}
                    className="hover:underline"
                  >
                    {h.name}
                  </Link>
                </TableCell>
                <TableCell className="py-1.5 whitespace-normal text-muted-foreground">
                  {h.found}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
      <div className="mt-2 flex items-center gap-3 text-xs text-muted-foreground">
        {more > 0 &&
          (onAll ? (
            <Button
              type="button"
              variant="link"
              className="h-auto p-0 text-xs text-foreground"
              onClick={onAll}
            >
              Show all {d.total.toLocaleString()}
            </Button>
          ) : (
            <span>And {more.toLocaleString()} more.</span>
          ))}
        {d.not_checked > 0 && (
          <span>
            {d.not_checked.toLocaleString()} not checked: not read lately.
          </span>
        )}
      </div>
    </div>
  )
}
