import { createFileRoute } from "@tanstack/react-router"

import { forward } from "@/lib/moved-route"

export const Route = createFileRoute("/settings/tenant-email")({
  ssr: false,
  beforeLoad: forward("/settings/tenant-email", "/settings/email"),
})
