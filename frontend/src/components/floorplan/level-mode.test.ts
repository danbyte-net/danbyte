// @vitest-environment jsdom
import { afterEach, describe, expect, it } from "vitest"

import { LEVEL_MODE_KEY, readLevelMode, storeLevelMode } from "./level-mode"

afterEach(() => window.localStorage.clear())

describe("the levels a building draws", () => {
  it("is one floor until somebody chooses, and then the last choice", () => {
    expect(readLevelMode()).toBe("only")
    storeLevelMode("upto")
    expect(readLevelMode()).toBe("upto")
    window.localStorage.setItem(LEVEL_MODE_KEY, "something else")
    expect(readLevelMode()).toBe("only")
  })
})
