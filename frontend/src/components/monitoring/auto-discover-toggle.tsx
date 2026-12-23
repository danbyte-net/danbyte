import { useEffect, useRef, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import { ScanSearch, TriangleAlert } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { PrefixDiscovery } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useDateFormat } from "@/lib/datetime"
import {
  foundText,
  nextChange,
  tookText,
  untilText,
  whyLong,
  whyShort,
  widestUntil,
} from "@/lib/next-discovery"
import { KvTable } from "@/components/kv-card"
import { Loading } from "@/components/loading"
import { Button } from "@/components/ui/button"
import { Section } from "@/components/ui/section"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"

/** While it runs or waits for its turn. Else the time is counted down here. */
const LOOK_MS = 5_000
/** Someone else's change, and an Outpost whose rounds shift a little. */
const REFRESH_MS = 5 * 60_000
/** Two clocks never agree to the moment: asked a little after the time. */
const SETTLE_MS = 1_500

type Said = PrefixDiscovery & { skew: number }

export function useDiscovery(prefixId: string) {
  const q = useQuery({
    queryKey: ["prefix-discovery", prefixId],
    queryFn: async (): Promise<Said> => {
      const d = await api<PrefixDiscovery>(
        `/api/monitoring/prefixes/${prefixId}/discovery/`
      )
      return { ...d, skew: Date.parse(d.now) - Date.now() }
    },
    refetchInterval: ({ state: { data } }) =>
      data?.state === "running" || data?.state === "waiting"
        ? LOOK_MS
        : REFRESH_MS,
  })
  const { data, refetch } = q
  const next = data?.next_at ? Date.parse(data.next_at) : null
  const [now, setNow] = useState(() => Date.now())
  const left = next === null ? null : next - (now + (data?.skew ?? 0))
  // Once a minute, on the minute it changes; and once more when it is over.
  useEffect(() => {
    if (next === null) return
    const over = next - (Date.now() + (data?.skew ?? 0))
    if (over <= -SETTLE_MS) {
      void refetch()
      return
    }
    const t = window.setTimeout(
      () => setNow(Date.now()),
      (over > 0 ? nextChange(over) : over + SETTLE_MS) + 50
    )
    return () => window.clearTimeout(t)
  }, [next, now, data?.skew, refetch])
  return { data, left }
}

/**
 * The prefix's Auto-discover switch, which says when it runs next, or why it
 * doesn't. In the bar of the prefix's page and on its Monitoring tab.
 */
export function AutoDiscoverButton({
  prefixId,
  initial,
}: {
  prefixId: string
  initial: boolean
}) {
  const qc = useQueryClient()
  const { data, left } = useDiscovery(prefixId)
  const m = useMutation({
    mutationFn: (next: boolean) =>
      api(`/api/prefixes/${prefixId}/`, {
        method: "PATCH",
        body: JSON.stringify({ auto_discover: next }),
      }),
    onSuccess: (_d, next) => {
      toast.success(next ? "Auto-discover on" : "Auto-discover off")
      qc.invalidateQueries({ queryKey: ["prefix", prefixId] })
      return qc.invalidateQueries({ queryKey: ["prefix-discovery"] })
    },
    onError: (err) => apiErrorToast(err),
  })
  // A run that ended has new addresses to show, whoever started it.
  const ended = data?.last?.at
  const seen = useRef<string | undefined>(undefined)
  useEffect(() => {
    if (seen.current && ended && ended !== seen.current)
      for (const key of [
        "prefix-ips",
        "prefix-space-map",
        "monitored-addresses",
      ])
        void qc.invalidateQueries({ queryKey: [key] })
    if (ended) seen.current = ended
  }, [ended, qc])
  // The page's own copy until the answer is there.
  const on = m.isPending ? m.variables : (data?.on ?? initial)
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button
          writes="POST /api/monitoring/policies/"
          variant={on ? "default" : "outline"}
          size="sm"
          aria-pressed={on}
          disabled={m.isPending}
          onClick={() => m.mutate(!on)}
        >
          <ScanSearch className="h-3.5 w-3.5" />
          {on && data?.on ? (
            <Steady
              text={buttonText(data, left)}
              widest={`Auto-discover · ${widestUntil(data.every_minutes)}`}
            />
          ) : (
            `Auto-discover: ${on ? "On" : "Off"}`
          )}
        </Button>
      </TooltipTrigger>
      <TooltipContent
        variant="panel"
        side="bottom"
        className="block max-w-sm space-y-2"
      >
        {data ? <Details said={data} left={left} /> : "Loading…"}
      </TooltipContent>
    </Tooltip>
  )
}

export function buttonText(said: PrefixDiscovery, left: number | null) {
  switch (said.state) {
    case "running":
      return "Discovering…"
    case "blocked":
      return `Auto-discover · ${said.why ? whyShort(said.why) : "not running"}`
    case "planned":
      return left !== null && left > 0
        ? `Auto-discover · ${untilText(left)}`
        : "Auto-discover · waiting"
    default:
      return "Auto-discover · waiting"
  }
}

/** Text that changes in a place that doesn't: as wide as the widest of it. */
function Steady({ text, widest }: { text: string; widest: string }) {
  return (
    <span className="grid tabular-nums *:col-start-1 *:row-start-1">
      <span aria-hidden className="invisible">
        {widest}
      </span>
      <span>{text}</span>
    </span>
  )
}

