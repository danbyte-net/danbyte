// @vitest-environment jsdom
import { cleanup, render } from "@testing-library/react"
import { afterEach, describe, expect, it } from "vitest"

import type { HostOsFact, WindowsPart } from "@/lib/api"
import { WindowsParts, hotfixName } from "./windows-parts"

const part = (
  state: WindowsPart["state"],
  source: WindowsPart["source"] = "",
  error = ""
): WindowsPart => ({ state, source, error })

function said(over: Partial<HostOsFact>): string {
  cleanup()
  const os = {
    hotfixes: [],
    features: [],
    architecture: "x64",
    windows_parts: {},
    ...over,
  } as unknown as HostOsFact
  return render(<WindowsParts os={os} />).container.textContent
}
afterEach(() => cleanup())

describe("what was read of a Windows host", () => {
  it("never says none for what it may not read", () => {
    expect(said({ windows_parts: { hotfixes: part("refused") } })).toBe(
      "Hotfixes: the account may not read them"
    )
    expect(said({ windows_parts: { hotfixes: part("failed") } })).toBe(
      "Hotfixes: could not be read"
    )
    expect(said({})).toBe("Hotfixes: not known")
    expect(said({ windows_parts: { hotfixes: part("read", "cim") } })).toBe(
      "No hotfixes"
    )
  })

  it("says that the list is from the registry", () => {
    const rollup = {
      id: "",
      build: "26300.10251",
      description: "Cumulative update",
      installed_on: "2026-12-09",
    }
    expect(
      said({
        hotfixes: [rollup],
        windows_parts: {
          hotfixes: part("read", "registry", "0x80041003"),
          features: part("not_applicable"),
        },
      })
    ).toBe("1 hotfix from the registry")
    expect(hotfixName(rollup)).toBe("Cumulative update 26300.10251")
  })

  it("names the other parts only when something is missing", () => {
    const ok = { hotfixes: part("read", "cim") }
    expect(
      said({
        features: ["DNS Server"],
        windows_parts: { ...ok, features: part("read", "cim") },
      })
    ).toBe("No hotfixes1 role or feature")
    expect(
      said({
        architecture: "",
        windows_parts: {
          ...ok,
          features: part("refused"),
          architecture: part("refused"),
          programs: part("refused", "registry"),
        },
      })
    ).toBe(
      "No hotfixes" +
        "Roles and features: the account may not read them" +
        "Architecture: the account may not read it" +
        "Programs: the account may not read all of them"
    )
  })
})
