// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest"

import { setVersion, versionOf } from "@/lib/api"
import type { EditConflictBody, EditConflictField } from "@/lib/api"
import {
  authorName,
  patchVersioned,
  pendingConflict,
  planMerge,
  SaveStopped,
  setObjectReloader,
  settleConflict,
  withChoices,
} from "@/lib/edit-conflict"
import { workIn } from "@/lib/change-set"
import { shareStructure } from "@/lib/query-versions"

const anna = { id: 2, name: "Anna Holm", you: false }
const field = (f: Partial<EditConflictField>): EditConflictField => ({
  field: "description",
  label: "Description",
  changed: "theirs",
  sent: true,
  automatic: false,
  changed_by: anna,
  ...f,
})
const conflict = (
  fields: EditConflictField[],
  over: Partial<EditConflictBody> = {}
): EditConflictBody => ({
  detail: "x",
  code: "edit_conflict",
  changed_by: anna,
  changed_at: "2026-12-22T12:00:00Z",
  comparable: true,
  version: '"v2"',
  fields,
  current: { id: "d1" },
  ...over,
})
const serial = field({ field: "serial", label: "Serial", changed: "yours" })

describe("planMerge", () => {
  it("keeps their other field by leaving it out", () => {
    const p = planMerge(
      { serial: "S2", description: "old", name: "x" },
      conflict([field({}), serial])
    )
    expect(p.payload).toEqual({ serial: "S2", name: "x" })
    expect(p.ask).toBe(true)
    expect(p.clashes).toEqual([])
  })

  it("asks nothing when only a machine changed something", () => {
    const p = planMerge(
      { serial: "S2", dns_name: "old", speed: "mine" },
      conflict([
        field({ field: "dns_name", automatic: true }),
        field({ field: "speed", changed: "both", automatic: true }),
        serial,
      ])
    )
    expect(p.payload).toEqual({ serial: "S2", speed: "mine" })
    expect(p.ask).toBe(false)
  })

  it("asks nothing when their field isn't in this form", () => {
    const p = planMerge(
      { serial: "S2" },
      conflict([field({ sent: false }), serial])
    )
    expect(p.ask).toBe(false)
  })

  it("asks nothing when this form changed nothing", () => {
    const p = planMerge({ description: "old" }, conflict([field({})]))
    expect(p).toMatchObject({ payload: {}, ask: false })
  })

  it("puts both people's tags in one save", () => {
    const p = planMerge(
      { tag_ids: [1, 3] },
      conflict([
        field({ field: "tag_ids", changed: "both", merged: [1, 2, 3] }),
      ])
    )
    expect(p.payload).toEqual({ tag_ids: [1, 2, 3] })
    expect(p.clashes).toEqual([])
    expect(p.ask).toBe(true)
  })

  it("lets a clash go either way", () => {
    const p = planMerge(
      { serial: "ben", custom_fields: { owner: "sec" } },
      conflict([
        field({
          field: "serial",
          label: "Serial",
          changed: "both",
          yours: "ben",
          theirs: "anna",
        }),
        field({
          field: "custom_fields",
          label: "Custom fields",
          changed: "both",
          merged: { owner: "sec", zone: "z2" },
          items: [
            {
              key: "owner",
              label: "Owner",
              yours: "sec",
              theirs: "net",
              theirs_value: "net",
            },
          ],
        }),
      ])
    )
    expect(p.clashes.map((c) => c.label)).toEqual(["Serial", "Owner"])
    expect(withChoices(p, new Set())).toEqual({
      serial: "ben",
      custom_fields: { owner: "sec", zone: "z2" },
    })
    expect(withChoices(p, new Set(["serial", "custom_fields.owner"]))).toEqual({
      custom_fields: { owner: "net", zone: "z2" },
    })
  })
})

describe("authorName", () => {
  it("never names a person the reader may not see", () => {
    expect(authorName(anna)).toBe("Anna Holm")
    expect(authorName({ ...anna, you: true })).toBe("You")
    expect(authorName({ hidden: true })).toBe("Another user")
    expect(authorName(null)).toBe("Someone")
  })
})

