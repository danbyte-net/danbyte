import { readFileSync, readdirSync } from "node:fs"
import { join } from "node:path"

import { QueryClient } from "@tanstack/react-query"
import { describe, expect, it } from "vitest"

import {
  PLAN_CAPABLE,
  invalidateObjectQueries,
  isPlanCapable,
} from "./save-object"

/**
 * The guard that makes migrating ~70 forms verifiable instead of hopeful.
 *
 * Planning reuses the real edit forms, which means every form must route its
 * write through `useSaveObject`. A form that still calls `api()` with PATCH/POST
 * directly would, in plan mode, change the live object while the banner promised
 * nothing would be written. `PLAN_CAPABLE` keeps un-migrated types unreachable,
 * and this test keeps the two facts honest:
 *
 *  1. every type listed as plan-capable has actually been migrated, and
 *  2. the list of not-yet-migrated forms only ever shrinks.
 */

const SRC = join(import.meta.dirname ?? __dirname, "..")

/** Files whose direct writes are NOT single-object saves, so they never belong
 *  to a form's plan path: bulk endpoints, reconcile/sync actions, deploys,
 *  imports, and the save helper itself. */
const NOT_OBJECT_SAVES = [
  "component-bulk-bar.tsx",
  "save-object.ts",
  "bulk-edit",
  "bulk.tsx",
  "table-io.tsx",
]

/** The last files whose PATCH/POST is **not** an object edit form, so no plan
 *  path leads to them. Kept as an explicit list rather than a pattern so a new
 *  form that writes directly still fails the test below.
 *
 *  The assertion is **directional**: the scan must be a SUBSET of this list, so
 *  migrating a form needs no edit here (the scan just shrinks). */
const UNMIGRATED_FORMS = new Set<string>([
  // Not planned through a form: a blueprint and a pipeline are recipes, no
  // objects in the inventory. Both write with `patchVersioned`.
  "components/blueprints/blueprint-form.tsx",
  "components/deploy-pipeline-editor.tsx",
  // Multi-step wizards: they create several objects in sequence, which is not a
  // single-object save and has no meaning as one planned change.
  "components/automation-target-wizard.tsx",
  // How a check runs in one prefix. Monitoring can't be planned, and the button
  // that opens it is off inside a change set.
  "components/monitoring/edit-prefix-check-dialog.tsx",
  // Seats a transceiver in a port: creates the item, takes the old one out
  // and seats the new one - several writes in sequence, not one object's
  // form, and no plan path leads to the interface page's Transceiver row.
  "components/transceiver-dialog.tsx",
  // Moves a part between a device and stock: takes it out of its bay or
  // port and files it at a site, or the reverse - several writes in
  // sequence, not one object's form.
  "components/stock-place.tsx",
  // Accepts, ignores or links one proposal of the ServiceNow review: actions
  // on a queue row, checked against the version shown, not an object's form.
  "components/servicenow/change-dialog.tsx",
  // Saves a connection's import setup and schedule (and may start a sync):
  // integration settings, never planned.
  "components/servicenow/import-setup-dialog.tsx",
  // The Catalyst Center review and import setup: as the ServiceNow ones.
  "components/catalyst/change-dialog.tsx",
  "components/catalyst/import-setup-dialog.tsx",
  // Marks a release's change list as read: a per-user note, not an object.
  "components/whats-new/whats-new-dialog.tsx",
  // Direct manipulation, not a form: dragging a device in the 3D scene and
  // editing floor-plan tiles both write positions as you move things.
  "components/floorplan3d/scene.tsx",
  "routes/floorplans.$id.tsx",
  // A device's mounting is on the floor plan's tile, which no plan holds:
  // while planning, the tab is to read only.
  "components/device-room-fields.tsx",
  // A dashboard's board saves its layout as widgets are dragged and resized;
  // its settings form goes through useSaveObject.
  "components/dashboard/named-board.tsx",
  // Uploads a file to a generic attachment endpoint.
  "components/object-documents.tsx",
  // Uploads a 3D model pack archive and starts its check / install job: a
  // background run that creates many types, not a single-object save.
  "components/model-pack-install-dialog.tsx",
  // Row action, not the object's form: flips `monitored` on one service.
  "routes/services.$id.tsx",
  // A delivery's date, carrier and tracking: it moves its rows' dates and
  // tells the destination, a workflow step with no planned change.
  "routes/deliveries.$id.tsx",
  // Deployment settings, not a domain object.
  "components/settings/single-sign-on.tsx",
  // Picks from a list and makes several rules at once.
  "components/tag-rules/ready-made.tsx",
  // A rule that starts to set tags at once: it can't wait in a plan.
  "components/tag-rules/tag-rule-form.tsx",
  // Rules on change sets, not objects a change set can hold.
  "components/change-sets/approval-rules.tsx",
  "routes/settings.email.tsx",
  "routes/settings.backups.tsx",
  // External-sync writes: saving pushes to a live Windows server over WinRM
  // (Add/Set/Remove-DhcpServerv4Reservation, Add-DhcpServerv4Scope) - replaying
  // one later as a planned change can't honour that contract, so these stay
  // direct on purpose. The DNS zone dialog is the sibling authoring flow and
  // stays with them.
  "components/integrations/dhcp-reservation-dialog.tsx",
  "components/integrations/dhcp-scope-dialog.tsx",
  "components/integrations/dns-zone-dialog.tsx",
  "components/integrations/windows-connection-dialog.tsx",
  // A hypervisor connection: it carries a login, which no plan may hold.
  "routes/virtualization-sources.index.tsx",
])

