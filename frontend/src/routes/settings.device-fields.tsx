import { createFileRoute } from "@tanstack/react-router"

import { forward } from "@/lib/moved-route"

export const Route = createFileRoute("/settings/device-fields")({
  ssr: false,
  beforeLoad: forward("/settings/device-fields", "/settings/devices"),
})
