import { createFileRoute } from "@tanstack/react-router"

import { forward } from "@/lib/moved-route"

export const Route = createFileRoute("/settings/device-library")({
  ssr: false,
  beforeLoad: forward("/settings/device-library", "/device-library"),
})
