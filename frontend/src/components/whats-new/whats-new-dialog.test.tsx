// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type * as Api from "@/lib/api"
import type { Me } from "@/lib/api"
import { openWhatsNew } from "@/lib/whats-new"
import type { WhatsNewRelease, WhatsNewState } from "@/lib/whats-new"
import { WhatsNew } from "./whats-new-dialog"

const { apiMock, setup } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
  setup: { active: false },
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof Api>()),
  api: apiMock,
}))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({ me: { is_authenticated: true } }),
}))
vi.mock("./use-setup-active", () => ({
  useSetupWizardActive: () => setup.active,
}))
vi.mock("@tanstack/react-router", () => ({
  Link: ({
    to,
    children,
    onClick,
    className,
  }: {
    to: string
    children: React.ReactNode
    onClick?: () => void
    className?: string
  }) => (
    <a
      href={to}
      className={className}
      onClick={(e) => {
        e.preventDefault()
        onClick?.()
      }}
    >
      {children}
    </a>
  ),
}))

const me = { is_authenticated: true, perms: [], permissions: {} } as Me

const rel = (
  version: string,
  over: Partial<WhatsNewRelease> = {}
): WhatsNewRelease => ({
  version,
  date: "2026-12-18",
  title: `Release ${version}`,
  release_url: `https://example.test/releases/tag/v${version}`,
  items: [
    {
      title: `Maps ${version}`,
      body: "Drawn from real models.",
      to: "/floorplans",
      docs: null,
      image: null,
      audience: "all",
    },
  ],
  ...over,
})

const state = (over: Partial<WhatsNewState> = {}): WhatsNewState => ({
  current: "0.21.0",
  seen: "0.20.0",
  pending: [rel("0.21.0")],
  history: [rel("0.21.0")],
  muted: false,
  enabled: true,
  ...over,
})

function serve(s: WhatsNewState) {
  apiMock.mockImplementation(async (path, init) => {
    if (path === "/api/whats-new/seen/") {
      const body = JSON.parse(String(init?.body ?? "{}"))
      return { ...s, pending: [], muted: body.muted ?? s.muted }
    }
    return s
  })
}

function seenCalls() {
  return apiMock.mock.calls
    .filter(([p]) => p === "/api/whats-new/seen/")
    .map(([, init]) => JSON.parse(String(init?.body)))
}

function mount() {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={qc}>
      <WhatsNew me={me} settleMs={0} />
    </QueryClientProvider>
  )
}

/** Let the fetch and the settle timer run. */
async function settle() {
  await act(async () => {
    await new Promise((r) => setTimeout(r, 20))
  })
}

beforeEach(() => {
  apiMock.mockReset()
  setup.active = false
})
afterEach(() => {
  cleanup()
  document.body.innerHTML = ""
})

describe("WhatsNew", () => {
  it("opens once with the pending release, and Close marks it seen", async () => {
    serve(state())
    mount()
    expect(await screen.findByText("Maps 0.21.0")).toBeTruthy()
    expect(screen.getByText(/Danbyte 0\.21\.0/)).toBeTruthy()
    expect(document.querySelector("img")).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: "Close" }))
    await waitFor(() => expect(seenCalls()).toEqual([{}]))
    expect(screen.queryByText("Maps 0.21.0")).toBeNull()
  })

  it("stacks several missed releases newest first", async () => {
    serve(state({ pending: [rel("0.22.0"), rel("0.21.0")] }))
    mount()
    await screen.findByText("Maps 0.22.0")
    const versions = [...document.querySelectorAll("h3 .font-mono")].map(
      (n) => n.textContent
    )
    expect(versions).toEqual(["0.22.0", "0.21.0"])
    expect(screen.getByText("2 releases since you last looked")).toBeTruthy()
  })

  it("does not open by itself for a muted user, but the menu opens it", async () => {
    serve(state({ muted: true }))
    mount()
    await settle()
    expect(screen.queryByText("Maps 0.21.0")).toBeNull()
    act(() => openWhatsNew())
    expect(await screen.findByText("Maps 0.21.0")).toBeTruthy()
  })

  it("does not open by itself when the install switched it off", async () => {
    serve(state({ enabled: false }))
    mount()
    await settle()
    expect(screen.queryByRole("dialog")).toBeNull()
  })

  it("waits while setup is due", async () => {
    setup.active = true
    serve(state())
    mount()
    await settle()
    expect(screen.queryByRole("dialog")).toBeNull()
  })

  it("never opens over another dialog", async () => {
    document.body.insertAdjacentHTML(
      "beforeend",
      '<div role="dialog" data-state="open">Other</div>'
    )
    serve(state())
    mount()
    await settle()
    expect(screen.queryByText("Maps 0.21.0")).toBeNull()
  })

  it("opens the latest release from the menu when nothing is pending", async () => {
    serve(state({ pending: [], history: [rel("0.21.0"), rel("0.20.0")] }))
    mount()
    await settle()
    expect(screen.queryByRole("dialog")).toBeNull()
    act(() => openWhatsNew())
    expect(await screen.findByText("Maps 0.21.0")).toBeTruthy()
    expect(screen.queryByText("Maps 0.20.0")).toBeNull()
  })

  it("stores Don't show after updates on close", async () => {
    serve(state())
    mount()
    await screen.findByText("Maps 0.21.0")
    fireEvent.click(screen.getByRole("checkbox"))
    fireEvent.click(screen.getByRole("button", { name: "Close" }))
    await waitFor(() => expect(seenCalls()).toEqual([{ muted: true }]))
  })

  it("Show me closes the dialog and marks it seen", async () => {
    serve(state())
    mount()
    await screen.findByText("Maps 0.21.0")
    fireEvent.click(screen.getByText("Show me"))
    await waitFor(() => expect(seenCalls()).toEqual([{}]))
    expect(screen.queryByText("Maps 0.21.0")).toBeNull()
  })

  it("draws a picture when an item has one", async () => {
    const withImage = rel("0.21.0")
    withImage.items = [
      { ...withImage.items[0], image: "/whats-new/0.21.0/maps.webp" },
    ]
    serve(state({ pending: [withImage] }))
    mount()
    await screen.findByText("Maps 0.21.0")
    expect(document.querySelector("img")?.getAttribute("src")).toBe(
      "/whats-new/0.21.0/maps.webp"
    )
  })

  it("links the release notes, and hides them offline", async () => {
    serve(state())
    const { unmount } = mount()
    await screen.findByText("Maps 0.21.0")
    expect(
      screen.getByText("Full release notes").closest("a")?.getAttribute("href")
    ).toBe("https://example.test/releases/tag/v0.21.0")
    unmount()
    serve(state({ pending: [rel("0.21.0", { release_url: null })] }))
    mount()
    await screen.findByText("Maps 0.21.0")
    expect(screen.queryByText("Full release notes")).toBeNull()
  })

  it("tells an admin about pending upgrade steps", async () => {
    serve(state({ pending_upgrade_notes: 2 }))
    mount()
    await screen.findByText("Maps 0.21.0")
    expect(screen.getByText("Upgrade steps to do")).toBeTruthy()
    expect(screen.getByText("2")).toBeTruthy()
    expect(
      screen.getByText("Settings → Updates").closest("a")?.getAttribute("href")
    ).toBe("/settings/updates")
  })
})
