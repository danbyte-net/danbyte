import { createFileRoute } from "@tanstack/react-router"

import { forward } from "@/lib/moved-route"

export const Route = createFileRoute("/settings/device-library")({
  beforeLoad: forward("/settings/device-library", "/device-library"),
})
