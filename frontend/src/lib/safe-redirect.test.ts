// @vitest-environment jsdom
import { describe, expect, it } from "vitest"

import {
  isServerPath,
  rememberPlace,
  safeRedirect,
  takePlace,
} from "./safe-redirect"

describe("safeRedirect", () => {
  it("keeps a path on this site", () => {
    expect(safeRedirect("/devices?site=a")).toBe("/devices?site=a")
    expect(safeRedirect("/admin/auth/user/")).toBe("/admin/auth/user/")
  })

  it("refuses anything that leaves the site", () => {
    for (const bad of [
      "https://evil.example/",
      "//evil.example/",
      "/\\evil.example/",
      "javascript:alert(1)",
      "admin/",
    ])
      expect(safeRedirect(bad)).toBe("/")
    expect(safeRedirect(undefined)).toBe("/")
  })
})

describe("isServerPath", () => {
  it("knows the pages Django serves", () => {
    expect(isServerPath("/admin/")).toBe(true)
    expect(isServerPath("/django-rq/")).toBe(true)
    expect(isServerPath("/devices")).toBe(false)
  })
})

describe("rememberPlace", () => {
  it("gives the place back once", () => {
    rememberPlace("/alerts?ack_ids=a,b")
    expect(takePlace()).toBe("/alerts?ack_ids=a,b")
    expect(takePlace()).toBeNull()
  })

  it("forgets an old place, and keeps none on another site", () => {
    rememberPlace("/devices")
    rememberPlace("//evil.example/")
    expect(takePlace()).toBeNull()
  })
})
