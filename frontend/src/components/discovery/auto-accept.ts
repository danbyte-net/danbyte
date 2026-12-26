import type { AutoAccept, AutoMap } from "@/lib/api"

// What a discovery profile accepts without a person: the choices, and in one
// line what each means before it is chosen.

export const AUTO_ACCEPT_LABELS: Record<AutoAccept, string> = {
  off: "Off",
  high: "High confidence",
  medium: "High and medium confidence",
  all: "All",
}

export const AUTO_ACCEPT_MEANS: Record<AutoAccept, string> = {
  off: "Every finding waits for a person.",
  high: "What named its product and version.",
  medium: "Also what gave no version.",
  all: "Also services guessed from the port number alone.",
}

export const AUTO_ACCEPT_INFO =
  "Adds services and software, and links them. It never changes what is recorded, and never sets a platform or accepts a host key. What you ignored stays ignored."

export const AUTO_ACCEPT_OPTIONS = (
  Object.keys(AUTO_ACCEPT_LABELS) as AutoAccept[]
).map((value) => ({ value, label: AUTO_ACCEPT_LABELS[value] }))

export const AUTO_MAP_LABELS: Record<AutoMap, string> = {
  off: "Off",
  named: "When the source names the product",
  name: "Also by name, with one clear match",
}

export const AUTO_MAP_INFO =
  "A mapped application is checked for vulnerabilities. Unless this is off, an application whose name fits one end-of-life product gets that product too. What someone set, switched off, removed or took back is left alone."

export const AUTO_MAP_OPTIONS = (Object.keys(AUTO_MAP_LABELS) as AutoMap[]).map(
  (value) => ({ value, label: AUTO_MAP_LABELS[value] })
)
