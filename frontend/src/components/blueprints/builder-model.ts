import type { BlueprintError, BlueprintKinds } from "@/lib/api"

// The builder's view of a blueprint body: plain values from the server's
// parse/, checked against the schema's key lists (GET kinds/). An entry the
// forms can't show is kept as it is and shown read-only.

export type Plain = string | number | boolean | null
export type Spec = Record<string, unknown>

export function isPlain(v: unknown): v is Plain {
  return (
    v === null ||
    typeof v === "string" ||
    typeof v === "number" ||
    typeof v === "boolean"
  )
}

function isMap(v: unknown): v is Spec {
  return typeof v === "object" && v !== null && !Array.isArray(v)
}

/** The sub-keys of the structured field kinds. */
export const SUB_KEYS: Record<string, string[]> = {
  end: ["device", "port", "kind"],
  iface: ["device", "name"],
}

/** `[kind, spec]` of an entry the forms can show, else null. */
export function editableEntry(
  entry: unknown,
  kinds: BlueprintKinds
): [string, Spec] | null {
  if (!isMap(entry)) return null
  const keys = Object.keys(entry)
  if (keys.length !== 1) return null
  const kind = keys[0]
  const def = kinds.kinds[kind] as BlueprintKinds["kinds"][string] | undefined
  const spec = entry[kind]
  if (!def || !isMap(spec)) return null
  for (const [k, v] of Object.entries(spec)) {
    if (kinds.entry_keys.includes(k)) {
      if (!isPlain(v)) return null
      continue
    }
    const ftype = def.fields[k] as string | undefined
    if (ftype === undefined) return null
    const sub = SUB_KEYS[ftype] as string[] | undefined
    if (sub) {
      if (!isMap(v)) return null
      for (const [sk, sv] of Object.entries(v)) {
        if (!sub.includes(sk) || !isPlain(sv)) return null
      }
    } else if (!isPlain(v)) return null
  }
  return [kind, spec]
}

/** The keys an `include` entry takes (the server's INCLUDE_KEYS). */
export const INCLUDE_KEYS = [
  "blueprint",
  "as",
  "version",
  "values",
  "when",
  "count",
]

/** The spec of an `include` entry the Include form can show, else null:
 * known keys, plain values, and `values` a mapping of plain values. */
export function editableInclude(entry: unknown): Spec | null {
  if (!isMap(entry)) return null
  const keys = Object.keys(entry)
  if (keys.length !== 1 || keys[0] !== "include") return null
  const spec = entry.include
  if (!isMap(spec)) return null
  for (const [k, v] of Object.entries(spec)) {
    if (!INCLUDE_KEYS.includes(k)) return null
    if (k === "values") {
      if (!isMap(v) || !Object.values(v).every(isPlain)) return null
    } else if (!isPlain(v)) return null
  }
  return spec
}

/** The include names (`as`) of the entries before `index`. */
export function includeNames(objects: unknown[], index: number): string[] {
  return objects
    .slice(0, index)
    .map((e) => (isMap(e) && isMap(e.include) ? e.include.as : undefined))
    .filter((n): n is string => typeof n === "string" && n !== "")
}

/** Whether a parameter's settings fit the parameter form. */
export function editableParameter(spec: unknown, kinds: BlueprintKinds) {
  if (!isMap(spec)) return false
  const type = spec.type
  if (typeof type !== "string" || !kinds.parameter_types.includes(type))
    return false
  const allowed = new Set([
    ...kinds.parameter_common,
    ...(kinds.parameter_keys[type] ?? []),
  ])
  for (const [k, v] of Object.entries(spec)) {
    if (!allowed.has(k)) return false
    if (k === "choices") {
      if (!Array.isArray(v) || !v.every(isPlain)) return false
    } else if (!isPlain(v)) return false
  }
  return true
}

/** Text typed in a field, back to the value the body holds: whole numbers
 * for number fields, otherwise the text; empty is "not set". */
export function fromText(ftype: string, text: string): Plain | undefined {
  const t = text.trim()
  if (t === "") return undefined
  if ((ftype === "int" || ftype === "num") && /^-?\d+(\.\d+)?$/.test(t))
    return Number(t)
  return text
}

export function toText(v: unknown): string {
  if (v === null || v === undefined) return ""
  return String(v)
}

/** `spec` with `key` set, or removed when `value` is undefined. Key order is
 * kept, so the YAML keeps its order too. */
export function setKey<T extends Spec>(spec: T, key: string, value: unknown) {
  const out: Spec = {}
  let done = false
  for (const [k, v] of Object.entries(spec)) {
    if (k === key) {
      done = true
      if (value !== undefined) out[k] = value
    } else out[k] = v
  }
  if (!done && value !== undefined) out[key] = value
  return out as T
}

