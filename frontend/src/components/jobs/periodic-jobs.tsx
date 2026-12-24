import { useMemo, useState } from "react"
import type { ColumnDef } from "@tanstack/react-table"
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import { AlertTriangle } from "lucide-react"
import { toast } from "sonner"

import type { ScheduledRunBrief } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useDateFormat } from "@/lib/datetime"
import { docsUrl } from "@/lib/docs"
import { PERIODIC_JOBS, howLong, periodicJobs } from "@/lib/periodic-jobs"
import type { PeriodicJob, PeriodicJobs } from "@/lib/periodic-jobs"
import { toSetting } from "@/lib/settings-catalog"
import { useMe } from "@/lib/use-me"
import { useUrlText } from "@/lib/use-url-state"
import { TimeCell } from "@/components/cells/time-ago"
import { fmtDuration } from "@/components/columns/job-columns"
import { ConfirmDialog } from "@/components/confirm-dialog"
import { DataTable, SortHeader } from "@/components/data-table"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { SimpleTable } from "@/components/ui/simple-table"
import { Switch } from "@/components/ui/switch"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"

const SWITCH = "PATCH /api/jobs/periodic/{}/"
const RUN = "POST /api/jobs/periodic/{}/run/"
const OFF_DOCS = "getting-started/installation/#switch-a-job-off"
const DOWN_DOCS = "getting-started/installation/#periodic-jobs"

const STATUS = {
  ok: { label: "OK", variant: "success" },
  failed: { label: "Failed", variant: "destructive" },
  running: { label: "Running", variant: "info" },
  skipped: { label: "Nothing to do", variant: "secondary" },
} as const

function RunStatus({ status }: { status: ScheduledRunBrief["status"] }) {
  const { label, variant } = STATUS[status]
  return <Badge variant={variant}>{label}</Badge>
}

const none = <span className="text-muted-foreground">-</span>
const sentence = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)
const isWrong = (j: PeriodicJob) => j.late || j.last_run?.status === "failed"
const wrongFirst = (a: PeriodicJob, b: PeriodicJob) =>
  Number(isWrong(b)) - Number(isWrong(a)) || a.title.localeCompare(b.title)

/** The Scheduled tab of /jobs: every periodic job, how it went, when it runs
 * next, and a switch. */
