import { Monitor, Moon, Sun } from "lucide-react"

import { useTheme } from "@/components/theme-provider"
import type { ThemeMode } from "@/components/theme-provider"

import { ChoiceCards } from "./choice-card"
import type { Choice } from "./choice-card"

const THEMES: Choice<ThemeMode>[] = [
  { value: "light", label: "Light", icon: Sun },
  { value: "dark", label: "Dark", icon: Moon },
  { value: "system", label: "System", icon: Monitor },
]

/** Welcome: the theme, applied as it is picked (this browser only). */
export function WelcomeStep() {
  const { mode, setMode } = useTheme()
  return (
    <div className="space-y-2">
      <p className="text-xs font-medium text-muted-foreground">Theme</p>
      <ChoiceCards
        label="Theme"
        choices={THEMES}
        value={mode}
        onChange={setMode}
        className="sm:grid-cols-3"
      />
    </div>
  )
}
