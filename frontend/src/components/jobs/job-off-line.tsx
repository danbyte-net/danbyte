import { Link } from "@tanstack/react-router"

import { useOffJobs } from "@/lib/periodic-jobs"
import { useMe } from "@/lib/use-me"

/** Above a page that needs a periodic job which is off: what stops, and the way
 * to it for who may open the Jobs page. */
export function JobOffLine({ pathname }: { pathname: string }) {
  const { can } = useMe()
  const off = useOffJobs(pathname)
  if (!off.length) return null
  return (
    <div
      role="status"
      className="shrink-0 space-y-1 border-b border-border bg-muted/40 px-4 py-1.5 text-[13px] lg:px-6"
    >
      {off.map((job) => (
        <p key={job.name}>
          <span className="font-medium">{job.title}</span> is off
          {job.off_by === "server" && " on the server"}. {job.stops}
          {can("jobs.manage") && (
            <>
              {" "}
              <Link
                to="/jobs"
                search={{ tab: "scheduled", job: job.name } as never}
                className="link"
              >
                Open the job
              </Link>
            </>
          )}
        </p>
      ))}
    </div>
  )
}
