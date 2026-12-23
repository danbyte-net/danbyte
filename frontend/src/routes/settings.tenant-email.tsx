import { createFileRoute } from "@tanstack/react-router"

import { forward } from "@/lib/moved-route"

export const Route = createFileRoute("/settings/tenant-email")({
  beforeLoad: forward("/settings/tenant-email", "/settings/email"),
})
