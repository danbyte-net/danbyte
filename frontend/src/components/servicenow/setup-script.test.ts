import { readFileSync } from "node:fs"
import { resolve } from "node:path"
import { describe, expect, it } from "vitest"

import { ServiceNowSim } from "./servicenow-sim"

// The scripts Danbyte generates, run against a simulated instance. Set
// SN_SCRIPTS to a folder with setup.js and undo.js to run generated output.
const PROPERTY = "glide.oauth.inbound.client.credential.grant_type.enabled"
const CONFIG = JSON.stringify({
  user: "danbyte.sync",
  roles: ["cmdb_read"],
  tables: [
    "core_company",
    "sys_dictionary",
    "sys_db_object",
    "sys_glide_object",
  ],
  role: "danbyte_read",
  mark: "Made by the Danbyte setup script. Do not edit.",
  property: PROPERTY,
})
const DIR =
  process.env.SN_SCRIPTS ??
  resolve(process.cwd(), "../integrations/servicenow_scripts")
const load = (name: string) =>
  readFileSync(resolve(DIR, name), "utf8").replace(
    "__DANBYTE_CONFIG__",
    () => CONFIG
  )
const SETUP = load("setup.js")
const UNDO = load("undo.js")

const TABLES = [
  "core_company",
  "sys_dictionary",
  "sys_db_object",
  "sys_glide_object",
]

/** An instance with a read rule on each name the script wants to add to. */
function instance() {
  const sim = new ServiceNowSim()
  for (const t of TABLES) {
    sim.rule(t, ["itil"])
    sim.rule(`${t}.*`, ["itil"])
  }
  return sim
}
const snapshot = (sim: ServiceNowSim) => JSON.stringify(sim.db)
const user = (sim: ServiceNowSim) =>
  sim.db.sys_user.find((u) => u.user_name === "danbyte.sync")
const rolesOf = (sim: ServiceNowSim, id: string) =>
  sim.db.sys_user_has_role
    .filter((h) => h.user === id)
    .map((h) => sim.db.sys_user_role.find((r) => r.sys_id === h.role)?.name)
const levels = (t: string) => [
  [t, "sys_metadata", "*"],
  [`${t}.*`, "sys_metadata.*", "*.*"],
]

