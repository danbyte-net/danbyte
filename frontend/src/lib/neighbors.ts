import type { QueryClient } from "@tanstack/react-query"

const KIND_WORDS: Record<string, [string, string]> = {
  switch: ["switch or router", "switches or routers"],
  ap: ["access point", "access points"],
  phone: ["phone", "phones"],
  other: ["other", "other"],
}

/** "14 phones" - how many of one kind of neighbour. */
export function kindCount(k: { kind: string; count: number }): string {
  const words = KIND_WORDS[k.kind] ?? KIND_WORDS.other
  return `${k.count} ${words[k.count === 1 ? 0 : 1]}`
}

/** Everything that shows which device a neighbour is (#581). */
export function invalidateNeighbors(qc: QueryClient) {
  for (const key of [
    "neighbours",
    "neighbour",
    "topology-unknown-neighbours",
    "topology-ghosts",
    "device-topology-ghosts",
    "device-snmp",
  ])
    qc.invalidateQueries({ queryKey: [key] })
}
