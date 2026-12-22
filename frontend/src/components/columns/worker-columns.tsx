import type { ColumnDef } from "@tanstack/react-table"
import { Link } from "@tanstack/react-router"

import type { JobWorker } from "@/lib/api"
import { Badge } from "@/components/ui/badge"
import { SortHeader } from "@/components/data-table"
import { TimeCell } from "@/components/cells/time-ago"

/** The Workers tab of /jobs: who takes which queue, and what each is doing. */
export const workerColumns: ColumnDef<JobWorker, unknown>[] = [
  {
    id: "worker",
    accessorFn: (w) => w.name,
    header: ({ column }) => <SortHeader column={column} label="Worker" />,
    cell: ({ row }) => (
      <span className="font-mono text-[12px]">
        {row.original.name.slice(0, 12)}
      </span>
    ),
  },
  {
    id: "status",
    accessorFn: (w) => w.state,
    header: ({ column }) => <SortHeader column={column} label="Status" />,
    cell: ({ row }) =>
      row.original.state === "busy" ? (
        <Badge variant="info">Busy</Badge>
      ) : (
        <Badge variant="secondary">Idle</Badge>
      ),
  },
  {
    id: "reserved",
    accessorFn: (w) => (w.reserved ? 0 : 1),
    header: ({ column }) => <SortHeader column={column} label="Kept free" />,
    cell: ({ row }) =>
      row.original.reserved ? (
        <Badge variant="success">Reserved</Badge>
      ) : (
        <span className="text-muted-foreground">-</span>
      ),
  },
  {
    id: "queues",
    header: "Queues",
    cell: ({ row }) => (
      <span className="font-mono text-[11px] text-muted-foreground">
        {row.original.queues.join(", ")}
      </span>
    ),
  },
  {
    id: "job",
    header: "Job",
    cell: ({ row }) => {
      const { current_job_id: id, current_job: job } = row.original
      return id && job ? (
        <Link
          to="/jobs/$id"
          params={{ id }}
          className="link truncate font-mono text-[13px]"
        >
          {job}
        </Link>
      ) : (
        <span className="text-muted-foreground">-</span>
      )
    },
  },
  {
    id: "host",
    accessorFn: (w) => w.hostname ?? "",
    header: ({ column }) => <SortHeader column={column} label="Host" />,
    cell: ({ row }) => (
      <span className="font-mono text-[11px] text-muted-foreground">
        {row.original.hostname ?? "-"}
      </span>
    ),
  },
  {
    id: "started",
    header: "Started",
    cell: ({ row }) =>
      row.original.birth_date ? (
        <TimeCell iso={row.original.birth_date} />
      ) : (
        <span className="text-muted-foreground">-</span>
      ),
  },
]
