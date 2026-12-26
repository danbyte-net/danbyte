import { createFileRoute } from "@tanstack/react-router"

import { RulesList } from "@/components/rules/rules-list"

/** `/rules`: the rules that tag hosts and the compliance rules in one list. */
export const Route = createFileRoute("/rules")({
  component: () => <RulesList />,
})
