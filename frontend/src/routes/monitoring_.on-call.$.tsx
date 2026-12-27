import { createFileRoute, redirect } from "@tanstack/react-router"

/** Moved to /on-call: mails sent before have the old address. */
export const Route = createFileRoute("/monitoring_/on-call/$")({
  beforeLoad: ({ location }) => {
    throw redirect({
      to: location.pathname.replace(/^\/monitoring/, "").replace(/\/$/, ""),
      search: location.search,
    })
  },
})
