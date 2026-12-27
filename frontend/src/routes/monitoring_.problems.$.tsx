import { createFileRoute, redirect } from "@tanstack/react-router"

/** Moved to /problems: mails, favorites and messages in Teams or PagerDuty
 * have the old address. */
export const Route = createFileRoute("/monitoring_/problems/$")({
  beforeLoad: ({ location }) => {
    throw redirect({
      to: location.pathname.replace(/^\/monitoring/, "").replace(/\/$/, ""),
      search: location.search,
      hash: location.hash,
      replace: true,
    })
  },
})
