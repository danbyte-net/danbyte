import { createFileRoute } from "@tanstack/react-router"

import { forward } from "@/lib/moved-route"

export const Route = createFileRoute("/settings/sites")({
  ssr: false,
  beforeLoad: forward("/settings/sites", "/settings/people"),
})