/** "when Edge asks for work at 20:55", for a Discover now it doesn't have yet. */
export function contactText(
  said: PrefixDiscovery,
  time: (iso: string) => string
): string {
  const { contact_at } = said.by_hand
  return contact_at
    ? `when ${said.engine} asks for work at ${time(contact_at)}`
    : `when ${said.engine} is connected again`
}

/** What there is to say about it: the tooltip's rows, and the tab's. */
function useDiscoveryRows(said: PrefixDiscovery, left: number | null) {
  const { formatDateTime, formatTime } = useDateFormat()
  const { last, through } = said
  const rows: { label: string; value: string }[] = []
  const next =
    said.state === "running"
      ? "Running now"
      : said.state === "waiting"
        ? said.by_hand.asked
          ? contactText(said, formatTime).replace(/^w/, "W")
          : said.engine
            ? `When ${said.engine} asks for work, within 10 minutes`
            : "Due now, waiting for its turn"
        : said.next_at
          ? left !== null && left < 20 * 3_600_000
            ? formatTime(said.next_at)
            : formatDateTime(said.next_at)
          : null
  if (next)
    rows.push({
      label: "Next run",
      value:
        said.state === "planned" && left !== null && left > 0
          ? `${next}, ${untilText(left)}`
          : next,
    })
  rows.push({
    label: "Last run",
    value: last ? formatDateTime(last.at) : "Never",
  })
  if (last?.took !== undefined)
    rows.push(
      { label: "Took", value: tookText(last.took) },
      { label: "Found", value: foundText(last) },
      {
        label: "Answered",
        value: `${last.responders?.toLocaleString()} of ${last.hosts?.toLocaleString()}`,
      }
    )
  if (said.engine) rows.push({ label: "Scanned by", value: said.engine })
  const text =
    said.state === "blocked" && said.why
      ? whyLong(said.why, said.engine, formatDateTime)
      : !through
        ? "Off. When on, Danbyte pings the prefix regularly and adds the addresses that answer."
        : through.by === "prefix"
          ? "Danbyte pings the prefix regularly and adds the addresses that answer."
          : through.by === "all"
            ? "Off for this prefix, but on for all prefixes in Monitoring → Settings."
            : `Off for this prefix, but on for ${through.cidr ?? "a prefix"} around it.`
  return { rows, text }
}

function Details({
  said,
  left,
}: {
  said: PrefixDiscovery
  left: number | null
}) {
  const { rows, text } = useDiscoveryRows(said, left)
  return (
    <>
      <p>{text}</p>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
        {rows.map((r) => (
          <div key={r.label} className="contents">
            <dt className="text-muted-foreground">{r.label}</dt>
            <dd className="tabular-nums">{r.value}</dd>
          </div>
        ))}
      </dl>
    </>
  )
}

const FIX: Partial<
  Record<
    NonNullable<PrefixDiscovery["why"]>["code"],
    {
      to: "/monitoring/settings" | "/monitoring-engines" | "/jobs"
      text: string
    }
  >
> = {
  off: { to: "/monitoring/settings", text: "Monitoring settings" },
  too_large: { to: "/monitoring/settings", text: "Monitoring settings" },
  denied: { to: "/monitoring/settings", text: "Monitoring settings" },
  outpost_down: { to: "/monitoring-engines", text: "Monitoring engines" },
  outpost_ssh: { to: "/monitoring-engines", text: "Monitoring engines" },
  outpost_old: { to: "/monitoring-engines", text: "Monitoring engines" },
  scheduler_down: { to: "/jobs", text: "Jobs" },
  failing: { to: "/jobs", text: "Jobs" },
}

/** The same on the Monitoring tab, or why it can't run and where to mend
 * that. The buttons are in the page's bar. */
export function DiscoverySection({ prefixId }: { prefixId: string }) {
  const { data, left } = useDiscovery(prefixId)
  return data ? (
    <Facts said={data} left={left} />
  ) : (
    <Section title="Discovery">
      <Loading />
    </Section>
  )
}

function Facts({ said, left }: { said: Said; left: number | null }) {
  const { rows, text } = useDiscoveryRows(said, left)
  const fix = said.state === "blocked" && said.why ? FIX[said.why.code] : null
  const planned = rows.some((r) => r.label === "Next run")
  return (
    <Section title="Discovery">
      <div className="overflow-hidden rounded-lg border border-border bg-card">
        <KvTable
          rows={[
            ...(planned
              ? []
              : [
                  {
                    label: "Next run",
                    value: (
                      <span className="whitespace-normal">
                        {said.state === "blocked" && (
                          <TriangleAlert className="mr-1.5 inline h-3.5 w-3.5 align-text-top text-amber-600 dark:text-amber-400" />
                        )}
                        {text}{" "}
                        {fix && (
                          <Link to={fix.to} className="link font-medium">
                            Open {fix.text}
                          </Link>
                        )}
                      </span>
                    ),
                  },
                ]),
            // A long one takes a second line.
            ...rows.map((r) => ({
              ...r,
              value: <span className="whitespace-normal">{r.value}</span>,
            })),
          ]}
        />
      </div>
    </Section>
  )
}
