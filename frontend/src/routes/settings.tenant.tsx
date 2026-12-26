import { createFileRoute } from "@tanstack/react-router"

import { forward } from "@/lib/moved-route"

export const Route = createFileRoute("/settings/tenant")({
  ssr: false,
  beforeLoad: forward("/settings/tenant", "/settings/general"),
})
