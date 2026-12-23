import { createFileRoute } from "@tanstack/react-router"

import { forward } from "@/lib/moved-route"

export const Route = createFileRoute("/settings/site")({
  beforeLoad: forward("/settings/site", "/settings/email"),
})
