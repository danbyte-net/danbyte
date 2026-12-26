import { afterEach, describe, expect, it, vi } from "vitest"

import { ApiError, api } from "@/lib/api"
import { ProofCancelled, proven, setProofAsker } from "@/lib/prove"

const refused = () =>
  new ApiError(403, { detail: "Confirm it's you", code: "proof_required" })

afterEach(() => setProofAsker(null))

describe("proven", () => {
  it("asks once and runs again", async () => {
    const run = vi
      .fn<() => Promise<string>>()
      .mockRejectedValueOnce(refused())
      .mockResolvedValue("shown")
    setProofAsker((q) => q.done())
    await expect(proven(run)).resolves.toBe("shown")
    expect(run).toHaveBeenCalledTimes(2)
  })

  it("shares one question between two requests", async () => {
    const asked = vi.fn((q: { done: () => void }) => setTimeout(q.done, 5))
    setProofAsker(asked)
    const one = () =>
      vi
        .fn<() => Promise<number>>()
        .mockRejectedValueOnce(refused())
        .mockResolvedValue(1)
    await Promise.all([proven(one()), proven(one())])
    expect(asked).toHaveBeenCalledTimes(1)
  })

  it("does not run again when the person cancels", async () => {
    const run = vi.fn(() => Promise.reject(refused()))
    setProofAsker((q) => q.cancel())
    await expect(proven(run)).rejects.toBeInstanceOf(ProofCancelled)
    expect(run).toHaveBeenCalledTimes(1)
  })

  it("leaves any other refusal alone", async () => {
    const asked = vi.fn()
    setProofAsker(asked)
    const err = new ApiError(403, { detail: "No.", code: "browser_only" })
    await expect(proven(() => Promise.reject(err))).rejects.toBe(err)
    expect(asked).not.toHaveBeenCalled()
  })
})

describe("a write that is asked who is there", () => {
  const answer = (status: number, body: unknown) =>
    new Response(JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    })
  const no = () => answer(403, { detail: "?", code: "proof_required" })
  const post = () => api("/api/x/", { method: "POST", body: '{"a":1}' })

  afterEach(() => vi.unstubAllGlobals())

  it("asks once, whatever the form does, and goes on", async () => {
    const send = vi
      .fn()
      .mockResolvedValueOnce(no())
      .mockResolvedValueOnce(answer(200, { ok: 1 }))
    vi.stubGlobal("fetch", send)
    const asked = vi.fn((q: { done: () => void }) => q.done())
    setProofAsker(asked)
    await expect(post()).resolves.toEqual({ ok: 1 })
    expect(asked).toHaveBeenCalledTimes(1)
    expect(send.mock.calls[1][1].body).toBe('{"a":1}')
  })

  it("does not ask twice for one write", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => Promise.resolve(no()))
    )
    const asked = vi.fn((q: { done: () => void }) => q.done())
    setProofAsker(asked)
    await expect(post()).rejects.toBeInstanceOf(ApiError)
    expect(asked).toHaveBeenCalledTimes(1)
  })
})