export function PeriodicJobsTable({ data }: { data: PeriodicJobs }) {
  const qc = useQueryClient()
  // `?job=discover`: the pages that miss a job link to it.
  const [opened, setOpened] = useUrlText("job")
  const [ending, setEnding] = useState<PeriodicJob | null>(null)
  const refresh = () => qc.invalidateQueries({ queryKey: PERIODIC_JOBS })
  const turn = useMutation({
    mutationFn: (v: { job: PeriodicJob; on: boolean }) =>
      periodicJobs.switch(v.job.name, v.on),
    onSuccess: (_, v) => {
      toast.success(`${v.job.title} is ${v.on ? "on" : "off"}`)
      setEnding(null)
    },
    onError: (err) => apiErrorToast(err),
    onSettled: refresh,
  })
  const run = useMutation({
    mutationFn: (job: PeriodicJob) => periodicJobs.run(job.name),
    onSuccess: (_, job) => toast.success(`${job.title} starts now`),
    onError: (err) => apiErrorToast(err),
    onSettled: () => setTimeout(refresh, 1500),
  })
  const { mutate: turnIt, isPending: turning, variables: turned } = turn
  const { mutate: runIt, isPending: asking, variables: asked } = run
  const columns = useMemo<ColumnDef<PeriodicJob, unknown>[]>(
    () => [
      {
        id: "job",
        accessorFn: (j) => j.title,
        header: ({ column }) => <SortHeader column={column} label="Job" />,
        cell: ({ row: { original: j } }) => (
          <div className="min-w-64 py-0.5 whitespace-normal">
            <button
              type="button"
              className="link block text-left font-medium"
              onClick={() => setOpened(j.name)}
            >
              {j.title}
            </button>
            <div className="text-xs text-muted-foreground">{j.does}</div>
          </div>
        ),
      },
      {
        id: "cadence",
        accessorFn: (j) => j.every_seconds ?? 86_400,
        header: ({ column }) => (
          <SortHeader column={column} label="How often" />
        ),
        cell: ({ row }) =>
          row.original.cadence ? sentence(row.original.cadence) : none,
      },
      {
        id: "last_run",
        accessorFn: (j) => j.last_run?.started_at ?? "",
        header: ({ column }) => <SortHeader column={column} label="Last run" />,
        cell: ({ row: { original: j } }) =>
          j.last_run ? (
            <span className="flex items-center gap-2 whitespace-nowrap">
              {j.late ? (
                <Badge variant="destructive">Late</Badge>
              ) : (
                <RunStatus status={j.last_run.status} />
              )}
              <TimeCell iso={j.last_run.started_at} />
              {j.last_run.duration_seconds != null && (
                <span className="text-xs text-muted-foreground">
                  took {fmtDuration(j.last_run.duration_seconds)}
                </span>
              )}
            </span>
          ) : j.late ? (
            <Badge variant="destructive">Late</Badge>
          ) : (
            <Badge variant="secondary">Not run yet</Badge>
          ),
      },
      {
        id: "next_run",
        accessorFn: (j) => j.next_run ?? "~",
        header: ({ column }) => <SortHeader column={column} label="Next run" />,
        cell: ({ row }) =>
          row.original.next_run ? (
            <TimeCell iso={row.original.next_run} />
          ) : (
            none
          ),
      },
      {
        id: "on",
        accessorFn: (j) => Number(j.on),
        header: ({ column }) => <SortHeader column={column} label="On" />,
        cell: ({ row: { original: j } }) => (
          <JobSwitch
            job={j}
            pending={turning && turned.job.name === j.name}
            onTurn={(on) => (on ? turnIt({ job: j, on }) : setEnding(j))}
          />
        ),
      },
      {
        id: "run",
        header: "",
        enableSorting: false,
        cell: ({ row: { original: j } }) =>
          j.may_run ? (
            <Button
              writes={RUN}
              size="sm"
              variant="outline"
              disabled={asking && asked.name === j.name}
              onClick={() => runIt(j)}
            >
              Run now
            </Button>
          ) : null,
      },
    ],
    [setOpened, turning, turned, turnIt, asking, asked, runIt]
  )
  const rows = useMemo(() => [...data.jobs].sort(wrongFirst), [data.jobs])
  return (
    <div className="space-y-3">
      {data.scheduler_running === false && (
        <SchedulerDown
          bareMetal={data.bare_metal}
          lastRun={data.scheduler_last_run}
        />
      )}
      {data.scheduler_running === null && (
        <p
          role="status"
          className="rounded-lg border border-border bg-muted/40 px-3 py-2.5 text-[13px]"
        >
          <span className="font-medium">Redis does not answer.</span> Danbyte
          can't see whether the scheduler runs.
        </p>
      )}
      <DataTable
        data={rows}
        columns={columns}
        flexColumn="job"
        stickyHeader
        unpaged
        tableId="periodic-jobs"
        enableExport={false}
      />
      <ConfirmDialog
        open={!!ending}
        onOpenChange={(o) => !o && setEnding(null)}
        title={`Switch off “${ending?.title ?? ""}”?`}
        description={`${ending?.stops ?? ""} This is for all tenants.`}
        confirmLabel="Switch off"
        pendingLabel="Switching off…"
        writes={SWITCH}
        pending={turning}
        onConfirm={() => ending && turnIt({ job: ending, on: false })}
      />
      <JobRuns name={opened} onClose={() => setOpened("")} />
    </div>
  )
}

/** On or off, and why it can't be changed here. */
function JobSwitch({
  job,
  pending,
  onTurn,
}: {
  job: PeriodicJob
  pending: boolean
  onTurn: (on: boolean) => void
}) {
  const why = useWhyFixed(job)
  const control = (
    <Switch
      size="sm"
      writes={job.may_switch ? SWITCH : undefined}
      aria-label={job.title}
      checked={job.on}
      disabled={!job.may_switch || pending}
      onCheckedChange={onTurn}
    />
  )
  if (!why) return control
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span className="inline-flex items-center gap-2" tabIndex={0}>
          {/* No switch at all where there is nothing to switch. */}
          {job.fixed ? (
            <span className="text-xs text-muted-foreground">
              {job.fixed.startsWith("Always on") ? "Always on" : "Own setting"}
            </span>
          ) : (
            control
          )}
          {job.off_by === "server" && (
            <a
              href={docsUrl(OFF_DOCS)}
              target="_blank"
              rel="noreferrer"
              className="link text-xs"
            >
              Off on the server (.env)
            </a>
          )}
        </span>
      </TooltipTrigger>
      <TooltipContent className="max-w-xs">{why}</TooltipContent>
    </Tooltip>
  )
}

