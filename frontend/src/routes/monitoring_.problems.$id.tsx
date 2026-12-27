import { createFileRoute } from "@tanstack/react-router"

import { ProblemPage } from "@/components/problems/problem-page"

export const Route = createFileRoute("/monitoring_/problems/$id")({
  component: ProblemRoute,
})

function ProblemRoute() {
  const { id } = Route.useParams()
  return <ProblemPage key={id} id={id} />
}
