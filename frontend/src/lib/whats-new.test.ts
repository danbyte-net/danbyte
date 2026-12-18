// @vitest-environment jsdom
import { afterEach, describe, expect, it } from "vitest"

import {
  anotherModalOpen,
  compareReleases,
  releaseParts,
  releasesToShow,
  shouldAutoOpen,
} from "./whats-new"
import type { WhatsNewRelease, WhatsNewState } from "./whats-new"

const rel = (version: string): WhatsNewRelease => ({
  version,
  date: "2026-12-01",
  title: "",
  release_url: null,
  items: [
    {
      title: "T",
      body: "B",
      to: null,
      docs: null,
      image: null,
      audience: "all",
    },
  ],
})

const state = (over: Partial<WhatsNewState> = {}): WhatsNewState => ({
  current: "0.21.0",
  seen: "0.20.0",
  pending: [rel("0.21.0")],
  history: [rel("0.21.0"), rel("0.20.0")],
  muted: false,
  enabled: true,
  ...over,
})

const free = { setupActive: false, modalOpen: false, dismissed: false }

describe("release versions", () => {
  it("counts a dev build as its release", () => {
    expect(releaseParts("0.21.0-dev3")).toEqual([0, 21, 0])
    expect(releaseParts("v0.21.1")).toEqual([0, 21, 1])
    expect(compareReleases("0.21.0-dev3", "0.21.0")).toBe(0)
  })

  it("compares numerically, not as text", () => {
    expect(compareReleases("0.21.10", "0.21.9")).toBe(1)
    expect(compareReleases("0.9.0", "0.21.0")).toBe(-1)
    expect(compareReleases("1.0", "1.0.0")).toBe(0)
  })
})

describe("shouldAutoOpen", () => {
  it("opens when something is pending and nothing is in the way", () => {
    expect(shouldAutoOpen(state(), free)).toBe(true)
  })

  it("stays shut for a muted user, a switched-off install, or nothing new", () => {
    expect(shouldAutoOpen(state({ muted: true }), free)).toBe(false)
    expect(shouldAutoOpen(state({ enabled: false }), free)).toBe(false)
    expect(shouldAutoOpen(state({ pending: [] }), free)).toBe(false)
    expect(shouldAutoOpen(undefined, free)).toBe(false)
  })

  it("waits for setup and for another dialog, and opens once", () => {
    expect(shouldAutoOpen(state(), { ...free, setupActive: true })).toBe(false)
    expect(shouldAutoOpen(state(), { ...free, modalOpen: true })).toBe(false)
    expect(shouldAutoOpen(state(), { ...free, dismissed: true })).toBe(false)
  })
})

describe("releasesToShow", () => {
  it("shows the pending releases, else the latest one", () => {
    const missed = [rel("0.22.0"), rel("0.21.0")]
    expect(releasesToShow(state({ pending: missed }))).toEqual(missed)
    expect(
      releasesToShow(state({ pending: [] })).map((r) => r.version)
    ).toEqual(["0.21.0"])
    expect(releasesToShow(state({ pending: [], history: [] }))).toEqual([])
  })
})

describe("anotherModalOpen", () => {
  afterEach(() => {
    document.body.innerHTML = ""
  })

  it("sees an open dialog and ignores a closed one", () => {
    expect(anotherModalOpen()).toBe(false)
    document.body.innerHTML = '<div role="dialog" data-state="closed"></div>'
    expect(anotherModalOpen()).toBe(false)
    document.body.innerHTML = '<div role="alertdialog" data-state="open"></div>'
    expect(anotherModalOpen()).toBe(true)
  })
})
