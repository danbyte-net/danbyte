import { describe, expect, it } from "vitest"

import type { BlueprintKinds } from "@/lib/api"
import {
  editableEntry,
  editableParameter,
  errorsByPlace,
  fromText,
  newEntry,
  refsBefore,
  renameKey,
  setKey,
} from "./builder-model"
import { readHeader } from "./import-dialog"

const KINDS: BlueprintKinds = {
  kinds: {
    rack: {
      fields: { name: "str", u_height: "int", role: "catalog:rackrole" },
      required: ["name"],
      label: "rack",
    },
    device: {
      fields: {
        name: "str",
        rack: "ref:rack",
        device_type: "catalog:devicetype",
      },
      required: ["name", "device_type"],
      label: "device",
    },
    cable: {
      fields: { a: "end", b: "end", type: "str" },
      required: ["a", "b"],
      label: "cable",
    },
  },
  entry_keys: ["ref", "count", "when"],
  parameter_types: ["text", "integer", "choice", "object"],
  parameter_keys: {
    text: ["pattern"],
    integer: ["min", "max"],
    choice: ["choices"],
    object: ["object"],
  },
  parameter_common: ["type", "label", "help", "required", "default"],
  object_types: { devicetype: "Device type" },
  port_kinds: ["interface", "front_port"],
  max_objects: 500,
  max_parameters: 50,
}

describe("editableEntry", () => {
  it("shows entries whose keys the schema knows", () => {
    expect(
      editableEntry({ rack: { ref: "r1", name: "x", u_height: 42 } }, KINDS)
    ).toEqual(["rack", { ref: "r1", name: "x", u_height: 42 }])
    expect(
      editableEntry(
        {
          cable: {
            a: { device: "s", port: "p" },
            b: { device: "t", port: "q" },
          },
        },
        KINDS
      )?.[0]
    ).toBe("cable")
  })

  it("keeps anything else read-only", () => {
    expect(editableEntry({ gizmo: {} }, KINDS)).toBeNull()
    expect(
      editableEntry({ rack: { name: "x", colour: "red" } }, KINDS)
    ).toBeNull()
    expect(editableEntry({ rack: { name: ["a"] } }, KINDS)).toBeNull()
    expect(
      editableEntry({ cable: { a: { device: "s", port: "p", x: 1 } } }, KINDS)
    ).toBeNull()
    expect(editableEntry({ rack: {}, device: {} }, KINDS)).toBeNull()
  })
})

describe("editableParameter", () => {
  it("checks the type's own keys", () => {
    expect(editableParameter({ type: "text", pattern: "^a$" }, KINDS)).toBe(
      true
    )
    expect(editableParameter({ type: "text", min: 1 }, KINDS)).toBe(false)
    expect(editableParameter({ type: "choice", choices: ["a"] }, KINDS)).toBe(
      true
    )
    expect(editableParameter({ type: "wat" }, KINDS)).toBe(false)
  })
})

describe("values", () => {
  it("turns typed text back into body values", () => {
    expect(fromText("int", "42")).toBe(42)
    expect(fromText("int", "{{ index }}")).toBe("{{ index }}")
    expect(fromText("str", "  ")).toBeUndefined()
    expect(fromText("str", "007")).toBe("007")
  })

  it("keeps key order when setting and renaming", () => {
    expect(Object.keys(setKey({ a: 1, b: 2 }, "a", 3))).toEqual(["a", "b"])
    expect(setKey({ a: 1, b: 2 }, "a", undefined)).toEqual({ b: 2 })
    expect(Object.keys(renameKey({ a: 1, b: 2 }, "a", "z"))).toEqual(["z", "b"])
  })
})

describe("refsBefore", () => {
  it("expands counted refs", () => {
    const objects = [
      { rack: { ref: "r1", name: "x" } },
      { device: { ref: "sw{{ index:02 }}", count: 3, name: "x" } },
      { device: { ref: "late", name: "y" } },
    ]
    expect(refsBefore(objects, 2)).toEqual({
      rack: ["r1"],
      device: ["sw01", "sw02", "sw03"],
    })
  })
})

describe("errorsByPlace", () => {
  it("puts server errors on their entry", () => {
    const placed = errorsByPlace([
      { where: "objects[2] device #1", message: "name is required." },
      { where: "parameters.code", message: "Bad." },
      { where: "body", message: "Line 3: oops." },
    ])
    expect(placed.objects[1]).toEqual(["#1: name is required."])
    expect(placed.parameters.code).toEqual(["Bad."])
    expect(placed.body).toEqual(["Line 3: oops."])
  })
})

describe("newEntry", () => {
  it("wires a new entry to the ones before it", () => {
    const objects = [{ rack: { ref: "r1", name: "x" } }]
    expect(newEntry("device", objects, KINDS)).toMatchObject({
      ref: "dev1",
      rack: "r1",
      face: "front",
    })
    expect(newEntry("rack", objects, KINDS).ref).toBe("r2")
  })
})

describe("readHeader", () => {
  it("reads the export's header", () => {
    expect(
      readHeader(
        "# Danbyte blueprint\n# name: Branch\n# version: 2\n# description: One\n#   two\n\nobjects: []\n"
      )
    ).toEqual({ name: "Branch", description: "One\ntwo" })
    expect(readHeader("objects: []\n")).toEqual({ name: "", description: "" })
  })
})
