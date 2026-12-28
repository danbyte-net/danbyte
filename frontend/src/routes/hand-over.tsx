import { createFileRoute } from "@tanstack/react-router"

import { HandOverPage } from "@/components/oncall/hand-over-page"

export const Route = createFileRoute("/hand-over")({
  component: HandOverPage,
})
