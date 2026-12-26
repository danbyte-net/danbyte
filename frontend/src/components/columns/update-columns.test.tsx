import { describe, expect, it } from "vitest"

import {
  buildHostUpdateColumns,
  updateKey,
  updateKind,
  updateName,
} from "./update-columns"

const ids = (kinds: boolean) =>
  buildHostUpdateColumns({ source: "registry", kinds }).map((c) => c.id)

describe("the columns of an update", () => {
  it("leaves the kind out when no update has one", () => {
    expect(ids(true)).toContain("kind")
    expect(ids(false)).toEqual(["update", "build", "installed_on", "source"])
  })
  it("names an update", () => {
    expect(updateName({ kb: "KB5044281" })).toBe("KB5044281")
    expect(updateName({ kb: "" })).toBe("Cumulative update")
    expect(updateKind("Security Update")).toBe("Security update")
  })
})

describe("a search that names one update", () => {
  it("takes a KB or a build", () => {
    expect(updateKey(" kb5044281 ")).toBe("KB5044281")
    expect(updateKey("5044281")).toBe("KB5044281")
    expect(updateKey("26100.2033")).toBe("26100.2033")
    for (const no of ["", "KB", "KB12", "defender", "26100"])
      expect(updateKey(no)).toBeNull()
  })
})
