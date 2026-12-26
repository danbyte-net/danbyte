import { createFileRoute } from "@tanstack/react-router"

import { forward } from "@/lib/moved-route"

export const Route = createFileRoute("/settings/connect")({
  ssr: false,
  beforeLoad: forward("/settings/connect", "/device-access", "protocols"),
})
