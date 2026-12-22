// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it } from "vitest"

import { UserAvatar, UserName } from "@/components/user-avatar"
import { AVATAR_PALETTE, defaultAvatarColor, initials } from "@/lib/avatar"

afterEach(cleanup)

describe("avatar colour", () => {
  it("derives the server's default from the id", () => {
    // Pinned with auth_api.tests_avatars.DefaultColorTests.test_pinned_values.
    expect([1, 2, 3, 4, 5].map(defaultAvatarColor)).toEqual([
      "sky",
      "amber",
      "indigo",
      "green",
      "pink",
    ])
    expect(defaultAvatarColor(42)).toBe(defaultAvatarColor("42"))
  })

  it("gives twelve consecutive ids twelve colours", () => {
    const seen = new Set(
      Array.from({ length: 12 }, (_, i) => defaultAvatarColor(i + 1))
    )
    expect(seen.size).toBe(AVATAR_PALETTE.length)
  })
})

describe("initials", () => {
  it("takes the first and last word", () => {
    expect(initials("Ada Lovelace")).toBe("AL")
    expect(initials("Jean Claude van Damme")).toBe("JD")
    expect(initials("john.doe")).toBe("JD")
    expect(initials("root")).toBe("RO")
    expect(initials("")).toBe("?")
  })
})

describe("UserAvatar", () => {
  it("shows initials on the chosen colour without a picture", () => {
    const { container } = render(
      <UserAvatar name="Ada Lovelace" avatar={{ color: "teal", url: null }} />
    )
    expect(screen.getByText("AL")).toBeTruthy()
    const root = container.querySelector("[data-slot=avatar]")!
    expect(root.getAttribute("data-avatar-color")).toBe("teal")
    expect(screen.getByText("AL").className).toContain("bg-teal-500/20")
    expect(root.className).toContain("rounded-full")
  })

  it("falls back to the id's colour for an unknown key", () => {
    const { container } = render(
      <UserAvatar name="x" id={3} avatar={{ color: "#f00", url: null }} />
    )
    expect(
      container
        .querySelector("[data-slot=avatar]")!
        .getAttribute("data-avatar-color")
    ).toBe("indigo")
  })

  it("UserName shows the avatar only when there is avatar info", () => {
    const { container, rerender } = render(<UserName name="system" />)
    expect(container.querySelector("[data-slot=avatar]")).toBeNull()
    rerender(
      <UserName name="Ada" avatar={{ color: "red", url: null }} id={1} />
    )
    expect(container.querySelector("[data-slot=avatar]")).not.toBeNull()
    expect(screen.getByText("Ada")).toBeTruthy()
  })
})

describe("somebody whose name the reader may not see", () => {
  it("is a grey figure, never initials or a colour", () => {
    const { container } = render(
      <>
        <UserAvatar
          name="Another user"
          avatar={{ color: null, url: null, hidden: true }}
          id={null}
        />
        <UserAvatar name="Another user" />
      </>
    )
    expect(container.querySelectorAll("[data-avatar-hidden]")).toHaveLength(2)
    expect(container.querySelectorAll("svg")).toHaveLength(2)
    expect(container.querySelector("[data-avatar-color]")).toBeNull()
    expect(container.textContent).toBe("")
  })
})