describe("patchVersioned", () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    setObjectReloader(null)
    workIn(null)
  })

  type Sent = { ifMatch: string | null; body: unknown }
  function server(answers: { status: number; body: unknown; etag?: string }[]) {
    const sent: Sent[] = []
    vi.stubGlobal(
      "fetch",
      vi.fn(async (_url: string, init: RequestInit) => {
        sent.push({
          ifMatch: new Headers(init.headers).get("If-Match"),
          body: JSON.parse(init.body as string),
        })
        const a = answers.shift()!
        return new Response(JSON.stringify(a.body), {
          status: a.status,
          headers: a.etag ? { ETag: a.etag } : {},
        })
      })
    )
    return sent
  }
  const opened = () => {
    const o = { id: "d1" }
    setVersion(o, 'W/"v1"')
    return o
  }
  const tick = () => new Promise((r) => setTimeout(r))

  it("sends the version the form was filled from, and goes on from its own save", async () => {
    const base = opened()
    const sent = server([
      { status: 200, body: { id: "d1" }, etag: '"v2"' },
      { status: 200, body: { id: "d1" }, etag: '"v3"' },
    ])
    await patchVersioned("/x/", { a: 1 }, base)
    await patchVersioned("/x/", { a: 2 }, base)
    expect(sent.map((s) => s.ifMatch)).toEqual(['"v1"', '"v2"'])
  })

  it("asks for no version while saving into a change set", async () => {
    const base = opened()
    const sent = server([
      {
        status: 202,
        body: {
          id: "d1",
          change_set: { id: "c", name: "C", change: "1", new: {} },
        },
      },
      { status: 200, body: { id: "d1" }, etag: '"v2"' },
    ])
    workIn({ id: "c", name: "C" })
    await patchVersioned("/x/", { a: 1 }, base)
    workIn(null)
    // Nothing live was written: the form's version still holds.
    await patchVersioned("/x/", { a: 1 }, base)
    expect(sent.map((s) => s.ifMatch)).toEqual([null, '"v1"'])
  })

  it("sends no version for a row that has none", async () => {
    const sent = server([{ status: 200, body: {} }])
    await patchVersioned("/x/", { a: 1 }, { id: "row" })
    expect(sent[0].ifMatch).toBeNull()
  })

  it("keeps a machine's change without asking", async () => {
    const sent = server([
      {
        status: 412,
        body: conflict([field({ field: "dns_name", automatic: true }), serial]),
      },
      { status: 200, body: { id: "d1" }, etag: '"v3"' },
    ])
    await patchVersioned("/x/", { serial: "S2", dns_name: "old" }, opened())
    expect(pendingConflict()).toBeNull()
    expect(sent[1]).toEqual({ ifMatch: '"v2"', body: { serial: "S2" } })
  })

  it("saves both after Keep both, and asks again if it changed again", async () => {
    const base = opened()
    const sent = server([
      { status: 412, body: conflict([field({}), serial]) },
      {
        status: 412,
        body: conflict(
          [
            field({
              field: "serial",
              label: "Serial",
              changed: "both",
              yours: "S2",
              theirs: "S3",
            }),
          ],
          { version: '"v3"' }
        ),
      },
      { status: 200, body: { id: "d1" }, etag: '"v4"' },
    ])
    const done = patchVersioned(
      "/x/",
      { serial: "S2", description: "old" },
      base
    )
    await tick()
    settleConflict({ do: "save", payload: pendingConflict()!.plan.payload })
    await tick()
    expect(pendingConflict()!.plan.clashes).toHaveLength(1)
    settleConflict({ do: "save", payload: pendingConflict()!.plan.payload })
    await done
    expect(sent.map((s) => s.ifMatch)).toEqual(['"v1"', '"v2"', '"v3"'])
    expect(sent[2].body).toEqual({ serial: "S2" })
    // The form still shows the old description: its next save must ask.
    expect(versionOf(base)).toBe('"v1"')
  })

  it("stops quietly on cancel, and reloads on request", async () => {
    const reload = vi.fn()
    setObjectReloader(reload)
    for (const answer of ["cancel", "reload"] as const) {
      const sent = server([
        { status: 412, body: conflict([field({}), serial]) },
      ])
      const done = patchVersioned(
        "/x/",
        { serial: "S2", description: "" },
        opened()
      )
      const failed = expect(done).rejects.toBeInstanceOf(SaveStopped)
      await tick()
      settleConflict({ do: answer })
      await failed
      expect(sent).toHaveLength(1)
    }
    expect(reload).toHaveBeenCalledExactlyOnceWith("d1")
  })
})

describe("shareStructure", () => {
  it("keeps the newest version with the shared object", () => {
    const a = { id: "1", tags: [{ id: 1 }], name: "a" }
    const b = { id: "1", tags: [{ id: 1 }], name: "b" }
    setVersion(a, '"1"')
    setVersion(b, '"2"')
    const out = shareStructure(a, b) as typeof a
    expect(out.tags).toBe(a.tags)
    expect(versionOf(out)).toBe('"2"')
    expect(versionOf(a)).toBe('"1"')
  })
})
