import { createFileRoute } from "@tanstack/react-router"

import { forward } from "@/lib/moved-route"

export const Route = createFileRoute("/settings/admin")({
  ssr: false,
  beforeLoad: forward("/settings/admin", "/settings/general"),
})
