/** People's avatar colours. Mirrors `auth_api/avatars.py`: the same palette
 * keys in the same order, and the same default derived from the user id. */

export const AVATAR_PALETTE = [
  "red",
  "orange",
  "amber",
  "lime",
  "green",
  "teal",
  "cyan",
  "sky",
  "blue",
  "indigo",
  "violet",
  "pink",
] as const

export type AvatarColor = (typeof AVATAR_PALETTE)[number]

/** Tinted fill + readable text in light and dark. Literal class strings so
 * Tailwind keeps them. */
export const AVATAR_CLASSES: Record<AvatarColor, string> = {
  red: "bg-red-500/20 text-red-700 dark:text-red-300",
  orange: "bg-orange-500/20 text-orange-700 dark:text-orange-300",
  amber: "bg-amber-500/20 text-amber-700 dark:text-amber-300",
  lime: "bg-lime-500/20 text-lime-700 dark:text-lime-300",
  green: "bg-green-500/20 text-green-700 dark:text-green-300",
  teal: "bg-teal-500/20 text-teal-700 dark:text-teal-300",
  cyan: "bg-cyan-500/20 text-cyan-700 dark:text-cyan-300",
  sky: "bg-sky-500/20 text-sky-700 dark:text-sky-300",
  blue: "bg-blue-500/20 text-blue-700 dark:text-blue-300",
  indigo: "bg-indigo-500/20 text-indigo-700 dark:text-indigo-300",
  violet: "bg-violet-500/20 text-violet-700 dark:text-violet-300",
  pink: "bg-pink-500/20 text-pink-700 dark:text-pink-300",
}

/** Coprime with the palette length: twelve consecutive ids, twelve colours. */
const STRIDE = 7
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-/i

export function defaultAvatarColor(
  id: number | string | null | undefined
): AvatarColor {
  // Somebody without an account has the id of a contact, a UUID.
  const n =
    typeof id === "string" && UUID.test(id)
      ? parseInt(id.slice(0, 8), 16)
      : Math.abs(Math.trunc(Number(id) || 0))
  return AVATAR_PALETTE[(n * STRIDE) % AVATAR_PALETTE.length]
}

export function isAvatarColor(c: unknown): c is AvatarColor {
  return (
    typeof c === "string" && (AVATAR_PALETTE as readonly string[]).includes(c)
  )
}

/** Two letters: first + last word's initial, or the first two characters. */
export function initials(name: string | null | undefined): string {
  const parts = (name ?? "")
    .trim()
    .split(/[\s._@-]+/)
    .filter(Boolean)
  if (parts.length === 0) return "?"
  const chars =
    parts.length >= 2
      ? parts[0][0] + parts[parts.length - 1][0]
      : parts[0].slice(0, 2)
  return chars.toUpperCase()
}
