import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
} from "react"

// Theme provider: `theme` is what is showing (light or dark); `mode` is what
// the user chose - light, dark, or system (follow the OS). The top-bar toggle
// only flips light ⇌ dark (no "system" there, by request); the setup wizard
// and Preferences may pick system. Until something is picked in this browser it
// has the theme an administrator set for everybody (Settings → General →
// Default look), which `/api/me/` brings and is kept for the next visit.
//
// FOUC fix: an inline script in <head> (see __root.tsx) runs BEFORE
// React paints, reads localStorage, and writes `class="dark"` on <html>
// directly. Anything stored that is not "light" or "dark" follows the OS
// there too. By the time this provider mounts, the class is already
// correct - useState just reads it back.
type Theme = "dark" | "light"
export type ThemeMode = Theme | "system"

const ThemeProviderContext = createContext<{
  theme: Theme
  mode: ThemeMode
  toggleTheme: () => void
  setMode: (mode: ThemeMode) => void
  setDefaultMode: (mode: ThemeMode) => void
}>({
  theme: "light",
  mode: "light",
  toggleTheme: () => null,
  setMode: () => null,
  setDefaultMode: () => null,
})

const STORAGE_KEY = "danbyte-theme"
const DEFAULT_KEY = "danbyte-theme-default"
const QUERY = "(prefers-color-scheme: dark)"

function readInitialTheme(): Theme {
  if (typeof window === "undefined") return "light"
  // <html> class is the source of truth - set by the inline script in
  // __root.tsx before this component renders.
  return document.documentElement.classList.contains("dark") ? "dark" : "light"
}

export const isThemeMode = (v: unknown): v is ThemeMode =>
  v === "light" || v === "dark" || v === "system"

function read(key: string): ThemeMode | null {
  if (typeof window === "undefined") return null
  try {
    const stored = localStorage.getItem(key)
    return isThemeMode(stored) ? stored : null
  } catch {
    return null
  }
}

function write(key: string, mode: ThemeMode) {
  try {
    localStorage.setItem(key, mode)
  } catch {
    /* storage blocked */
  }
}

function systemTheme(): Theme {
  return typeof window !== "undefined" && window.matchMedia(QUERY).matches
    ? "dark"
    : "light"
}

export function ThemeProvider({ children }: { children: React.ReactNode }) {
  const [picked, setPicked] = useState(() => read(STORAGE_KEY))
  const [fallback, setFallback] = useState(() => read(DEFAULT_KEY))
  const mode = picked ?? fallback ?? "system"
  const setMode = useCallback((next: ThemeMode) => {
    setPicked(next)
    write(STORAGE_KEY, next)
  }, [])
  const setDefaultMode = useCallback((next: ThemeMode) => {
    setFallback(next)
    write(DEFAULT_KEY, next)
  }, [])
  const [theme, setTheme] = useState<Theme>(readInitialTheme)

  // Follow the OS while the mode is system.
  useEffect(() => {
    if (mode !== "system") {
      setTheme(mode)
      return
    }
    setTheme(systemTheme())
    const mq = window.matchMedia(QUERY)
    const onChange = () => setTheme(mq.matches ? "dark" : "light")
    mq.addEventListener("change", onChange)
    return () => mq.removeEventListener("change", onChange)
  }, [mode])

  useEffect(() => {
    const root = document.documentElement
    if (theme === "dark") root.classList.add("dark")
    else root.classList.remove("dark")
  }, [theme])

  return (
    <ThemeProviderContext.Provider
      value={{
        theme,
        mode,
        toggleTheme: () => setMode(theme === "dark" ? "light" : "dark"),
        setMode,
        setDefaultMode,
      }}
    >
      {children}
    </ThemeProviderContext.Provider>
  )
}

export const useTheme = () => useContext(ThemeProviderContext)
