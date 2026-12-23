import { createFileRoute } from "@tanstack/react-router"

import { forward } from "@/lib/moved-route"

export const Route = createFileRoute("/settings/preferences")({
  ssr: false,
  beforeLoad: forward("/settings/preferences", "/preferences"),
})
