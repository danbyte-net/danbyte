// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"

import type { BlueprintDocument, BlueprintKinds } from "@/lib/api"
import { TooltipProvider } from "@/components/ui/tooltip"
import { BlueprintBuilder } from "./builder"

// The Builder (#542): the schema's fields as forms, server errors on their
// entry, and what it can't show kept read-only and unchanged.

const KINDS: BlueprintKinds = {
  kinds: {
    rack: {
      fields: { name: "str", u_height: "int" },
      required: ["name"],
      label: "rack",
    },
  },
  entry_keys: ["ref", "count", "when"],
  parameter_types: ["text", "integer"],
  parameter_keys: { text: ["pattern"], integer: ["min", "max"] },
  parameter_common: ["type", "label", "help", "required", "default"],
  object_types: {},
  port_kinds: ["interface"],
  max_objects: 500,
  max_parameters: 50,
}

function show(doc: BlueprintDocument, onChange = vi.fn()) {
  render(
    <TooltipProvider>
      <BlueprintBuilder
        doc={doc}
        onChange={onChange}
        kinds={KINDS}
        errors={[{ where: "objects[1] rack", message: "name is required." }]}
      />
    </TooltipProvider>
  )
  return onChange
}

afterEach(cleanup)

describe("BlueprintBuilder", () => {
  it("edits a field and keeps the rest of the entry", () => {
    const onChange = show({
      parameters: {},
      objects: [{ rack: { ref: "r1", name: "", u_height: 42 } }],
    })
    expect(screen.getByText("name is required.")).toBeTruthy()
    fireEvent.change(screen.getByLabelText(/^Name/), {
      target: { value: "{{ site.short_name }}-R1" },
    })
    expect(onChange).toHaveBeenCalledWith({
      parameters: {},
      objects: [
        { rack: { ref: "r1", name: "{{ site.short_name }}-R1", u_height: 42 } },
      ],
    })
  })

  it("shows what it can't edit read-only", () => {
    show({ parameters: {}, objects: [{ gizmo: { colour: "red" } }] })
    expect(screen.getByText("Edit in YAML")).toBeTruthy()
    expect(screen.getByText('{"gizmo":{"colour":"red"}}')).toBeTruthy()
  })
})
