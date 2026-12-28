import { describe, expect, it } from "vitest"

import type { Document } from "@/lib/api"
import { affectedCount } from "@/components/feed-affected-panel"
import type { Affected } from "@/components/feed-affected-panel"
import { currentDocuments } from "@/components/object-documents"
import { workCount } from "@/components/people/work-tab"

describe("the counts of tabs that hold more than one list", () => {
  it("adds the feeds, racks and devices of an Affected tab", () => {
    const ref = { id: "x", name: "x", level: "outage" }
    const data: Pick<Affected, "feeds" | "racks" | "devices"> = {
      feeds: [{ id: "f", name: "f", type: "primary", rack: null }],
      racks: [ref, ref],
      devices: [{ ...ref, rack: null }],
    }
    expect(affectedCount(data)).toBe(4)
    expect(affectedCount(undefined)).toBeUndefined()
  })

  it("leaves out the documents that a newer one replaces", () => {
    const doc = (id: string, supersedes: string | null) =>
      ({ id, supersedes }) as Document
    expect(
      currentDocuments([doc("1", null), doc("2", "1"), doc("3", null)]).map(
        (d) => d.id
      )
    ).toEqual(["2", "3"])
  })

  it("adds a person's open work to the blueprints they deployed", () => {
    const work = {
      task: { count: 3, late: 1 },
      delivery: { count: 1, late: 0 },
    }
    expect(workCount(work, 2)).toBe(6)
    expect(workCount({}, 0)).toBe(0)
    expect(workCount(work, undefined)).toBeUndefined()
  })
})
