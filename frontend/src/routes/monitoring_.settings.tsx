import { createFileRoute } from "@tanstack/react-router"

import { forward } from "@/lib/moved-route"

// The menu entry Monitoring → Settings: one page, in Settings.
export const Route = createFileRoute("/monitoring_/settings")({
  ssr: false,
  beforeLoad: forward("/monitoring/settings", "/settings/monitoring"),
})