/** Rename a key in place. */
export function renameKey(spec: Spec, from: string, to: string): Spec {
  const out: Spec = {}
  for (const [k, v] of Object.entries(spec)) out[k === from ? to : k] = v
  return out
}

/** Refs of earlier entries by kind. A ref with `{{ index }}` and a whole
 * number `count` is listed once per copy (sw1, sw2, …). */
export function refsBefore(
  objects: unknown[],
  index: number
): Record<string, string[] | undefined> {
  const out: Record<string, string[] | undefined> = {}
  objects.slice(0, index).forEach((entry) => {
    if (!isMap(entry)) return
    const [kind] = Object.keys(entry)
    const spec = entry[kind]
    if (!isMap(spec) || typeof spec.ref !== "string" || !spec.ref) return
    const list = (out[kind] ??= [])
    const count = spec.count
    if (
      typeof count === "number" &&
      count > 0 &&
      count <= 128 &&
      /\{\{\s*index(:0\d)?\s*\}\}/.test(spec.ref)
    ) {
      for (let n = 1; n <= count; n++) {
        list.push(
          spec.ref.replace(
            /\{\{\s*index(?::0(\d))?\s*\}\}/g,
            (_m, pad?: string) =>
              pad ? String(n).padStart(Number(pad), "0") : String(n)
          )
        )
      }
    } else list.push(spec.ref)
  })
  return out
}

/** The server check's errors by where they point: `objects[3] …` → entry
 * 2, `parameters.code` → that parameter, anything else → the body. */
export function errorsByPlace(errors: BlueprintError[]) {
  const objects: Record<number, string[] | undefined> = {}
  const parameters: Record<string, string[] | undefined> = {}
  const body: string[] = []
  for (const e of errors) {
    const o = /^objects\[(\d+)\](.*)$/.exec(e.where)
    const p = /^parameters\.([a-z0-9_]+)/i.exec(e.where)
    if (o) {
      const rest = o[2].replace(/^\s*[a-z_]+\s*/i, "").trim()
      ;(objects[Number(o[1]) - 1] ??= []).push(
        rest ? `${rest}: ${e.message}` : e.message
      )
    } else if (p) (parameters[p[1]] ??= []).push(e.message)
    else body.push(e.where === "body" ? e.message : `${e.where}: ${e.message}`)
  }
  return { objects, parameters, body }
}

/** What a new entry of `kind` starts with, wired to the entries before it. */
export function newEntry(
  kind: string,
  objects: unknown[],
  kinds: BlueprintKinds
): Spec {
  const refs = refsBefore(objects, objects.length)
  const taken = new Set(Object.values(refs).flatMap((v) => v ?? []))
  const next = (base: string) => {
    let n = 1
    while (taken.has(`${base}${n}`)) n++
    return `${base}${n}`
  }
  const last = (k: string) => refs[k]?.at(-1)
  const clean = (s: Spec) =>
    Object.fromEntries(Object.entries(s).filter(([, v]) => v !== undefined))
  switch (kind) {
    case "rack":
      return clean({
        ref: next("r"),
        name: "{{ site.short_name }}-R1",
        u_height: 42,
      })
    case "device":
      return clean({
        ref: next("dev"),
        name: "{{ site.short_name }}-SW01",
        device_type: "",
        role: "",
        rack: last("rack"),
        face: last("rack") ? "front" : undefined,
      })
    case "interface":
      return clean({ device: last("device"), name: "", type: "virtual" })
    case "cable": {
      const devs: (string | undefined)[] = refs.device ?? []
      return clean({
        a: { device: devs[0] ?? "", port: "" },
        b: { device: devs[1] ?? devs[0] ?? "", port: "" },
        type: "cat6",
      })
    }
    case "vlan":
      return { ref: next("vlan"), vid: 10, name: "" }
    case "prefix":
      return clean({ ref: next("net"), prefix: "", vlan: last("vlan") })
    case "ip":
      return clean({ address: "", prefix: last("prefix") })
    case "floor_plan":
      return { ref: next("plan"), name: "", grid_width: 24, grid_height: 16 }
    case "tile":
      return {
        floor_plan: last("floor_plan") ?? "",
        rack: last("rack") ?? "",
        x: 1,
        y: 1,
      }
    case "tray":
      return {
        floor_plan: last("floor_plan") ?? "",
        name: "",
        points: "1,1; 10,1",
      }
    case "include": {
      const names = new Set(includeNames(objects, objects.length))
      let n = 1
      while (names.has(`part${n}`)) n++
      return { blueprint: "", as: `part${n}` }
    }
    default: {
      // A kind the builder has no defaults for: its required fields, empty.
      const def = kinds.kinds[kind] as
        BlueprintKinds["kinds"][string] | undefined
      const req = def?.required ?? []
      return Object.fromEntries(req.map((k) => [k, ""]))
    }
  }
}
