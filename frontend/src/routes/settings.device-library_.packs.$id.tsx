import { createFileRoute, redirect } from "@tanstack/react-router"

/** Moved to /device-library/packs/$id (0.22). */
export const Route = createFileRoute("/settings/device-library_/packs/$id")({
  beforeLoad: ({ params, location }) => {
    throw redirect({
      to: "/device-library/packs/$id",
      params,
      search: location.search,
    })
  },
})
