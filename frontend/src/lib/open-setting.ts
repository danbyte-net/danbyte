import { openGettingStarted } from "@/lib/setup-events"
import type { SettingsElsewhere } from "@/lib/settings-catalog"
import { openWhatsNew } from "@/lib/whats-new"

/** Opens what the settings search finds and is a window, not a page. */
export const OPEN_SETTING: Record<
  NonNullable<SettingsElsewhere["opens"]>,
  () => void
> = {
  "whats-new": () => openWhatsNew(),
  "getting-started": openGettingStarted,
}
