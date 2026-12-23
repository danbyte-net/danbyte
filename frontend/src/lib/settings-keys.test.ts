import { readFileSync, readdirSync } from "node:fs"
import { join } from "node:path"

import { describe, expect, it } from "vitest"

/**
 * Every settings key is saved from exactly one card: none got lost when the
 * cards moved, and no two places set the same thing.
 */
const ROOT = join(process.cwd(), "..")
const SRC = join(process.cwd(), "src")

/** The keys a serializer takes, by its `fields` less the read-only ones. */
function keysOf(file: string, serializer: string): string[] {
  const text = readFileSync(join(ROOT, file), "utf8")
  const start = text.indexOf(`class ${serializer}`)
  const list = (name: string) => {
    const at = text.indexOf(`        ${name} = [`, start)
    const body = text
      .slice(at, text.indexOf("\n        ]", at))
      .replace(/#.*$/gm, "")
    return [...body.matchAll(/"([a-z_0-9]+)"/g)].map((m) => m[1])
  }
  const read = new Set(list("read_only_fields"))
  return list("fields").filter((k) => !read.has(k) && !k.endsWith("_set"))
}

/** What saves settings: a card's store, or one of the two addresses. */
const SAVES =
  /useMirrored|useTenantOnly|useDeploymentSettings\(|"\/api\/(tenant-settings|deployment\/email)\/"/

const files = readdirSync(SRC, { recursive: true })
  .map(String)
  .filter(
    (f) => /\.tsx?$/.test(f) && !/\.test\.|routeTree|lib\/api\.ts/.test(f)
  )
  .map((f) => ({ f, text: readFileSync(join(SRC, f), "utf8") }))
  .filter(({ text }) => SAVES.test(text))

/** Says a key as one to save: in a list of keys, or in what is sent. */
const says = (text: string, key: string) =>
  new RegExp(`"${key}"|\\b${key}:`).test(text)

const savedFrom = (key: string) =>
  files.filter(({ text }) => says(text, key)).map(({ f }) => f)

/** Keys no card names, and why. */
const ELSEWHERE: Record<string, string> = {
  // The secret store's fields come from the server (`secret-stores/`).
  azure_directory_id: "secret store",
  azure_client_id: "secret store",
  // The pop-up and the card lines have addresses of their own.
  override_floorplan_popover: "floorplan-popover/",
  floorplan_popover_fields: "floorplan-popover/",
  floorplan_popover_tile_overrides: "floorplan-popover/",
  override_topology_card: "topology-card/",
  topology_card_fields: "topology-card/",
  topology_card_role_overrides: "topology-card/",
  // Kept for programs: each has its successor on a card.
  override_ui: "override_human_ids, override_device_fields",
  change_sets_need_approval: "change-sets/rules/",
  // Read only, though not listed as such.
  document_builtin_extensions: "read only",
  // The tenant's own summary email has no card yet.
  override_digest: "to come",
}

describe("settings keys", () => {
  it.each([
    ["core/deployment.py", "DeploymentSettingsSerializer"],
    ["core/tenant_settings.py", "TenantSettingsSerializer"],
  ])("%s %s: each is saved from one place", (file, serializer) => {
    const keys = keysOf(file, serializer)
    expect(keys.length).toBeGreaterThan(30)
    const wrong = keys
      .filter((key) => !(key in ELSEWHERE))
      .map((key) => [key, ...savedFrom(key)])
      .filter((row) => row.length !== 2)
    expect(wrong).toEqual([])
  })
})
