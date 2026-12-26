import { readdirSync } from "node:fs"
import { join } from "node:path"
import { describe, expect, it } from "vitest"

import { pageObject } from "@/lib/object-routes"

describe("pageObject", () => {
  it("knows detail and edit pages, whatever the id looks like", () => {
    expect(pageObject("/devices/abc/edit")).toEqual({
      objectType: "api.device",
      id: "abc",
      editing: true,
    })
    expect(pageObject("/tags/7")).toMatchObject({
      objectType: "core.tag",
      id: "7",
      editing: false,
    })
    expect(pageObject("/monitoring/sla/x/edit")?.objectType).toBe(
      "monitoring.slaagreement"
    )
    expect(pageObject("/statuses/x")?.objectType).toBe("api.status")
    expect(pageObject("/devices/new")).toBeNull()
    expect(pageObject("/devices")).toBeNull()
  })

  it("covers every edit page, so all of them announce who is editing", () => {
    const routes = readdirSync(join(__dirname, "../routes")).filter((f) =>
      /^[a-z].*\$id_\.edit\.tsx$/.test(f)
    )
    expect(routes.length).toBeGreaterThan(100)
    const unknown = routes.filter((f) => {
      const path = f
        .replace(".tsx", "")
        .replace(/_(?=\.)/g, "")
        .replace(/\./g, "/")
        .replace("$id", "some-id")
      return !pageObject(`/${path}`)?.editing
    })
    expect(unknown).toEqual([])
  })
})
