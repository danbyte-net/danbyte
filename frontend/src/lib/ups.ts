import type {
  DeviceTypeUps,
  ModuleTypeUps,
  UpsBattery,
  UpsRuntime,
} from "@/lib/api"

/** What a type says about a UPS and its batteries (docs/dcim/ups.md), as the
 * forms hold it: text, blank for not given. */

export const CHEMISTRIES = [
  { value: "vrla", label: "Lead-acid (VRLA)" },
  { value: "li-ion", label: "Lithium-ion" },
  { value: "nimh", label: "NiMH" },
  { value: "nizn", label: "Nickel-zinc" },
  { value: "supercap", label: "Supercapacitor" },
]

export const DEVICE_KINDS = [
  { value: "ups", label: "UPS" },
  { value: "battery", label: "Battery cabinet" },
]

export const MODULE_KINDS = [
  { value: "power", label: "Power module" },
  { value: "battery", label: "Battery module" },
]

export const PHASES = [
  { value: "1", label: "1-phase" },
  { value: "3", label: "3-phase" },
]

const NUMBERS = new Set([
  "kw",
  "kva",
  "phases_in",
  "phases_out",
  "efficiency_pct",
  "wh",
  "life_years",
])

export interface BatteryDraft {
  wh: string
  chemistry: string
  life_years: string
}

/** The maker's runtime table: a column per number of battery strings, a row
 * per load. */
export interface RuntimeDraft {
  strings: string[]
  rows: { kw: string; minutes: string[] }[]
}

export interface DeviceUpsDraft {
  kind: "" | "ups" | "battery"
  kw: string
  kva: string
  phases_in: string
  phases_out: string
  voltage_in: string
  voltage_out: string
  efficiency_pct: string
  battery: BatteryDraft
  runtime: RuntimeDraft
}

export interface ModuleUpsDraft extends BatteryDraft {
  kind: "" | "power" | "battery"
  kw: string
  kva: string
}

const text = (v: number | string | null | undefined) =>
  v == null ? "" : String(v)

const batteryDraft = (b: UpsBattery | null | undefined): BatteryDraft => ({
  wh: text(b?.wh),
  chemistry: text(b?.chemistry),
  life_years: text(b?.life_years),
})

export function runtimeDraft(table: UpsRuntime[] | undefined): RuntimeDraft {
  const cols = table ?? []
  const loads = [
    ...new Set(cols.flatMap((c) => c.points.map(([kw]) => kw))),
  ].sort((a, b) => a - b)
  return {
    strings: cols.map((c) => String(c.strings)),
    rows: loads.map((kw) => ({
      kw: String(kw),
      minutes: cols.map((c) => text(c.points.find(([k]) => k === kw)?.[1])),
    })),
  }
}

export const deviceUpsDraft = (
  ups: DeviceTypeUps | null | undefined
): DeviceUpsDraft => ({
  kind: ups?.kind ?? "",
  kw: text(ups?.kw),
  kva: text(ups?.kva),
  phases_in: text(ups?.phases_in),
  phases_out: text(ups?.phases_out),
  voltage_in: text(ups?.voltage_in),
  voltage_out: text(ups?.voltage_out),
  efficiency_pct: text(ups?.efficiency_pct),
  battery: batteryDraft(ups?.battery),
  runtime: runtimeDraft(ups?.runtime),
})

export const moduleUpsDraft = (
  ups: ModuleTypeUps | null | undefined
): ModuleUpsDraft => ({
  kind: ups?.kind ?? "",
  kw: text(ups?.kw),
  kva: text(ups?.kva),
  ...batteryDraft(ups),
})

/** The filled-in keys, numbers as numbers. */
function filled(draft: object, keys: readonly string[]) {
  const from = draft as Record<string, string>
  return Object.fromEntries(
    keys.flatMap((k) => {
      const v = from[k].trim()
      return v ? [[k, NUMBERS.has(k) ? Number(v) : v]] : []
    })
  )
}

const BATTERY = ["wh", "chemistry", "life_years"] as const

/** The table as it is stored. A cell with no minutes is left out, and so is a
 * column with none. What is wrong in the rest the server says. */
export function runtimePayload(t: RuntimeDraft): UpsRuntime[] {
  return t.strings.flatMap((strings, c) => {
    const points = t.rows
      .filter((r) => r.kw.trim() && r.minutes[c]?.trim())
      .map((r): [number, number] => [Number(r.kw), Number(r.minutes[c])])
    return points.length ? [{ strings: Number(strings), points }] : []
  })
}

export function deviceUpsPayload(d: DeviceUpsDraft): DeviceTypeUps | null {
  if (!d.kind) return null
  const battery = filled(d.battery, BATTERY)
  const withBattery = Object.keys(battery).length ? { battery } : {}
  if (d.kind === "battery") return { kind: d.kind, ...withBattery }
  const runtime = runtimePayload(d.runtime)
  return {
    kind: d.kind,
    ...filled(d, [
      "kw",
      "kva",
      "phases_in",
      "phases_out",
      "voltage_in",
      "voltage_out",
      "efficiency_pct",
    ]),
    ...withBattery,
    ...(runtime.length ? { runtime } : {}),
  }
}

export function moduleUpsPayload(d: ModuleUpsDraft): ModuleTypeUps | null {
  if (!d.kind) return null
  return {
    kind: d.kind,
    ...filled(d, d.kind === "power" ? ["kw", "kva"] : BATTERY),
  }
}

/** `1,100 Wh`, `12.5 kWh`. */
export function energyText(wh: number): string {
  return wh >= 10_000
    ? `${(wh / 1000).toLocaleString("en", { maximumFractionDigits: 1 })} kWh`
    : `${wh.toLocaleString("en")} Wh`
}

/** `7 min`, `1 h 20 min`; under ten minutes with one decimal. */
export function minutesText(min: number): string {
  if (min < 10) return `${Math.round(min * 10) / 10} min`
  const whole = Math.round(min)
  if (whole < 60) return `${whole} min`
  const rest = whole % 60
  return `${Math.floor(whole / 60)} h${rest ? ` ${rest} min` : ""}`
}

export const wattsText = (w: number): string =>
  w >= 1000
    ? `${(w / 1000).toLocaleString("en", { maximumFractionDigits: 2 })} kW`
    : `${w} W`

const rating = (u: { kw?: number; kva?: number }) =>
  [u.kw != null && `${u.kw} kW`, u.kva != null && `${u.kva} kVA`]
    .filter(Boolean)
    .join(" / ")

export function batteryText(b: UpsBattery | undefined): string {
  if (!b) return ""
  return [
    CHEMISTRIES.find((c) => c.value === b.chemistry)?.label,
    b.wh != null && energyText(b.wh),
    b.life_years != null && `lasts ${b.life_years} years`,
  ]
    .filter(Boolean)
    .join(", ")
}

/** One line for a device type's or a module type's page. */
export function upsSummary(
  u: DeviceTypeUps | ModuleTypeUps | null | undefined
): string | null {
  if (!u) return null
  const module = "wh" in u || "life_years" in u || "chemistry" in u
  const kind =
    u.kind === "ups"
      ? "UPS"
      : u.kind === "power"
        ? "Power module"
        : "battery" in u
          ? "Battery cabinet"
          : module
            ? "Battery module"
            : "Battery"
  const battery = batteryText(
    "battery" in u ? u.battery : module ? u : undefined
  )
  return [kind, rating(u), battery].filter(Boolean).join(", ")
}
