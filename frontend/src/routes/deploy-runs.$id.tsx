import { useState } from "react"
import { createFileRoute, Link } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ExternalLink } from "lucide-react"

import { api } from "@/lib/api"
import type { DeployRunDetail } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useMe } from "@/lib/use-me"
import { useUrlTab } from "@/lib/use-url-tab"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { TimeCell } from "@/components/cells/time-ago"
import { formatDeployDuration } from "@/components/columns/deploy-run-columns"
import { ConfirmDialog } from "@/components/confirm-dialog"
import { DeployRetryButton } from "@/components/deploy-retry-button"
import { DeployRunStatus } from "@/components/deploy-run-status"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { FormSelect } from "@/components/forms"
import { KvCard, dash } from "@/components/kv-card"
import type { KvRow } from "@/components/kv-card"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"

const OBJECT_TYPE = "integrations.deployrun"

type Tab = "overview" | "history"
const TABS: readonly Tab[] = ["overview", "history"]

/** Devices named before the rest become "+N". */
const OBJECTS_SHOWN = 12

export const Route = createFileRoute("/deploy-runs/$id")({
  component: DeployRunPage,
})

function DeployRunPage() {
  const { id } = Route.useParams()
  const q = useQuery({
    queryKey: ["deploy-runs", "one", id],
    queryFn: () => api<DeployRunDetail>(`/api/deploy-runs/${id}/`),
    refetchInterval: (query) => {
      const run = query.state.data
      return run && (run.status === "queued" || run.next_ask_at)
        ? 10_000
        : false
    },
  })
  if (q.error)
    return (
      <div className="p-6">
        <QueryError error={q.error} />
      </div>
    )
  if (!q.data) return <Loading />
  return <Body run={q.data} />
}