describe("setup script", () => {
  it("sets up a fresh instance", () => {
    const sim = instance()
    const out = sim.run(SETUP)
    expect(out).toContain("User danbyte.sync: created")
    expect(out.match(/Read rule .*: created/g)).toHaveLength(8)
    expect(out.trim().endsWith("DONE")).toBe(true)
    expect(user(sim)).toMatchObject({
      first_name: "Danbyte",
      last_name: "Sync",
      identity_type: "machine",
      web_service_access_only: "1",
    })
    expect(user(sim)).not.toHaveProperty("user_password")
    expect(rolesOf(sim, user(sim)!.sys_id)).toEqual([
      "cmdb_read",
      "danbyte_read",
    ])
    expect(sim.db.sys_properties).toMatchObject([
      { name: PROPERTY, value: "true" },
    ])
    const ours = sim.db.sys_security_acl.slice(8)
    expect(ours.map((a) => a.name)).toEqual(
      TABLES.flatMap((t) => [t, `${t}.*`])
    )
    expect(ours.every((a) => a.operation === "op-read")).toBe(true)
    expect(ours.every((a) => a.active === "1")).toBe(true)
    for (const t of TABLES)
      for (const names of levels(t))
        expect(sim.canRead("danbyte_read", names, true)).toBe(true)
  })

  it("changes nothing on a second run", () => {
    const sim = instance()
    sim.run(SETUP)
    const before = snapshot(sim)
    const out = sim.run(SETUP)
    expect(snapshot(sim)).toBe(before)
    expect(out).not.toMatch(/created|updated/)
    expect(out.match(/already there/g)).toHaveLength(13)
  })

  it("fills in a nameless user and keeps a name that is there", () => {
    const sim = instance()
    const id = sim.add("sys_user", {
      user_name: "danbyte.sync",
      first_name: "Ann",
      identity_type: "human",
      active: "1",
    })
    const out = sim.run(SETUP)
    expect(out).toContain("updated last name, identity type")
    expect(user(sim)).toMatchObject({
      sys_id: id,
      first_name: "Ann",
      last_name: "Sync",
      identity_type: "machine",
    })
  })

  it.each(["machine", "Machine"])(
    "leaves a user that is already %s alone",
    (kind) => {
      const sim = instance()
      sim.run(SETUP)
      user(sim)!.identity_type = kind
      const out = sim.run(SETUP)
      expect(out).toContain("User danbyte.sync: already there")
      expect(out).not.toContain("identity type")
      expect(user(sim)!.identity_type).toBe(kind)
    }
  )

  it("works where the newer fields don't exist", () => {
    const sim = instance()
    sim.fields = []
    expect(sim.run(SETUP)).toContain("DONE")
    expect(user(sim)).not.toHaveProperty("identity_type")
  })

  it.each<[string, (s: ServiceNowSim) => void, string]>([
    ["not elevated", (s) => (s.elevated = false), "Elevate to security_admin"],
    [
      "a missing role",
      (s) =>
        (s.db.sys_user_role = s.db.sys_user_role.filter(
          (r) => r.name !== "cmdb_read"
        )),
      "Role cmdb_read is missing",
    ],
    [
      "a missing table",
      (s) => delete s.db.sys_db_object,
      "Table sys_db_object is missing",
    ],
    [
      "somebody else's role of that name",
      (s) => s.add("sys_user_role", { name: "danbyte_read" }),
      "was not made by this script",
    ],
    [
      "an admin account",
      (s) => {
        const id = s.add("sys_user", { user_name: "danbyte.sync" })
        s.add("sys_user_has_role", { user: id, role: s.roleId("admin") })
      },
      "is an admin",
    ],
  ])("stops before any change: %s", (_, arrange, message) => {
    const sim = instance()
    arrange(sim)
    const before = snapshot(sim)
    const out = sim.run(SETUP)
    expect(out).toContain("STOPPED")
    expect(out).toContain(message)
    expect(snapshot(sim)).toBe(before)
  })

  it("leaves no live rule behind when its role can't be added", () => {
    const sim = instance()
    sim.refuse.add("sys_security_acl_role")
    const out = sim.run(SETUP)
    expect(out).toContain(
      "STOPPED: Read rule core_company: its role could not be set"
    )
    expect(sim.db.sys_security_acl).toHaveLength(8)
    sim.refuse.clear()
    expect(sim.run(SETUP)).toContain("DONE")
  })

  it.each([
    "",
    ' {"users":[],"grants":[],"property":""}',
    ' {"users":[],"grants":[],"rules":["0000',
  ])("goes on from an earlier run, whatever it recorded: %s", (rest) => {
    const sim = instance()
    sim.add("sys_user_role", {
      name: "danbyte_read",
      description: `Made by the Danbyte setup script. Do not edit.${rest}`,
    })
    const out = sim.run(SETUP)
    expect(out).toContain("Role danbyte_read: already there")
    expect(out.match(/Read rule .*: created/g)).toHaveLength(8)
    expect(out).toContain("DONE")
    expect(sim.run(UNDO)).toContain("DONE")
    expect(sim.db.sys_security_acl).toHaveLength(8)
  })

  it("points out an inactive rule without a role and leaves it alone", () => {
    const sim = instance()
    const id = sim.rule("core_company", [], { active: "0" })
    const out = sim.run(SETUP)
    expect(out).toContain("Read rule core_company: NOTE")
    expect(out).toContain("DONE")
    expect(sim.db.sys_security_acl.find((a) => a.sys_id === id)?.active).toBe(
      "0"
    )
  })

  it("leaves somebody's rule that also names its role alone", () => {
    const sim = instance()
    sim.run(SETUP)
    sim.run(UNDO)
    sim.add("sys_user_role", {
      name: "danbyte_read",
      description: "Made by the Danbyte setup script. Do not edit.",
    })
    sim.db.sys_security_acl = sim.db.sys_security_acl.filter(
      (a) => a.name !== "core_company"
    )
    sim.rule("core_company", ["itil", "danbyte_read"])
    expect(sim.run(SETUP)).toContain("on a rule shared with other roles")
    expect(sim.run(UNDO)).toContain("another access rule uses it")
    expect(sim.canRead("itil", ["core_company"], true)).toBe(true)
  })

  it("makes a rule again that somebody deleted", () => {
    const sim = instance()
    sim.run(SETUP)
    const gone = sim.db.sys_security_acl.filter(
      (a) => a.name === "core_company"
    )
    sim.db.sys_security_acl = sim.db.sys_security_acl.filter(
      (a) => a !== gone[1]
    )
    expect(sim.run(SETUP)).toContain("Read rule core_company: created")
    sim.run(UNDO)
    expect(sim.db.sys_security_acl).toHaveLength(8)
  })

  it("strips a role the instance adds to new rules by itself", () => {
    const sim = instance()
    sim.autoRole = "snc_internal"
    expect(sim.run(SETUP)).toContain("DONE")
    expect(sim.canRead("snc_internal", ["core_company"], true)).toBe(false)
  })
})

