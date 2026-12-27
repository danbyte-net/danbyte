// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { api, ApiError } from "./api"
import {
  landingChange,
  landed,
  madeBy,
  onChangeSetEvents,
  pageCollects,
  setCollectable,
  whyOutside,
  whyPageOutside,
  setMade,
  showLiveData,
  workIn,
} from "./change-set"
import { CHANGE_SET_HEADER } from "./change-set-request"

const SET = { id: "11111111-1111-4111-8111-111111111111", name: "Utrecht" }
const NEW = "22222222-2222-4222-8222-222222222222"
const LIVE = "33333333-3333-4333-8333-333333333333"

const calls: { path: string; set: string | null }[] = []
let answer: { status: number; body: unknown }

beforeEach(() => {
  calls.length = 0
  answer = { status: 200, body: {} }
  vi.stubGlobal("fetch", (path: string, init: RequestInit) => {
    calls.push({ path, set: new Headers(init.headers).get(CHANGE_SET_HEADER) })
    return Promise.resolve(
      new Response(JSON.stringify(answer.body), { status: answer.status })
    )
  })
  window.history.replaceState(null, "", "/racks")
})
afterEach(() => {
  workIn(null)
  landed()
  onChangeSetEvents(null)
  vi.unstubAllGlobals()
})

const named = () => calls.at(-1)!.set

describe("what a request says while working in a change set", () => {
  it("names no set while working live", async () => {
    await api("/api/racks/", { method: "POST", body: "{}" })
    expect(named()).toBeNull()
  })

  it("names it on every write, whoever makes the call", async () => {
    workIn(SET)
    for (const method of ["POST", "PUT", "PATCH", "DELETE"]) {
      await api("/api/anything/", { method, body: "{}" })
      expect(named()).toBe(SET.id)
    }
  })

  it("reads live data on ordinary pages", async () => {
    workIn(SET)
    await api("/api/racks/")
    expect(named()).toBeNull()
    await api(`/api/racks/${LIVE}/`)
    expect(named()).toBeNull()
  })

  it("asks for the set's objects in pickers, on forms and by id", async () => {
    workIn(SET)
    showLiveData(true)
    setMade(SET.id, { [NEW]: "c1" })
    await api("/api/sites/?picker=1")
    expect(named()).toBe(SET.id)
    await api(`/api/devices/${NEW}/interfaces/`)
    expect(named()).toBe(SET.id)
    window.history.replaceState(null, "", "/racks/new")
    await api("/api/sites/")
    expect(named()).toBe(SET.id)
  })

  it("belongs to the tab", () => {
    workIn(SET)
    expect(sessionStorage.getItem("danbyte-change-set")).toContain(SET.id)
    expect(localStorage.getItem("danbyte-change-set")).toBeNull()
    workIn(null)
    expect(sessionStorage.getItem("danbyte-change-set")).toBeNull()
  })
})

describe("what comes back", () => {
  it("knows a new object right away and where to land", async () => {
    const collected = vi.fn()
    onChangeSetEvents({ collected, gone: vi.fn() })
    workIn(SET)
    window.history.replaceState(null, "", "/racks/new")
    answer = {
      status: 202,
      body: {
        id: NEW,
        change_set: { ...SET, change: "c9", new: { [NEW]: "c9" } },
      },
    }
    await api("/api/racks/", { method: "POST", body: "{}" })
    expect(collected).toHaveBeenCalledOnce()
    expect(madeBy(NEW.toUpperCase())).toBe("c9")
    expect(landingChange()).toBe("c9")
  })

  it("says when the set is gone, and still fails the save", async () => {
    const gone = vi.fn()
    onChangeSetEvents({ collected: vi.fn(), gone })
    workIn(SET)
    answer = {
      status: 409,
      body: { detail: "Utrecht is merged.", code: "change_set_not_open" },
    }
    await expect(
      api("/api/racks/", { method: "POST", body: "{}" })
    ).rejects.toBeInstanceOf(ApiError)
    expect(gone).toHaveBeenCalledWith("Utrecht is merged.")
  })
})

describe("pageCollects", () => {
  const types = new Set(["api.device", "api.rack", "core.tag"])
  it.each([
    ["/devices", true],
    ["/devices/new", true],
    [`/devices/${LIVE}/edit`, true],
    [`/devices/${LIVE}`, true],
    ["/", true],
    ["/topology", true],
    ["/tags/42/edit", true],
    ["/custom-fields/new", false],
    [`/custom-fields/${LIVE}`, false],
    ["/custom-fields", false],
    ["/settings/admin", false],
    ["/users/new", false],
    ["/ips/bulk-edit", false],
    // Parts of the app go by the type they are about.
    ["/prtg", false],
    ["/monitoring", false],
    // The work on a problem is saved in any set, its rules are not.
    [`/monitoring/problems/${LIVE}`, true],
    ["/monitoring/problems/rules/new", false],
    ["/dhcp-scopes", false],
    // A form this list doesn't know: better to say so than to let it fill.
    ["/silences/new", false],
  ])("%s → %s", (path, takes) => {
    expect(pageCollects(path, types)).toBe(takes)
  })
})

describe("why a page is outside", () => {
  it("gives the server's reason, and none while live", () => {
    setCollectable(["integrations.dhcpscope"], {
      "monitoring.alertrule": "Monitoring settings can't go into one yet",
    })
    workIn(null)
    expect(whyPageOutside("/silences/new")).toBeNull()
    workIn(SET)
    expect(whyPageOutside("/dhcp-scopes")).toBeNull()
    expect(whyPageOutside("/alert-rules/new")).toBe(
      "Monitoring settings can't go into one yet"
    )
    expect(whyOutside("api.document")).toMatch(/can’t go into a change set/)
    workIn(null)
  })
})
