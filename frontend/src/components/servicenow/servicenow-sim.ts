/**
 * A small stand-in for ServiceNow's server-side script API, enough to run the
 * generated setup and undo scripts in tests. It is a simulation: it only knows
 * what the docs say about GlideRecord and access rules.
 */
type Row = Record<string, string>

export class ServiceNowSim {
  db: Record<string, Row[]> = {
    sys_user: [],
    sys_user_role: [],
    sys_user_has_role: [],
    sys_properties: [],
    sys_security_acl: [],
    sys_security_acl_role: [],
    core_company: [],
    sys_dictionary: [],
    sys_db_object: [],
    sys_glide_object: [],
  }
  fields = ["identity_type", "web_service_access_only", "decision_type"]
  elevated = true
  /** Tables whose inserts ServiceNow refuses. */
  refuse = new Set<string>()
  /** Roles the instance adds to every new access rule by itself. */
  autoRole = ""
  /** ServiceNow rewrites a rule's description whenever its roles change. */
  describesRules = true
  private n = 0

  constructor() {
    for (const name of ["admin", "cmdb_read", "itil", "snc_internal"])
      this.add("sys_user_role", { name })
  }

  add(table: string, row: Row): string {
    const sys_id = String(++this.n).padStart(32, "0")
    this.db[table].push({ sys_id, ...row })
    return sys_id
  }

  private describe(acl: string | undefined) {
    const rule = this.db.sys_security_acl.find((a) => a.sys_id === acl)
    if (rule && this.describesRules)
      rule.description = `Allow read for records in ${rule.name}`
  }

  roleId(name: string) {
    return this.db.sys_user_role.find((r) => r.name === name)!.sys_id
  }

  /** An access rule that was there before Danbyte. */
  rule(name: string, roles: string[], extra: Row = {}) {
    const acl = this.add("sys_security_acl", {
      name,
      operation: "op-read",
      type: "ty-record",
      active: "1",
      decision_type: "allow",
      ...extra,
    })
    for (const r of roles)
      this.add("sys_security_acl_role", {
        sys_security_acl: acl,
        sys_user_role: this.roleId(r),
      })
    return acl
  }

  /**
   * May somebody with this role read? `strict`: the most specific name that
   * has a rule decides alone. Otherwise a failed name falls through to the
   * next one. ServiceNow's own pages support both readings.
   */
  canRead(role: string, names: string[], strict: boolean): boolean {
    let any = false
    for (const name of names) {
      const rules = this.db.sys_security_acl.filter(
        (a) =>
          a.name === name &&
          a.active === "1" &&
          a.operation === "op-read" &&
          a.decision_type !== "deny"
      )
      if (!rules.length) continue
      any = true
      const passes = rules.some((a) =>
        this.db.sys_security_acl_role.some(
          (l) =>
            l.sys_security_acl === a.sys_id &&
            this.db.sys_user_role.find((r) => r.sys_id === l.sys_user_role)
              ?.name === role
        )
      )
      if (passes) return true
      if (strict) return false
    }
    return !any
  }

  run(script: string): string {
    const printed: string[] = []
    const gs = {
      print: (s: string) => printed.push(s),
      hasRole: (r: string) => (r === "security_admin" ? this.elevated : true),
    }
    new Function("gs", "GlideRecord", script)(gs, this.glideRecord())
    return printed.join("\n")
  }

  private glideRecord() {
    const sim = this
    const DISPLAY: Record<string, string> = {
      "op-read": "read",
      "op-write": "write",
      "ty-record": "record",
    }
    return class {
      row: Row | null = null
      private query_: Row = {}
      private found: Row[] = []
      constructor(public table: string) {}
      isValid() {
        return this.table in sim.db
      }
      canCreate() {
        return this.table !== "sys_security_acl" || sim.elevated
      }
      isValidField(f: string) {
        return (
          ![
            "identity_type",
            "web_service_access_only",
            "decision_type",
          ].includes(f) || sim.fields.includes(f)
        )
      }
      isValidRecord() {
        return !!this.row?.sys_id
      }
      get(f: string, v: string) {
        const hit = sim.db[this.table].find((r) => r[f] === v)
        this.row = hit ? { ...hit } : null
        return !!hit
      }
      initialize() {
        this.row = this.table === "sys_security_acl" ? { active: "1" } : {}
      }
      setValue(f: string, v: unknown) {
        this.row![f] = typeof v === "boolean" ? (v ? "1" : "0") : String(v)
      }
      /** Holds the label as given; only a save turns it into the stored value. */
      setDisplayValue(f: string, v: string) {
        this.row![f] = v
      }
      private store() {
        const kind = this.row!.identity_type
        if (kind) this.row!.identity_type = kind.toLowerCase()
      }
      getValue(f: string) {
        return this.row?.[f] || null
      }
      getDisplayValue(f: string) {
        const v = this.row?.[f] ?? ""
        if (f === "role")
          return sim.db.sys_user_role.find((r) => r.sys_id === v)?.name ?? ""
        return DISPLAY[v] ?? v
      }
      getUniqueValue() {
        return this.row!.sys_id
      }
      insert() {
        if (sim.refuse.has(this.table)) return null
        this.store()
        const id = sim.add(this.table, this.row!)
        this.row!.sys_id = id
        if (this.table === "sys_security_acl_role")
          sim.describe(this.row!.sys_security_acl)
        if (this.table === "sys_security_acl" && sim.autoRole)
          sim.add("sys_security_acl_role", {
            sys_security_acl: id,
            sys_user_role: sim.roleId(sim.autoRole),
          })
        return id
      }
      update() {
        const at = sim.db[this.table].findIndex(
          (r) => r.sys_id === this.row!.sys_id
        )
        if (at < 0) return null
        this.store()
        sim.db[this.table][at] = { ...this.row! }
        return this.row!.sys_id
      }
      deleteRecord() {
        const id = this.row!.sys_id
        sim.db[this.table] = sim.db[this.table].filter((r) => r.sys_id !== id)
        if (this.table === "sys_security_acl_role")
          sim.describe(this.row!.sys_security_acl)
        // Rows that only link to it go with it.
        for (const t of ["sys_user_has_role", "sys_security_acl_role"])
          sim.db[t] = sim.db[t].filter(
            (r) =>
              !Object.entries(r).some(([k, v]) => k !== "sys_id" && v === id)
          )
        return true
      }
      addQuery(f: string, v: string) {
        this.query_[f] = v
      }
      query() {
        this.found = sim.db[this.table].filter((r) =>
          Object.entries(this.query_).every(([k, v]) => r[k] === v)
        )
      }
      next() {
        const hit = this.found.shift()
        this.row = hit ? { ...hit } : null
        return !!hit
      }
    }
  }
}
