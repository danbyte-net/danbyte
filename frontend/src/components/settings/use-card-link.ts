import { useEffect } from "react"
import { useNavigate, useRouterState } from "@tanstack/react-router"

import { cardAt } from "@/lib/settings-catalog"
import { useSettingsScopes } from "@/components/settings/use-settings-scopes"

/** How long a card may take to load before the link gives up on it. */
const WAIT_MS = 10_000
/** How long it is kept in view while the cards around it find their places. */
const FOLLOW_MS = 3000
const MARK_MS = 2500
const HANDS = ["wheel", "pointerdown", "keydown", "touchstart"] as const

/**
 * Lands a link on the card it names (`#mail-server`): opens the level the
 * card is at, waits until the card is there, brings it into view and marks
 * it for a moment. It stops following once somebody scrolls or clicks.
 */
export function useCardLink() {
  const held = useSettingsScopes()
  const navigate = useNavigate()
  const location = useRouterState({ select: (s) => s.location })
  const { pathname, hash } = location
  const { scope } = location.search as { scope?: unknown }
  // The same link again is a new visit.
  const visit = (location.state as { __TSR_key?: string }).__TSR_key

  const level =
    hash && scope === undefined
      ? cardAt(pathname, hash, held)?.level
      : undefined
  useEffect(() => {
    if (!level) return
    void navigate({
      to: ".",
      search: (prev: Record<string, unknown>) => ({ ...prev, scope: level }),
      hash,
      replace: true,
    })
  }, [level, hash, navigate])

  useEffect(() => {
    if (!hash || level || typeof ResizeObserver === "undefined") return
    let card: HTMLElement | null = null
    const timers: ReturnType<typeof setTimeout>[] = []
    const show = () => card?.scrollIntoView({ block: "start" })
    const grown = new ResizeObserver(show)
    const letGo = () => {
      grown.disconnect()
      for (const e of HANDS) window.removeEventListener(e, letGo, true)
    }
    const find = () => {
      card = document.getElementById(hash)
      if (!card) return false
      const found = card
      grown.observe(card.closest("[data-settings-page]") ?? card)
      show()
      found.setAttribute("data-marked", "")
      timers.push(
        setTimeout(() => found.removeAttribute("data-marked"), MARK_MS),
        setTimeout(letGo, FOLLOW_MS)
      )
      for (const e of HANDS) window.addEventListener(e, letGo, true)
      return true
    }
    const added = new MutationObserver(() => {
      if (find()) added.disconnect()
    })
    if (!find()) {
      added.observe(document.body, { childList: true, subtree: true })
      timers.push(setTimeout(() => added.disconnect(), WAIT_MS))
    }
    return () => {
      added.disconnect()
      letGo()
      timers.forEach(clearTimeout)
      card?.removeAttribute("data-marked")
    }
  }, [hash, level, visit])
}
