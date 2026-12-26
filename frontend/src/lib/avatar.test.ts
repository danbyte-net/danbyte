import { expect, it } from "vitest"

import { AVATAR_PALETTE, defaultAvatarColor } from "./avatar"

it("gives contacts without an account colours of their own", () => {
  const ids = Array.from(
    { length: 12 },
    (_, i) => `0000000${i.toString(16)}-1111-4222-8333-444444444444`
  )
  expect(new Set(ids.map(defaultAvatarColor)).size).toBe(AVATAR_PALETTE.length)
  expect(defaultAvatarColor(ids[3])).toBe(defaultAvatarColor(ids[3]))
  // The derivation of accounts stays the server's.
  expect(defaultAvatarColor(1)).toBe("sky")
  expect(defaultAvatarColor("1")).toBe("sky")
})
