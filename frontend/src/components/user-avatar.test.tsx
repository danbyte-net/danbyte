// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { UserAvatar, UserName } from "@/components/user-avatar"
import { setPeoplePages } from "@/lib/people-pages"
import { AVATAR_PALETTE, defaultAvatarColor, initials } from "@/lib/avatar"

vi.mock("@tanstack/react-router", () => ({
  Link: ({
    to,
    params,
    ...rest
  }: { to: string; params: { id: string } } & React.ComponentProps<"a">) => (
    <a href={to.replace("$id", params.id)} {...rest} />
  ),
}))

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

describe("a name leads to the person", () => {
  beforeEach(() => setPeoplePages(true))
  afterEach(() => setPeoplePages(false))
  const href = () => document.querySelector("a")?.getAttribute("href") ?? null
  const avatar = { id: 7, color: "red", url: null }

  it("by the avatar's id, an id or a username", () => {
    const { rerender } = render(<UserName name="Ada" avatar={avatar} />)
    expect(href()).toBe("/people/7")
    rerender(<UserName name="Ada" id={8} />)
    expect(href()).toBe("/people/8")
    rerender(<UserName name="ada" username="ada" />)
    expect(href()).toBe("/people/@ada")
  })

  it("not for a hidden person, the system or a name nobody has", () => {
    const { rerender } = render(<UserName name="system" />)
    expect(href()).toBeNull()
    rerender(<UserName name="Another user" username="Another user" />)
    expect(href()).toBeNull()
    rerender(
      <UserName
        name="Another user"
        avatar={{ color: null, url: null, hidden: true }}
      />
    )
    expect(href()).toBeNull()
  })

  it("not in a picker, and not while the pages are off", () => {
    const { rerender } = render(
      <UserName name="Ada" avatar={avatar} link={false} />
    )
    expect(href()).toBeNull()
    setPeoplePages(false)
    rerender(<UserName name="Ada" avatar={avatar} />)
    expect(href()).toBeNull()
  })
})
