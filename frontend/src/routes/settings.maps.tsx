import { createFileRoute } from "@tanstack/react-router"

import { forward } from "@/lib/moved-route"

export const Route = createFileRoute("/settings/maps")({
  ssr: false,
  beforeLoad: forward("/settings/maps", "/settings/devices", "site-map"),
})
