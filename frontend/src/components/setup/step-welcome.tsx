import { List, Monitor, Moon, PanelLeft, Sun } from "lucide-react"

import { useTheme } from "@/components/theme-provider"
import type { ThemeMode } from "@/components/theme-provider"
import { useMenuLook } from "@/lib/menu-look"
import type { MenuStyle } from "@/lib/menu-look"
import { useUserPrefs } from "@/lib/use-user-prefs"

import { ChoiceCards } from "./choice-card"
import type { Choice } from "./choice-card"
import { MenuPicture } from "./menu-picture"

const THEMES: Choice<ThemeMode>[] = [
  { value: "light", label: "Light", icon: Sun },
  { value: "dark", label: "Dark", icon: Moon },
  { value: "system", label: "System", icon: Monitor },
]

const MENUS: Choice<MenuStyle>[] = [
  {
    value: "standard",
    label: "Standard",
    line: "Pages open inside the menu",
    icon: List,
    picture: <MenuPicture style="standard" />,
  },
  {
    value: "side",
    label: "Side panel",
    line: "Pages have their own column",
    icon: PanelLeft,
    picture: <MenuPicture style="side" />,
  },
]

/** Welcome: how Danbyte looks for the person who sets it up. The theme is of
 * this browser, the menu is saved with their preferences as it is picked. */
export function WelcomeStep() {
  const { mode, setMode } = useTheme()
  const { style } = useMenuLook()
  const { setPref } = useUserPrefs()
  return (
    <div className="space-y-5">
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
      <div className="space-y-2">
        <p className="text-xs font-medium text-muted-foreground">Menu</p>
        <ChoiceCards
          label="Menu"
          choices={MENUS}
          value={style}
          onChange={(v) => setPref("menu_style", v)}
        />
      </div>
      <p className="text-xs text-muted-foreground">
        This is only for you. You can change it later in Preferences.
      </p>
    </div>
  )
}
