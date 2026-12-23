import { createFileRoute } from "@tanstack/react-router"

import { forward } from "@/lib/moved-route"

export const Route = createFileRoute("/settings/admin")({
  beforeLoad: forward("/settings/admin", "/settings/general"),
})
