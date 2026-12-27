import { describe, expect, it } from "vitest"

import { currentUrl } from "./moved-pages"

describe("currentUrl", () => {
  it.each([
    ["/monitoring/problems", "/problems"],
    ["/monitoring/problems?tab=mine&report=r1", "/problems?tab=mine&report=r1"],
    ["/monitoring/problems/p1", "/problems/p1"],
    ["/monitoring/on-call/t1?tab=mails", "/on-call/t1?tab=mails"],
    ["/monitoring", "/monitoring"],
    ["/monitoring/problemsolver", "/monitoring/problemsolver"],
    [
      "https://x.example/monitoring/problems",
      "https://x.example/monitoring/problems",
    ],
  ])("%s is %s", (saved, now) => {
    expect(currentUrl(saved)).toBe(now)
  })
})
