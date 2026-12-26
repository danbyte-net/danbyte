import { createFileRoute, redirect } from "@tanstack/react-router"

/** Moved to /device-library/browse (0.22). */
export const Route = createFileRoute("/settings/device-library_/browse")({
  beforeLoad: ({ location }) => {
    throw redirect({ to: "/device-library/browse", search: location.search })
  },
})
