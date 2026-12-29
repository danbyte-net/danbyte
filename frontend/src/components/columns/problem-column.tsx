import type { ColumnDef } from "@tanstack/react-table"

import { ProblemStateCell } from "@/components/problems/badges"
import type { ProblemKind } from "@/lib/problems"

const LABEL: Record<string, string> = { reported: "Reported", taken: "Taken" }

/** The open problem of a row. Hidden, as the badge stands beside the name: it
 * is there for the filter, which the server counts (`_problem_facet`). */
export function problemColumn<T extends { id: string }>(
  kind: ProblemKind
): ColumnDef<T, unknown> {
  return {
    id: "problem",
    header: "Problem",
    enableSorting: false,
    cell: ({ row }) => <ProblemStateCell kind={kind} id={row.original.id} />,
    meta: {
      label: "Problem",
      defaultHidden: true,
      facet: {
        kind: "enum",
        label: "Problem",
        get: () => null,
        formatValue: (v) => ({ label: LABEL[v] ?? v }),
      },
    },
  }
}
