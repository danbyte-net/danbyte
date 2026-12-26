import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { IkeVersion, KeyExchangeMethod } from "@/lib/api"
import type { SelectOption, SelectOptionGroup } from "@/components/forms/select"

/** The groups an IPsec profile can name. The server's list
 * (`api/key_exchange.py`) is the only one; nothing is repeated here. */
export function useKeyExchangeMethods() {
  return useQuery({
    queryKey: ["key-exchange-methods"],
    queryFn: () =>
      api<KeyExchangeMethod[]>("/api/ipsec-profiles/key-exchanges/"),
    staleTime: Infinity,
  })
}

const option = (m: KeyExchangeMethod): SelectOption => ({
  value: String(m.number),
  label: m.label,
})

/** The options of a group select: the usual ones first, then post-quantum
 * (IKEv2 only) and weak ones under a heading. The current value is always
 * there, so a profile saved with another number still shows it. */
export function groupOptions(
  methods: KeyExchangeMethod[],
  current: string,
  ikeVersion: IkeVersion
): { options: SelectOption[]; groups: SelectOptionGroup[] } {
  const options = methods.filter((m) => m.judgement === "fine").map(option)
  const groups: SelectOptionGroup[] = []
  const postQuantum = methods.filter(
    (m) =>
      m.judgement === "quantum_safe" &&
      (ikeVersion === 2 || String(m.number) === current)
  )
  const weak = methods.filter((m) => m.judgement === "weak")
  if (postQuantum.length)
    groups.push({ label: "Post-quantum", options: postQuantum.map(option) })
  if (weak.length) groups.push({ label: "Weak", options: weak.map(option) })
  if (current && !methods.some((m) => String(m.number) === current))
    options.unshift({
      value: current,
      label: methods.length ? `${current} - not a known group` : current,
    })
  return { options, groups }
}
