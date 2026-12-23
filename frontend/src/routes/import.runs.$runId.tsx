import { createFileRoute, Link } from "@tanstack/react-router"
import { ChevronRight } from "lucide-react"

import {
  isRunActive,
  runKind,
  RunPanel,
  useBackgroundRun,
} from "@/components/background-run"
import { TimeCell } from "@/components/cells/time-ago"
import { dash, KvCard } from "@/components/kv-card"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { PersonLink } from "@/components/user-avatar"

// One import or export that ran by itself: how far it is, what came of it,
// and its files. The bell's message opens it.
export const Route = createFileRoute("/import/runs/$runId")({
  component: RunPage,
})

function RunPage() {
  const { runId } = Route.useParams()
  const { data: run, error } = useBackgroundRun(runId)
  if (error)
    return (
      <div className="p-6">
        <QueryError error={error} />
      </div>
    )
  if (!run) return <Loading />
  return (
    <div className="flex-1 overflow-auto p-4 lg:p-6">
      <div className="grid max-w-5xl gap-5">
        <h2 className="flex items-center gap-1.5 text-sm">
          <Link to="/import" className="text-muted-foreground hover:underline">
            Recent
          </Link>
          <ChevronRight className="size-3.5 text-muted-foreground" />
          <span className="font-semibold">
            {run.title} {runKind(run).toLowerCase()}
          </span>
        </h2>
        <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_20rem]">
          <RunPanel id={runId} whole />
          <KvCard
            title="Details"
            rows={[
              {
                label: "File",
                value: run.input_name || run.output_name || dash,
              },
              {
                label: "Started by",
                value: run.started_by ? (
                  <PersonLink name={run.started_by} id={run.started_by_id} />
                ) : (
                  dash
                ),
              },
              { label: "Started", value: <TimeCell iso={run.created_at} /> },
              {
                label: "Finished",
                value:
                  run.finished_at && !isRunActive(run) ? (
                    <TimeCell iso={run.finished_at} />
                  ) : (
                    dash
                  ),
              },
              {
                label: "Files kept until",
                value: run.files_until ? (
                  <TimeCell iso={run.files_until} />
                ) : (
                  dash
                ),
              },
            ]}
          />
        </div>
      </div>
    </div>
  )
}
