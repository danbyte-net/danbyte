import { createFileRoute } from "@tanstack/react-router"

import { forward } from "@/lib/moved-route"

export const Route = createFileRoute("/settings/topology")({
  ssr: false,
  beforeLoad: forward("/settings/topology", "/settings/devices", "topology"),
})
