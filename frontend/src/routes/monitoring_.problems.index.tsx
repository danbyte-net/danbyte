import { createFileRoute } from "@tanstack/react-router"

import { ProblemsPage } from "@/components/problems/problems-page"

export const Route = createFileRoute("/monitoring_/problems/")({
  component: ProblemsPage,
})
