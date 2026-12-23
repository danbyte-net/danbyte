import { createFileRoute } from "@tanstack/react-router"

import { forward } from "@/lib/moved-route"

export const Route = createFileRoute("/settings/sites")({
  beforeLoad: forward("/settings/sites", "/settings/people"),
})