describe("access of others", () => {
  // Every mix of rules at the exact name, the parent and the wildcard.
  const places = (t: string) => [...levels(t)[0], ...levels(t)[1]]
  it("is never narrowed, under either reading of the docs", () => {
    const kinds: ((s: ServiceNowSim, n: string) => unknown)[] = [
      () => {},
      (s, n) => s.rule(n, ["itil"]),
      (s, n) => s.rule(n, ["itil"], { active: "0" }),
      (s, n) => s.rule(n, ["itil"], { operation: "op-write" }),
      (s, n) => s.rule(n, ["itil"], { decision_type: "deny" }),
    ]
    let checked = 0
    for (const exact of kinds)
      for (const parent of kinds)
        for (const star of kinds) {
          const sim = new ServiceNowSim()
          for (const t of TABLES) {
            const p = places(t)
            for (const i of [0, 3]) exact(sim, p[i])
          }
          for (const n of ["sys_metadata", "sys_metadata.*"]) parent(sim, n)
          for (const n of ["*", "*.*"]) star(sim, n)
          const access = () =>
            TABLES.flatMap(levels).flatMap((names) =>
              [true, false].flatMap((strict) =>
                ["itil", "snc_internal"].map((r) =>
                  sim.canRead(r, names, strict)
                )
              )
            )
          const before = access()
          expect(sim.run(SETUP)).toContain("DONE")
          expect(access()).toEqual(before)
          sim.run(UNDO)
          expect(access()).toEqual(before)
          checked++
        }
    expect(checked).toBe(125)
  })

  it("leaves out a rule that would be the first of its name", () => {
    const sim = new ServiceNowSim()
    sim.rule("*", ["itil"])
    const out = sim.run(SETUP)
    expect(out.match(/LEFT OUT/g)).toHaveLength(8)
    expect(sim.db.sys_security_acl).toHaveLength(1)
  })

  it("takes its rule back when the other one is gone", () => {
    const sim = instance()
    sim.run(SETUP)
    sim.db.sys_security_acl.find((a) => a.name === "core_company")!.active = "0"
    expect(sim.run(SETUP)).toContain("Read rule core_company: REMOVED")
    expect(sim.canRead("itil", levels("core_company")[0], true)).toBe(true)
  })
})

describe("undo script", () => {
  it("removes the rules and the role, and keeps the user", () => {
    const sim = instance()
    const rules = JSON.stringify(sim.db.sys_security_acl)
    const links = JSON.stringify(sim.db.sys_security_acl_role)
    sim.run(SETUP)
    const out = sim.run(UNDO)
    expect(out.match(/Read rule .*: removed/g)).toHaveLength(8)
    expect(out).toContain("User danbyte.sync: kept")
    expect(out.trim().endsWith("DONE")).toBe(true)
    expect(JSON.stringify(sim.db.sys_security_acl)).toBe(rules)
    expect(JSON.stringify(sim.db.sys_security_acl_role)).toBe(links)
    expect(sim.db.sys_user_role.some((x) => x.name === "danbyte_read")).toBe(
      false
    )
    expect(rolesOf(sim, user(sim)!.sys_id)).toEqual(["cmdb_read"])
    expect(sim.db.sys_properties).toMatchObject([{ value: "true" }])
    expect(sim.run(UNDO)).toContain("Nothing to undo")
    expect(sim.run(SETUP)).toContain("DONE")
  })

  it("keeps the role while somebody else's rule uses it", () => {
    const sim = instance()
    sim.run(SETUP)
    sim.rule("incident", ["danbyte_read"])
    expect(sim.run(UNDO)).toContain("another access rule uses it")
    expect(sim.roleId("danbyte_read")).toBeTruthy()
  })

  it("does nothing when not elevated, or with somebody else's role", () => {
    const sim = instance()
    sim.run(SETUP)
    sim.elevated = false
    let before = snapshot(sim)
    expect(sim.run(UNDO)).toContain("Elevate to security_admin")
    expect(snapshot(sim)).toBe(before)
    sim.elevated = true
    sim.db.sys_user_role.find((x) => x.name === "danbyte_read")!.description =
      "edited"
    before = snapshot(sim)
    expect(sim.run(UNDO)).toContain("STOPPED")
    expect(snapshot(sim)).toBe(before)
  })
})
