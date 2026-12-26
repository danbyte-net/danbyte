import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { ScheduledRunBrief } from "@/lib/api"

/** A job of the scheduler, as the Jobs page lists it (jobs/periodic_api.py). */
export interface PeriodicJob {
  name: string
  title: string
  does: string
  /** What stops while it is off. */
  stops: string
  every_seconds: number | null
  /** "every 5 minutes", "daily at 07:00". */
  cadence: string
  on: boolean
  /** "server": DANBYTE_SCHEDULER_OFF, which wins over the switch. */
  off_by: "" | "server" | "user"
  off_by_user: string
  off_at: string | null
  /** Why it has no switch. */
  fixed: string
  may_switch: boolean
  may_run: boolean
  why_not_run: string | null
  next_run: string | null
  last_run: ScheduledRunBrief | null
  /** It is on and missed its turns. */
  late: boolean
}

export interface PeriodicJobDetail extends PeriodicJob {
  runs: (ScheduledRunBrief & { label: string })[]
}

export interface PeriodicJobs {
  /** Null when Redis does not answer. */
  scheduler_running: boolean | null
  /** Null when it never ran, or nobody knows. */
  scheduler_last_run: string | null
  bare_metal: boolean
  jobs: PeriodicJob[]
}

const LIST = "/api/jobs/periodic/"
export const PERIODIC_JOBS = ["jobs", "periodic"] as const

export const periodicJobs = {
  list: () => api<PeriodicJobs>(LIST),
  one: (name: string) => api<PeriodicJobDetail>(`${LIST}${name}/`),
  switch: (name: string, on: boolean) =>
    api<PeriodicJobDetail>(`${LIST}${name}/`, {
      method: "PATCH",
      body: JSON.stringify({ on }),
    }),
  run: (name: string) => api(`${LIST}${name}/run/`, { method: "POST" }),
}

/** "26 minutes", "3 hours", "2 days": as the notification says it
 * (core/scheduler_watch.py). */
export function howLong(since: string, now = Date.now()): string {
  const minutes = Math.max(1, Math.floor((now - Date.parse(since)) / 60_000))
  for (const [size, word] of [
    [24 * 60, "days"],
    [60, "hours"],
  ] as const)
    if (minutes >= 2 * size) return `${Math.floor(minutes / size)} ${word}`
  return minutes === 1 ? "1 minute" : `${minutes} minutes`
}

export interface OffJob {
  name: string
  title: string
  stops: string
  off_by: "server" | "user"
}

/** The pages that show something old, or nothing, while a job is off. The
 * first match counts. A page that says it itself is not here: a prefix does. */
const PAGES: [RegExp, string[]][] = [
  [/^\/monitoring\/(sla|performance)/, ["dispatch", "rollups", "sla"]],
  [/^\/monitoring\/snmp/, ["snmp-poll"]],
  [/^\/monitoring\/on-call/, ["oncall", "alert-maintenance"]],
  [/^\/monitoring(\/checks)?\/?$/, ["materialise", "dispatch"]],
  [/^\/monitoring\/(policies|settings)/, ["materialise", "discover"]],
  [/^\/monitoring-engines/, ["drive-outposts"]],
  [/^\/alerts/, ["dispatch", "alert-maintenance"]],
  [/^\/certificates/, ["certificate-expiry"]],
  [/^\/scripts/, ["scripts"]],
  [/^\/zabbix/, ["zabbix-sync"]],
  [/^\/prtg/, ["extmon-sync"]],
  [/^\/oxidized/, ["oxidized-sync"]],
  [/^\/virtualization-sources/, ["external-sync"]],
  [/^\/eol-products/, ["eol-refresh"]],
  [/^\/vulnerabilities/, ["vuln-refresh", "inventory"]],
  [/^\/discovery/, ["inventory"]],
]

export function jobsOfPage(pathname: string): string[] {
  return PAGES.find(([page]) => page.test(pathname))?.[1] ?? []
}

/** Which of the jobs a page needs are off. */
export function useOffJobs(pathname: string): OffJob[] {
  const names = jobsOfPage(pathname)
  const q = useQuery({
    queryKey: [...PERIODIC_JOBS, "off"],
    queryFn: () => api<{ jobs: OffJob[] }>(`${LIST}off/`),
    enabled: names.length > 0,
    staleTime: 60_000,
    retry: false,
  })
  return (q.data?.jobs ?? []).filter((j) => names.includes(j.name))
}
