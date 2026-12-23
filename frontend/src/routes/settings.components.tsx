import { createFileRoute } from "@tanstack/react-router"

import { forward } from "@/lib/moved-route"

export const Route = createFileRoute("/settings/components")({
  ssr: false,
  beforeLoad: forward("/settings/components", "/settings/devices"),
})
