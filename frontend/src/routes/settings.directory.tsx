import { createFileRoute } from "@tanstack/react-router"

import { forward } from "@/lib/moved-route"

export const Route = createFileRoute("/settings/directory")({
  ssr: false,
  beforeLoad: forward("/settings/directory", "/settings/sign-in"),
})
