import { redirect } from "@tanstack/react-router"

import { movedTo } from "@/lib/settings-catalog"

interface Arrival {
  location: { hash: string; search: unknown }
}

/**
 * The `beforeLoad` of an address that moved: a card it names goes to where
 * the card is now, anything else to `to`. A level asked for (`?scope=`) and
 * the other parameters go along.
 *
 * Its route has `ssr: false`: a server is not told the `#card` of an address,
 * and would send it to the page's first card.
 */
export function forward(from: string, to: string, tab?: string) {
  return ({ location }: Arrival) => {
    const hash = location.hash.replace(/^#/, "")
    const card = hash ? movedTo(from, hash) : undefined
    const asked = location.search as Record<string, unknown>
    throw redirect({
      to: card?.to ?? to,
      hash: card ? card.hash : hash || undefined,
      search: {
        ...asked,
        ...(tab ? { tab } : {}),
        ...card?.search,
      },
    } as never)
  }
}
