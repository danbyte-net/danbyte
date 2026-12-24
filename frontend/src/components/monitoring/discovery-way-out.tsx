import { Link } from "@tanstack/react-router"

import type { DiscoveryWhy } from "@/lib/api"
import { wayOut } from "@/lib/discovery-way-out"
import type { Hands, WayOutLink } from "@/lib/discovery-way-out"
import { useDateFormat } from "@/lib/datetime"
import { docsUrl } from "@/lib/docs"
import { whyLong } from "@/lib/next-discovery"
import { toSetting } from "@/lib/settings-catalog"
import { useMe } from "@/lib/use-me"
import { CopyButton } from "@/components/kv-card"

export function useHands(): Hands {
  const { can, canDo, canManage } = useMe()
  return {
    settings: canManage,
    deny: canDo("monitoringdenysubnet", "view"),
    engines: canDo("monitoringengine", "view"),
    jobs: can("jobs.manage"),
  }
}

/** Why discovery can't run, what to do about it, and the way there. */
export function DiscoveryWayOut({
  why,
  engine,
  prefixId,
}: {
  why: DiscoveryWhy
  engine?: string
  prefixId: string
}) {
  const { formatDateTime } = useDateFormat()
  const { text, links, command } = wayOut(why, useHands())
  return (
    <span className="block space-y-1.5 whitespace-normal">
      <span className="block">{whyLong(why, engine, formatDateTime)}</span>
      <span className="block">{text}</span>
      {command && (
        <span className="flex w-fit max-w-full items-center gap-1 rounded-md bg-muted px-2 py-1">
          <code className="font-mono text-xs break-words">{command}</code>
          <CopyButton value={command} />
        </span>
      )}
      {links.length > 0 && (
        <span className="flex flex-wrap gap-x-4 gap-y-1">
          {links.map((to) => (
            <Way key={to} to={to} why={why} prefixId={prefixId} />
          ))}
        </span>
      )}
    </span>
  )
}

function Way({
  to,
  why,
  prefixId,
}: {
  to: WayOutLink
  why: DiscoveryWhy
  prefixId: string
}) {
  const look = "link font-medium whitespace-nowrap"
  switch (to) {
    case "setting":
      return (
        <Link {...toSetting("monitoring.address-discovery")} className={look}>
          Address discovery
        </Link>
      )
    case "deny":
      return (
        <Link
          to="/monitoring/policies"
          search={{ scope: "deny" }}
          className={look}
        >
          Prefix deny
        </Link>
      )
    case "children":
      return (
        <Link
          to="/prefixes/$id"
          params={{ id: prefixId }}
          search={{ tab: "children" }}
          className={look}
        >
          Child prefixes
        </Link>
      )
    case "engines":
      return (
        <Link to="/monitoring-engines" className={look}>
          Monitoring engines
        </Link>
      )
    case "jobs":
      return (
        <Link to="/jobs" className={look}>
          Jobs
        </Link>
      )
    case "scheduled":
      return (
        <Link
          to="/jobs"
          search={{ tab: "scheduled", job: "discover" }}
          className={look}
        >
          Scheduled jobs
        </Link>
      )
    case "services":
      return (
        <Link {...toSetting("install.services")} className={look}>
          Services
        </Link>
      )
    case "docs":
      return (
        <a
          href={docsUrl(
            why.code === "job_off"
              ? "reference/settings/#periodic-jobs"
              : "getting-started/run-the-server/#scheduler-not-running"
          )}
          target="_blank"
          rel="noreferrer"
          className={look}
        >
          {why.code === "job_off" ? "How to turn it on" : "How to start it"}
        </a>
      )
  }
}