function useWhyFixed(job: PeriodicJob): string {
  const { formatDateTime } = useDateFormat()
  if (job.fixed) return job.fixed
  if (job.off_by === "server")
    return "Remove the job from DANBYTE_SCHEDULER_OFF on the server to switch it on."
  if (job.off_by === "user" && job.off_at)
    return `Off since ${formatDateTime(job.off_at)}${
      job.off_by_user ? `, by ${job.off_by_user}` : ""
    }.`
  return job.may_switch ? "" : "Only a superuser can change this."
}

function SchedulerDown({
  bareMetal,
  lastRun,
}: {
  bareMetal: boolean
  lastRun: string | null
}) {
  const { me } = useMe()
  return (
    <div
      role="alert"
      className="flex items-start gap-2 rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2.5 text-[13px] text-destructive"
    >
      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
      <div>
        <span className="font-medium">
          {lastRun
            ? `The scheduler hasn't run for ${howLong(lastRun)}.`
            : "The scheduler is not running."}
        </span>{" "}
        Jobs do not start until it runs again. Start it on the server with{" "}
        <code className="font-mono">
          {bareMetal
            ? "systemctl --user restart danbyte-scheduler"
            : "docker compose up -d scheduler"}
        </code>
        {me.is_superuser && bareMetal && (
          <>
            {" "}
            or in{" "}
            <Link
              {...toSetting("install.services")}
              className="underline underline-offset-2"
            >
              Settings → Updates → Services
            </Link>
          </>
        )}
        .{" "}
        <a
          href={docsUrl(DOWN_DOCS)}
          target="_blank"
          rel="noreferrer"
          className="underline underline-offset-2"
        >
          Documentation
        </a>
      </div>
    </div>
  )
}

/** The last runs of one job, and what each said. */
function JobRuns({ name, onClose }: { name: string; onClose: () => void }) {
  const q = useQuery({
    queryKey: [...PERIODIC_JOBS, name],
    queryFn: () => periodicJobs.one(name),
    enabled: !!name,
    refetchInterval: 5000,
    placeholderData: keepPreviousData,
  })
  const job = q.data?.name === name ? q.data : null
  const several = new Set(job?.runs.map((r) => r.label)).size > 1
  return (
    <Dialog open={!!name} onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="2xl">
        <DialogHeader>
          <DialogTitle>{job?.title ?? "Job"}</DialogTitle>
          <DialogDescription>{job?.does}</DialogDescription>
        </DialogHeader>
        {q.isError ? (
          <QueryError error={q.error} />
        ) : !job ? (
          <Loading />
        ) : (
          <div className="max-h-[60vh] overflow-y-auto">
            <SimpleTable
              data={job.runs}
              getRowKey={(r) => r.id}
              empty="Not run yet."
              columns={[
                {
                  id: "at",
                  header: "Started",
                  cell: (r) => <TimeCell iso={r.started_at} />,
                },
                {
                  id: "status",
                  header: "Result",
                  cell: (r) => <RunStatus status={r.status} />,
                },
                {
                  id: "took",
                  header: "Duration",
                  cell: (r) =>
                    r.duration_seconds == null
                      ? none
                      : fmtDuration(r.duration_seconds),
                },
                ...(several
                  ? [
                      {
                        id: "part",
                        header: "Part",
                        cell: (r: { label: string }) => r.label,
                      },
                    ]
                  : []),
                {
                  id: "said",
                  header: "Message",
                  flex: true,
                  cell: (r) => (
                    <span className="break-words whitespace-normal">
                      {r.summary || none}
                    </span>
                  ),
                },
              ]}
            />
          </div>
        )}
      </DialogContent>
    </Dialog>
  )
}
