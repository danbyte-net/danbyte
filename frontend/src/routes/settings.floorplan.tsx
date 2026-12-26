import { createFileRoute } from "@tanstack/react-router"

import { forward } from "@/lib/moved-route"

export const Route = createFileRoute("/settings/floorplan")({
  ssr: false,
  beforeLoad: forward(
    "/settings/floorplan",
    "/settings/devices",
    "floor-plans"
  ),
})
