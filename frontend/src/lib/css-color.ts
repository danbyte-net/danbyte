/**
 * A theme token's colour for canvas code (three.js, 2D canvas) that cannot
 * read `var(--…)`: the computed value of a custom property on the root, as
 * `#rrggbb`. The tokens in styles.css are `oklch()`, which three's Color
 * does not parse, so that form is converted here; hex and rgb() pass on.
 */
export function readCssColor(name: string, fallback: string): string {
  if (typeof document === "undefined") return fallback
  const raw = getComputedStyle(document.documentElement)
    .getPropertyValue(name)
    .trim()
  return cssColorToHex(raw) ?? fallback
}

/** `#rrggbb` from a CSS colour string: hex, rgb() or oklch(); null for
 * anything else (a var() the root did not resolve, a name). */
export function cssColorToHex(raw: string): string | null {
  const s = raw.trim().toLowerCase()
  if (/^#[0-9a-f]{6}$/.test(s)) return s
  if (/^#[0-9a-f]{3}$/.test(s))
    return `#${s[1]}${s[1]}${s[2]}${s[2]}${s[3]}${s[3]}`
  const rgb = s.match(/^rgba?\(\s*([\d.]+)[\s,]+([\d.]+)[\s,]+([\d.]+)/)
  if (rgb) return toHex([+rgb[1] / 255, +rgb[2] / 255, +rgb[3] / 255])
  const ok = s.match(/^oklch\(\s*([\d.]+)(%?)\s+([\d.]+)\s+([\d.]+)/)
  if (ok) {
    const l = ok[2] ? +ok[1] / 100 : +ok[1]
    return toHex(oklchToSrgb(l, +ok[3], +ok[4]))
  }
  return null
}

/** OKLCH → gamma-encoded sRGB, each 0..1 (clamped). */
export function oklchToSrgb(
  l: number,
  c: number,
  hDeg: number
): [number, number, number] {
  const h = (hDeg * Math.PI) / 180
  const a = c * Math.cos(h)
  const b = c * Math.sin(h)
  const l_ = (l + 0.3963377774 * a + 0.2158037573 * b) ** 3
  const m_ = (l - 0.1055613458 * a - 0.0638541728 * b) ** 3
  const s_ = (l - 0.0894841775 * a - 1.291485548 * b) ** 3
  const lin = [
    4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_,
    -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_,
    -0.0041960863 * l_ - 0.7034186147 * m_ + 1.707614701 * s_,
  ]
  const enc = (x: number) => {
    const v = Math.min(1, Math.max(0, x))
    return v <= 0.0031308 ? 12.92 * v : 1.055 * v ** (1 / 2.4) - 0.055
  }
  return [enc(lin[0]), enc(lin[1]), enc(lin[2])]
}

function toHex(rgb: readonly number[]): string {
  return `#${rgb
    .map((v) =>
      Math.round(Math.min(1, Math.max(0, v)) * 255)
        .toString(16)
        .padStart(2, "0")
    )
    .join("")}`
}
