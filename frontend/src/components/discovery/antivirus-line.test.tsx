// @vitest-environment jsdom
import { cleanup, render } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"

import type { HostAntivirus, HostOsFact } from "@/lib/api"
import { AntivirusLine } from "./antivirus-line"

vi.mock("@tanstack/react-router", () => ({
  Link: ({ children }: { children: React.ReactNode }) => <a>{children}</a>,
}))
vi.mock("@/lib/url-filters", () => ({ useListSearch: () => ({}) }))
afterEach(cleanup)

const defender = (state: HostAntivirus["state"]): HostAntivirus => ({
  name: "Microsoft Defender Antivirus",
  builtin: true,
  state,
  signatures_at: null,
  sources: { name: "registry", state: "process" },
})

function said(antivirus: HostOsFact["antivirus"], ...rows: HostAntivirus[]) {
  cleanup()
  const os = {
    antivirus,
    antivirus_programs: rows,
    windows_parts: {
      antivirus: { state: "not_applicable", source: "", error: "" },
    },
  } as unknown as HostOsFact
  return render(<AntivirusLine os={os} />).container.textContent
}

it("tells found, none and could not look apart", () => {
  expect(said("found", defender("on"))).toBe(
    "AntivirusMicrosoft Defender AntivirusOn"
  )
  expect(said("none")).toBe("AntivirusNone found")
  expect(said("unknown")).toBe("AntivirusNot known")
  expect(said("unknown", defender("off"))).toBe(
    "AntivirusMicrosoft Defender AntivirusOffOthers not known"
  )
  expect(said("found", defender(""))).toContain("State not known")
  // Linux, or a read from before Danbyte asked.
  expect(said("")).toBe("")
})
