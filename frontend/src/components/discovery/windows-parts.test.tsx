// @vitest-environment jsdom
import { cleanup, render } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"

import type { HostOsFact, HostUpdatesState, WindowsPart } from "@/lib/api"
import { WindowsParts } from "./windows-parts"

vi.mock("@tanstack/react-router", () => ({
  Link: ({ children }: { children: React.ReactNode }) => <a>{children}</a>,
}))
vi.mock("@/lib/url-filters", () => ({ useListSearch: () => ({}) }))

const updates = (
  state: HostUpdatesState["state"],
  count = 0,
  read_at: string | null = state === "read" ? "2026-12-13T08:00:00Z" : null
): HostOsFact["updates"] => ({
  state,
  source: "",
  error: "",
  read_at,
  last_updated_on: null,
  count,
})

const part = (
  state: WindowsPart["state"],
  source: WindowsPart["source"] = "",
  error = ""
): WindowsPart => ({ state, source, error })

function said(over: Partial<HostOsFact>): string {
  cleanup()
  const os = {
    features: [],
    architecture: "x64",
    windows_parts: {},
    ...over,
  } as unknown as HostOsFact
  return render(<WindowsParts os={os} />).container.textContent
}
afterEach(() => cleanup())

describe("what was read of a Windows host", () => {
  it("never says none for updates it may not read", () => {
    expect(said({ updates: updates("refused") })).toBe(
      "Updates: the account may not read them"
    )
    expect(said({ updates: updates("failed") })).toBe(
      "Updates: could not be read"
    )
    expect(said({ updates: updates("unknown") })).toBe("Updates: not known")
    expect(said({ updates: updates("read") })).toBe("0 updates")
    expect(said({ updates: updates("read", 1) })).toBe("1 update")
    // Refused today, known from an earlier read.
    expect(
      said({ updates: updates("refused", 4, "2026-12-01T08:00:00Z") })
    ).toBe("4 updates")
  })

  it("names the other parts only when something is missing", () => {
    const ok = { hotfixes: part("read", "cim") }
    const none = updates("read")
    expect(
      said({
        updates: none,
        features: ["DNS Server"],
        windows_parts: { ...ok, features: part("read", "cim") },
      })
    ).toBe("0 updates1 role or feature")
    expect(
      said({
        updates: none,
        architecture: "",
        windows_parts: {
          ...ok,
          features: part("refused"),
          architecture: part("refused"),
          programs: part("refused", "registry"),
        },
      })
    ).toBe(
      "0 updates" +
        "Roles and features: the account may not read them" +
        "Architecture: the account may not read it" +
        "Programs: the account may not read all of them"
    )
  })
})
