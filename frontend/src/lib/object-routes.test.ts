import { describe, expect, it } from "vitest"

import {
  changeLogRoute,
  objectDetailRoute,
  objectForPath,
} from "./object-routes"

const ID = "6f1b8a52-2c1d-4c4e-9a43-1f0e2d3c4b5a"

describe("objectForPath", () => {
  it("names a status page by the model's label, not the old one (#553)", () => {
    expect(objectForPath(`/statuses/${ID}`)).toEqual({
      objectType: "api.status",
      id: ID,
    })
    // Old change-log rows still link.
    expect(objectDetailRoute("api.ipstatus")).toBe("/statuses/$id")
  })

  it("inverts the route table", () => {
    expect(objectForPath(`/devices/${ID}`)).toEqual({
      objectType: "api.device",
      id: ID,
    })
    expect(objectForPath("/devices")).toBeNull()
  })
})

describe("changeLogRoute", () => {
  it("opens the form of an object without a page", () => {
    expect(changeLogRoute("auth.user")).toBe("/users/$id/edit")
    expect(changeLogRoute("api.device")).toBe("/devices/$id")
    // Revoked or not, a token has nowhere to go.
    expect(changeLogRoute("auth_api.apitoken")).toBeUndefined()
  })
})
