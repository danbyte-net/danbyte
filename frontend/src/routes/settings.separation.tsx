import { createFileRoute } from "@tanstack/react-router"

import { forward } from "@/lib/moved-route"

export const Route = createFileRoute("/settings/separation")({
  ssr: false,
  beforeLoad: forward("/settings/separation", "/settings/people"),
})
