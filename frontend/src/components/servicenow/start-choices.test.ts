import { describe, expect, it } from "vitest"

import type { ServiceNowFields, ServiceNowImportSetup } from "@/lib/api"
import { startChoices } from "./import-setup-dialog"

type Saved = ServiceNowImportSetup["columns"][number]
type Offered = ServiceNowFields["columns"][number]

const saved = (over: Partial<Saved> = {}) =>
  ({
    column: "managed_by",
    custom_field: null,
    new_choices: [],
    ...over,
  }) as Saved
const offered = (over: Partial<Offered> = {}) =>
  ({
    name: "managed_by",
    guess: "select",
    choices: [],
    samples: ["Ann", "Bo"],
    ...over,
  }) as Offered

describe("startChoices", () => {
  it("starts a new choice field with nothing offered from the samples", () => {
    expect(startChoices(saved(), offered())).toEqual(["Ann", "Bo"])
  })
  it("keeps what the instance offers", () => {
    expect(startChoices(saved(), offered({ choices: ["Prod"] }))).toEqual([
      "Prod",
    ])
  })
  it("leaves a text column without choices", () => {
    expect(startChoices(saved(), offered({ guess: "text" }))).toEqual([])
  })
})