function walk(dir: string): string[] {
  const out: string[] = []
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = join(dir, entry.name)
    if (entry.isDirectory()) out.push(...walk(full))
    else if (/\.tsx?$/.test(entry.name) && !entry.name.endsWith(".test.tsx"))
      out.push(full)
  }
  return out
}

/** Files that look like a single-object create/update write. */
function formsWritingDirectly(): string[] {
  const hits: string[] = []
  for (const file of walk(SRC)) {
    if (NOT_OBJECT_SAVES.some((skip) => file.includes(skip))) continue
    if (file.includes("routeTree.gen.ts")) continue
    const src = readFileSync(file, "utf8")
    const looksLikeForm =
      /onSaved|FormFooter|useFieldErrors/.test(src) ||
      /-form\.tsx$|-dialog\.tsx$/.test(file)
    if (!looksLikeForm) continue
    // A write to a plain object endpoint: /api/<things>/ or /api/<things>/<id>/
    const writes =
      /method:\s*"(PATCH|POST)"/.test(src) &&
      /api<[^>]*>\(\s*[`"]\/api\/[a-z-]+\/(\$\{[^}]+\}\/)?[`"]/.test(src)
    if (writes && !src.includes("useSaveObject")) {
      hits.push(file.slice(SRC.length + 1))
    }
  }
  return hits.sort()
}

describe("plan-capable forms", () => {
  it("only lists types whose forms go through useSaveObject", () => {
    // Each plan-capable type must have a migrated form. Spot-check by file:
    // the type's form is the one that names the type in a saveObject call.
    const migrated = new Set<string>()
    for (const file of walk(SRC)) {
      const src = readFileSync(file, "utf8")
      if (!src.includes("useSaveObject")) continue
      for (const m of src.matchAll(/objectType:\s*"([^"]+)"/g)) {
        migrated.add(m[1])
      }
      // A dialog shared by two kinds keeps its types in a lookup map rather than
      // inline (console ports vs console server ports), so also count any
      // app-label literal in a file that routes writes through the helper.
      for (const m of src.matchAll(
        /"((?:api|core|auth|auth_api|customization|integrations|routing)\.[a-z]+)"/g
      )) {
        migrated.add(m[1])
      }
    }
    const claimed = [...PLAN_CAPABLE].sort()
    const missing = claimed.filter((t) => !migrated.has(t))
    expect(
      missing,
      "PLAN_CAPABLE names a type with no migrated form - plan mode would " +
        "write to the live object"
    ).toEqual([])
  })

  it("never introduces a new form that writes directly", () => {
    const unexpected = formsWritingDirectly().filter(
      (f) => !UNMIGRATED_FORMS.has(f)
    )
    expect(
      unexpected,
      "This form writes straight to the API. Route it through useSaveObject " +
        "so planning can reuse it - see any *-form.tsx for the pattern."
    ).toEqual([])
  })

  it("isPlanCapable is exact, not prefix-matched", () => {
    expect(isPlanCapable("api.device")).toBe(true)
    // Excluded on purpose - a cable's payload is termination arrays, not fields.
    expect(isPlanCapable("api.cable")).toBe(false)
    expect(isPlanCapable("api.dev")).toBe(false)
    expect(isPlanCapable("")).toBe(false)
  })
})

describe("invalidateObjectQueries", () => {
  it("marks every query keyed by the object stale and leaves the rest", () => {
    const qc = new QueryClient()
    qc.setQueryData(["region", "r1"], { id: "r1" })
    qc.setQueryData(["sites", "by-region", "r1"], [])
    qc.setQueryData(["region", "r2"], { id: "r2" })
    qc.setQueryData(["regions"], [])

    invalidateObjectQueries(qc, "r1")

    const stale = (key: unknown[]) => qc.getQueryState(key)?.isInvalidated
    expect(stale(["region", "r1"])).toBe(true)
    expect(stale(["sites", "by-region", "r1"])).toBe(true)
    expect(stale(["region", "r2"])).toBe(false)
    expect(stale(["regions"])).toBe(false)
  })
})
