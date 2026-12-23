import { createFileRoute } from "@tanstack/react-router"

import { forward } from "@/lib/moved-route"

export const Route = createFileRoute("/settings/monitoring-defaults")({
  ssr: false,
  beforeLoad: forward("/settings/monitoring-defaults", "/settings/monitoring"),
})
