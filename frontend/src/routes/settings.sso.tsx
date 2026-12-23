import { createFileRoute } from "@tanstack/react-router"

import { forward } from "@/lib/moved-route"

export const Route = createFileRoute("/settings/sso")({
  ssr: false,
  beforeLoad: forward("/settings/sso", "/settings/sign-in", "sso"),
})
