import type { ColumnDef } from "@tanstack/react-table"

import type { QuantumSafety, QuantumSafetyValue } from "@/lib/api"
import { Badge } from "@/components/ui/badge"
import { InfoTip } from "@/components/ui/info-tip"
import { SortHeader } from "@/components/data-table"

// The key exchange a tunnel or IPsec profile documents (#583), worked out by
// the server on every read:
//
//   <QuantumSafetyBadge value={tunnel.quantum_safety} />
//   <QuantumSafetyValueRow value={tunnel.quantum_safety} />   - with the (i)
//   quantumSafetyColumn<MyRow>()                              - column + facet

const LABELS: Record<QuantumSafetyValue, string> = {
  quantum_safe: "Quantum-safe",
  may_fall_back: "May fall back",
  classical: "Classical",
  unknown: "Unknown",
}

// Classical is how most tunnels run today, so it is neutral, not a warning.
const VARIANT: Record<
  QuantumSafetyValue,
  "success" | "warning" | "secondary" | "outline"
> = {
  quantum_safe: "success",
  may_fall_back: "warning",
  classical: "secondary",
  unknown: "outline",
}

/** What isn't quantum-safe first, so a sort puts it on top. */
const RANK: Record<QuantumSafetyValue, number> = {
  classical: 0,
  may_fall_back: 1,
  unknown: 2,
  quantum_safe: 3,
}

export function QuantumSafetyBadge({ value: v }: { value: QuantumSafety }) {
  return <Badge variant={VARIANT[v.value]}>{v.label}</Badge>
}

/** The badge with an (i) saying what it rests on. */
export function QuantumSafetyValueRow({ value: v }: { value: QuantumSafety }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <QuantumSafetyBadge value={v} />
      <InfoTip>
        {v.reason} This is what is documented, not measured on the devices.
      </InfoTip>
    </span>
  )
}

export function quantumSafetyColumn<
  T extends { quantum_safety: QuantumSafety },
>(): ColumnDef<T, unknown> {
  return {
    id: "quantum_safety",
    accessorFn: (r) => RANK[r.quantum_safety.value],
    header: ({ column }) => <SortHeader column={column} label="Key exchange" />,
    cell: ({ row }) => (
      <QuantumSafetyBadge value={row.original.quantum_safety} />
    ),
    meta: {
      label: "Key exchange",
      facet: {
        kind: "enum",
        label: "Key exchange",
        get: (r: T) => r.quantum_safety.value,
        formatValue: (v) => ({ label: LABELS[v as QuantumSafetyValue] }),
        unions: [
          {
            value: "not_quantum_safe",
            label: "Not quantum-safe",
            of: ["may_fall_back", "classical", "unknown"],
          },
        ],
      },
      export: { value: (r: T) => r.quantum_safety.label },
    },
  }
}
