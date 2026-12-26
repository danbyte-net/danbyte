// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type * as Api from "@/lib/api"
import type { BlueprintDocument, BlueprintKinds } from "@/lib/api"
import { TooltipProvider } from "@/components/ui/tooltip"
import { BlueprintBuilder } from "./builder"
import { editableInclude, newEntry } from "./builder-model"
import { includeLabel, splitByInclude } from "./include-groups"

// The Builder's Include entry and the review's include groups.

const { apiMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof Api>()),
  api: apiMock,
}))

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
if (!("ResizeObserver" in globalThis)) {
  globalThis.ResizeObserver = ResizeObserverStub
}
Element.prototype.scrollIntoView = () => {}

const KINDS: BlueprintKinds = {
  kinds: {
    rack: { fields: { name: "str" }, required: ["name"], label: "rack" },
  },
  entry_keys: ["ref", "count", "when"],
  parameter_types: ["text", "integer"],
  parameter_keys: { text: [], integer: ["min", "max"] },
  parameter_common: ["type", "label", "help", "required", "default"],
  object_types: {},
  port_kinds: ["interface"],
  max_objects: 500,
  max_parameters: 50,
}

const CLOSET = {
  id: "c1",
  numid: 1,
  name: "Access closet",
  slug: "access-closet",
  version: 4,
  summary_text: "1 rack",
}

beforeEach(() => {
  apiMock.mockReset()
  apiMock.mockImplementation((path: string) => {
    if (path.startsWith("/api/blueprints/?picker=1"))
      return Promise.resolve({
        count: 1,
        next: null,
        previous: null,
        results: [CLOSET],
      })
    if (path === "/api/blueprints/c1/versions/")
      return Promise.resolve([
        { id: "v4", version: 4 },
        { id: "v3", version: 3 },
      ])
    if (path === "/api/blueprints/c1/")
      return Promise.resolve({
        ...CLOSET,
        parameters: [
          {
            name: "closet",
            type: "text",
            label: "Closet name",
            help: "",
            required: true,
            default: null,
          },
          {
            name: "switches",
            type: "integer",
            label: "Switches",
            help: "",
            required: false,
            default: 2,
          },
        ],
      })
    return new Promise(() => {})
  })
})
afterEach(cleanup)

function show(
  doc: BlueprintDocument,
  onChange = vi.fn(),
  site: string | null = null
) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <TooltipProvider>
        <BlueprintBuilder
          doc={doc}
          onChange={onChange}
          kinds={KINDS}
          site={site}
          errors={[
            {
              where: "objects[1] include",
              message: "values.closet: Required.",
            },
          ]}
        />
      </TooltipProvider>
    </QueryClientProvider>
  )
  return onChange
}

describe("Include entry", () => {
  it("shows the included blueprint's settings and fills them in", async () => {
    const onChange = show({
      parameters: { code: { type: "text" } },
      objects: [{ include: { blueprint: "access-closet", as: "closet1" } }],
    })
    expect(screen.getByText("values.closet: Required.")).toBeTruthy()
    const field = await screen.findByLabelText(/^Closet name/)
    expect(await screen.findByText("Current (v4)")).toBeTruthy()
    // An empty number field shows the child's default.
    expect(
      screen.getByLabelText<HTMLInputElement>(/^Switches/).placeholder
    ).toBe("2")
    fireEvent.change(field, { target: { value: "IDF{{ index }}" } })
    expect(onChange).toHaveBeenLastCalledWith({
      parameters: { code: { type: "text" } },
      objects: [
        {
          include: {
            blueprint: "access-closet",
            as: "closet1",
            values: { closet: "IDF{{ index }}" },
          },
        },
      ],
    })
  })

  it("renames the include", async () => {
    const onChange = show({
      parameters: {},
      objects: [{ include: { blueprint: "access-closet", as: "closet1" } }],
    })
    fireEvent.change(screen.getByLabelText(/^As/), {
      target: { value: "idf" },
    })
    expect(onChange).toHaveBeenLastCalledWith({
      parameters: {},
      objects: [{ include: { blueprint: "access-closet", as: "idf" } }],
    })
    await screen.findByText("Current (v4)")
  })

  it("offers only blueprints it may include", async () => {
    show(
      { parameters: {}, objects: [{ include: { blueprint: "", as: "x" } }] },
      vi.fn(),
      null
    )
    await vi.waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith(
        expect.stringMatching(/^\/api\/blueprints\/\?picker=1&global=1/)
      )
    )
    cleanup()
    apiMock.mockClear()
    show(
      { parameters: {}, objects: [{ include: { blueprint: "", as: "x" } }] },
      vi.fn(),
      "s1"
    )
    await vi.waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith(
        expect.stringMatching(/^\/api\/blueprints\/\?picker=1&usable_at=s1/)
      )
    )
    expect(apiMock).not.toHaveBeenCalledWith(expect.stringMatching(/global=1/))
  })

  it("reads only the shapes it can edit", () => {
    expect(
      editableInclude({
        include: { blueprint: "x", as: "a", values: { n: 1 } },
      })
    ).toEqual({ blueprint: "x", as: "a", values: { n: 1 } })
    expect(
      editableInclude({ include: { blueprint: "x", values: { n: [1] } } })
    ).toBeNull()
    expect(editableInclude({ include: { blueprint: "x", odd: 1 } })).toBeNull()
    expect(newEntry("include", [{ include: { as: "part1" } }], KINDS)).toEqual({
      blueprint: "",
      as: "part2",
    })
  })
})

describe("include groups", () => {
  const row = (where: string, include = "") => ({
    kind: "device",
    ref: "",
    where,
    name: where,
    detail: [],
    errors: [],
    id: null,
    object_type: "",
    role: "created" as const,
    notes: [],
    include,
  })
  const g = {
    path: "closet1",
    as: "closet1",
    slug: "access-closet",
    name: "Access closet",
    version: 4,
    depth: 1,
  }

  it("puts own rows first, then each include", () => {
    const out = splitByInclude(
      [row("core"), row("sw1", "closet1"), row("cab")],
      [g]
    )
    expect(out.map(([grp, rows]) => [grp?.path ?? null, rows.length])).toEqual([
      [null, 2],
      ["closet1", 1],
    ])
    expect(includeLabel(g)).toBe("closet1 - Access closet v4")
  })
})