function Body({ run }: { run: DeployRunDetail }) {
  const [tab, setTab] = useUrlTab<Tab>("overview", "tab", TABS)
  const { canDo } = useMe()
  const [setting, setSetting] = useState(false)
  // A run that failed before it was sent has nothing in AWX.
  const awx =
    run.job_id !== "" ||
    (run.target_kind === "awx" &&
      (run.status !== "failed" || run.asked_at !== null))

  return (
    <DetailShell
      backTo="/deploy-runs"
      backLabel="Deploy runs"
      title={run.target_name}
      presence={{ type: "deployrun", id: run.id }}
      actions={
        <>
          <DeployRetryButton run={run} />
          {run.status === "unknown" && canDo("deployrun", "change") && (
            <Button
              writes="POST /api/deploy-runs/{}/set-result/"
              size="sm"
              variant="outline"
              onClick={() => setSetting(true)}
            >
              Set result
            </Button>
          )}
        </>
      }
      hero={
        <DetailHero
          title={run.target_name}
          badges={
            <>
              <DeployRunStatus status={run.status} />
              {run.dry_run && (
                <Badge variant="outline" className="text-[10px]">
                  dry run
                </Badge>
              )}
              {run.attempt > 1 && (
                <Badge variant="outline" className="text-[10px]">
                  attempt {run.attempt}
                </Badge>
              )}
            </>
          }
        />
      }
      tabs={[
        { value: "overview", label: "Overview" },
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={setTab}
    >
      <DetailTab value="overview">
        <div className="grid gap-6 lg:grid-cols-2">
          <KvCard title="Result" rows={resultRows(run)} />
          <KvCard title="Run" rows={runRows(run)} />
          {awx && <KvCard title="AWX" rows={awxRows(run)} />}
        </div>
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel objectType={OBJECT_TYPE} objectId={run.id} />
      </DetailTab>
      <SetResultDialog run={run} open={setting} onOpenChange={setSetting} />
    </DetailShell>
  )
}

function resultRows(run: DeployRunDetail): KvRow[] {
  return [
    { label: "Status", value: <DeployRunStatus status={run.status} /> },
    {
      label: "Detail",
      value: run.detail ? (
        <span className="break-words whitespace-pre-wrap">{run.detail}</span>
      ) : (
        dash
      ),
    },
    { label: "Created", value: <TimeCell iso={run.created_at} /> },
    {
      label: "Finished",
      value: run.finished_at ? <TimeCell iso={run.finished_at} /> : dash,
    },
    {
      label: "Duration",
      value:
        run.duration_ms != null ? (
          <span className="num">{formatDeployDuration(run.duration_ms)}</span>
        ) : (
          dash
        ),
    },
  ]
}

function runRows(run: DeployRunDetail): KvRow[] {
  const vm = run.object_type === "virtualmachine"
  const shown = run.objects.slice(0, OBJECTS_SHOWN)
  const more = run.device_ids.length - shown.length
  const rows: KvRow[] = [
    {
      label: "Target",
      value: run.target ? (
        <Link
          to="/automation-targets/$id"
          params={{ id: run.target }}
          className="link"
        >
          {run.target_name}
        </Link>
      ) : (
        run.target_name
      ),
    },
    { label: "Trigger", value: run.event },
    {
      label: vm ? "Virtual machines" : "Devices",
      value: (
        <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
          {shown.map((o) => (
            <Link
              key={o.id}
              to={vm ? "/virtual-machines/$id" : "/devices/$id"}
              params={{ id: o.id }}
              className="link"
            >
              {o.name}
            </Link>
          ))}
          {more > 0 && (
            <Badge variant="secondary" className="num text-[10px]">
              +{more}
            </Badge>
          )}
        </span>
      ),
    },
  ]
  if (run.pipeline_run)
    rows.push({
      label: "Pipeline run",
      value: (
        <Link
          to="/pipelines/runs/$runId"
          params={{ runId: run.pipeline_run }}
          className="link"
        >
          Step {run.pipeline_step}
        </Link>
      ),
    })
  if (run.script_run)
    rows.push({
      label: "Script run",
      value: (
        <Link
          to="/scripts/runs/$runId"
          params={{ runId: run.script_run }}
          className="link"
        >
          Open script run
        </Link>
      ),
    })
  if (run.retry_of)
    rows.push({
      label: "Retry of",
      value: (
        <Link
          to="/deploy-runs/$id"
          params={{ id: run.retry_of }}
          className="link"
        >
          First run
        </Link>
      ),
    })
  return rows
}

function awxRows(run: DeployRunDetail): KvRow[] {
  return [
    {
      label: "Job",
      value: run.job_url ? (
        <a
          href={run.job_url}
          target="_blank"
          rel="noreferrer"
          className="link num inline-flex items-center gap-1"
        >
          {run.job_id}
          <ExternalLink className="h-3.5 w-3.5 shrink-0" />
        </a>
      ) : (
        <span className="text-muted-foreground">
          {run.status === "unknown" ? "Not known" : "-"}
        </span>
      ),
      copy: run.job_id || undefined,
    },
    {
      label: "Last asked",
      value: run.asked_at ? (
        <TimeCell iso={run.asked_at} />
      ) : (
        <span className="text-muted-foreground">never</span>
      ),
    },
    { label: "Answer", value: run.last_answer || dash },
    {
      label: "Asks again",
      value: run.next_ask_at ? <TimeCell iso={run.next_ask_at} /> : "no",
    },
  ]
}

function SetResultDialog({
  run,
  open,
  onOpenChange,
}: {
  run: DeployRunDetail
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const qc = useQueryClient()
  const [status, setStatus] = useState<string | null>(null)
  const m = useMutation({
    mutationFn: () =>
      api<DeployRunDetail>(`/api/deploy-runs/${run.id}/set-result/`, {
        method: "POST",
        body: JSON.stringify({ status }),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["deploy-runs"] })
      qc.invalidateQueries({ queryKey: ["deploy-pipeline-run"] })
      qc.invalidateQueries({ queryKey: ["changelog", OBJECT_TYPE, run.id] })
      onOpenChange(false)
    },
    onError: (e) => apiErrorToast(e),
  })
  return (
    <ConfirmDialog
      open={open}
      onOpenChange={(o) => {
        if (!o) setStatus(null)
        onOpenChange(o)
      }}
      title="Set result"
      description={
        run.pipeline_run
          ? "Look at the job in AWX first. The pipeline goes on with this result."
          : "Look at the job in AWX first. The result can't be changed later."
      }
      confirmLabel="Save"
      pendingLabel="Saving…"
      destructive={false}
      pending={m.isPending}
      confirmDisabled={!status}
      onConfirm={() => m.mutate()}
    >
      <FormSelect
        label="Result"
        required
        value={status}
        onChange={setStatus}
        placeholder="Pick a result"
        options={[
          { value: "succeeded", label: <DeployRunStatus status="succeeded" /> },
          { value: "failed", label: <DeployRunStatus status="failed" /> },
        ]}
      />
    </ConfirmDialog>
  )
}
