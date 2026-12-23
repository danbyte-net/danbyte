import { cardAnchor } from "@/components/settings/settings-card"
import { SETTINGS_CARDS } from "@/lib/settings-catalog"

// The tabs, each a subject. Which card is under which is the catalog's to say
// (`tab` in lib/settings-catalog.json), as links and search go by the card.
export const PREFERENCE_TABS = [
  { value: "profile", label: "Profile" },
  { value: "display", label: "Display" },
  { value: "menu", label: "Menu" },
  { value: "sign-in", label: "Sign-in & keys" },
  { value: "tables", label: "Table layouts" },
] as const
export type PreferenceTab = (typeof PREFERENCE_TABS)[number]["value"]

export const isPreferenceTab = (v: unknown): v is PreferenceTab =>
  PREFERENCE_TABS.some((t) => t.value === v)

/** The tab a card is under, by the anchor links name it with. */
export function tabOfCard(hash: string): PreferenceTab | undefined {
  const tab = SETTINGS_CARDS.find(
    (c) => c.page === "preferences" && cardAnchor(c.label) === hash
  )?.tab
  return isPreferenceTab(tab) ? tab : undefined
}
